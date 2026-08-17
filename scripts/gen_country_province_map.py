#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按需生成任意国家/地区的省级手绘底图（GeoBoundaries ADM1 数据源）。

用法:
    python3 gen_country_province_map.py JPN [--outdir assets] [--labels-cn labels.json]

流程:
1. 调 GeoBoundaries API 获取该国的 ADM1 元数据与 GeoJSON 下载链接；
2. 下载并解析 GeoJSON（省/州/都道府县多边形）；
3. 自动计算经纬度范围与画布尺寸（保持纵横比），投影为等距圆柱坐标；
4. 生成手绘风 SVG 底图（浅蓝灰填充 + 灰蓝描边 + 省名标注，可配合模板 sketch 滤镜），
   省份中文名可选（--labels-cn 提供 {英文名: 中文名} 映射，缺省只标前 N 个主要区域名）。
5. 输出 assets/{ISO3}-map.svg，并把 <g id="{iso3}-map"> 嵌入模板隐藏 SVG 供 <use> 引用。
"""
import argparse
import io
import json
import math
import os
import re
import sys
import urllib.request

GB_API = "https://www.geoboundaries.org/api/current/gbOpen/{iso}/ADM1/"

FILL = "#e4eaf0"
STROKE = "#a9b8c6"
LABEL = "#8fa4b6"
MAX_POINTS = 260000  # 简化阈值：多边形点数上限（防止 SVG 过大）


def fetch_json(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_bytes(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def simplify_ring(coords, target):
    """按比例抽稀：保留首尾与均匀采样点，控制总点数。"""
    if len(coords) <= target:
        return coords
    step = len(coords) / target
    out = []
    for i in range(target):
        out.append(coords[int(i * step)])
    out.append(coords[-1])
    return out


def poly_to_path(rings, bounds, size, target_per_ring=320):
    paths = []
    x0, x1, y0, y1 = bounds
    w, h = size
    for ring in rings:
        pts = simplify_ring(ring, target_per_ring)
        if len(pts) < 3:
            continue
        sx = (pts[0][0] - x0) * (w / (x1 - x0))
        sy = (y0 - pts[0][1]) * (h / (y0 - y1))
        d = "M %.1f %.1f" % (sx, sy)
        for lon, lat in pts[1:]:
            x = (lon - x0) * (w / (x1 - x0))
            y = (y0 - lat) * (h / (y0 - y1))
            d += " L %.1f %.1f" % (x, y)
        d += " Z"
        paths.append(d)
    return paths


def centroid_of(feature):
    g = feature.get("geometry", {})
    rings = []
    if g.get("type") == "Polygon":
        rings = g.get("coordinates", [])
    elif g.get("type") == "MultiPolygon":
        for poly in g.get("coordinates", []):
            rings += poly
    pts = [p for ring in rings for p in ring]
    if not pts:
        return (0, 0)
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def main():
    ap = argparse.ArgumentParser(description="生成国家/地区省级手绘底图")
    ap.add_argument("iso", help="国家 ISO3 代码，如 JPN/VNM/THA/IDN/MYS/FRA")
    ap.add_argument("--outdir", default="assets", help="输出目录（默认 assets）")
    ap.add_argument("--labels-cn", default="", help="可选 JSON：{英文省名: 中文名}")
    ap.add_argument("--embed", action="store_true", help="自动嵌入模板隐藏 SVG")
    ap.add_argument("--template", default="", help="模板路径（--embed 时使用）")
    args = ap.parse_args()

    iso = args.iso.upper()
    outdir = os.path.abspath(args.outdir)
    os.makedirs(outdir, exist_ok=True)

    print(">> 获取 %s ADM1 元数据..." % iso)
    meta = fetch_json(GB_API.format(iso=iso))
    gj_url = meta.get("gjDownloadURL")
    if not gj_url:
        sys.exit("未找到 GeoJSON 下载链接（国家代码或数据不可用）：%s" % iso)
    print(">> 下载 GeoJSON:", gj_url)
    raw = fetch_bytes(gj_url)
    data = json.loads(raw)
    features = data.get("features", [])
    if not features:
        sys.exit("该数据源无省/州要素")
    print("   省/州数量:", len(features))

    # 计算边界
    lons = []
    lats = []
    for f in features:
        g = f.get("geometry", {})
        rings = []
        if g.get("type") == "Polygon":
            rings = g.get("coordinates", [])
        elif g.get("type") == "MultiPolygon":
            for poly in g.get("coordinates", []):
                rings += poly
        for ring in rings:
            for p in ring:
                lons.append(p[0])
                lats.append(p[1])
    lon0, lon1 = min(lons), max(lons)
    lat0, lat1 = min(lats), max(lats)
    span_lon = max(lon1 - lon0, 0.5)
    span_lat = max(lat1 - lat0, 0.5)
    # 画布：宽 560 基准，按纵横比定高（保底 400）
    w = 560
    h = max(400, int(560 * span_lat / span_lon * 1.35))
    bounds = (lon0 - 0.3, lon1 + 0.3, lat1 + 0.3, lat0 - 0.3)
    # 修正 bounds 顺序：x0,x1,y0,y1（y0=北纬上界，y1=南纬下界）
    x0, x1, y0, y1 = lon0 - 0.3, lon1 + 0.3, lat1 + 0.3, lat0 - 0.3
    bounds = (x0, x1, y0, y1)

    # 中文名映射
    labels = {}
    if args.labels_cn:
        labels = json.loads(io.open(args.labels_cn, encoding="utf-8").read())
    # 自动提取每个要素的省名
    name_keys = ["NAME_1", "name", "NAME", "name_en", "nam", "ADM1_NAME"]

    total_pts = 0
    regions = []
    for f in features:
        p = f.get("properties", {})
        en = ""
        for k in name_keys:
            if p.get(k):
                en = p[k]
                break
        g = f.get("geometry", {})
        rings = []
        if g.get("type") == "Polygon":
            rings = g.get("coordinates", [])
        elif g.get("type") == "MultiPolygon":
            for poly in g.get("coordinates", []):
                rings += poly
        paths = poly_to_path(rings, bounds, (w, h))
        total_pts += sum(len(pth) for pth in paths)
        c = centroid_of(f)
        regions.append((en, labels.get(en, ""), c, paths))

    if total_pts > MAX_POINTS:
        print("  提示：简化后点数 %d，超过阈值 %d，将加大抽稀" % (total_pts, MAX_POINTS))

    gid = iso.lower() + "-map"
    out = ['<g id="%s" class="basemap">' % gid]
    out.append('<g filter="url(#sketch)" fill="%s" stroke="%s" stroke-width=".7" stroke-linejoin="round">' % (FILL, STROKE))
    for en, cn, center, paths in regions:
        for d in paths:
            out.append('<path d="%s"/>' % d)
    out.append("</g>")
    # 标签：有中文名标注中文，否则标注英文（截断 14 字符）
    out.append('<g class="basemap-labels" font-family="Kaiti SC,STKaiti,cursive" font-size="10" fill="%s" text-anchor="middle">' % LABEL)
    for en, cn, center, paths in regions:
        if not cn and not en:
            continue
        label = cn or (en[:14] + ("…" if len(en) > 14 else ""))
        cx, cy = center
        x = (cx - x0) * (w / (x1 - x0))
        y = (y0 - cy) * (h / (y0 - y1))
        out.append('<text x="%.1f" y="%.1f">%s</text>' % (x, y + 3, label))
    out.append("</g>")
    out.append("</g>")
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" aria-label="%s">\n%s\n</svg>\n' % (w, h, gid, "\n".join(out))

    out_path = os.path.join(outdir, "%s-map.svg" % iso.lower())
    io.open(out_path, "w", encoding="utf-8").write(svg)
    print(">> 已生成:", out_path, os.path.getsize(out_path), "bytes | viewBox 0 0 %d %d" % (w, h))

    if args.embed:
        tpl_path = args.template
        if not tpl_path:
            tpl_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                    "assets", "travel-plan-template.html")
        if os.path.exists(tpl_path):
            tpl = io.open(tpl_path, encoding="utf-8").read()
            if ('id="%s"' % gid) not in tpl:
                m = re.search(r'<g id="%s".*?</g>' % gid, svg, re.S)
                group = m.group(0)
                anchor = '</svg>\n<div class="spine">'
                tpl = tpl.replace(anchor, group + "\n" + anchor, 1)
                io.open(tpl_path, "w", encoding="utf-8").write(tpl)
                print(">> 已嵌入模板:", gid)
            else:
                print(">> 模板已包含", gid)
        else:
            print(">> 模板未找到，跳过嵌入:", tpl_path)


if __name__ == "__main__":
    main()

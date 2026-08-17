#!/usr/bin/env python3
"""把旅行计划 HTML 导出为 Word（docx）。

用法:
    python3 export_plan.py <计划.html> <输出目录> [--timeout 10] [--max-width 900]

流程:
1. 读取计划 HTML；
2. 下载远程图片（如 Wikimedia Special:FilePath）到临时目录；下载失败的图片
   自动退化为"原图链接"文字（不阻塞导出）；
3. 复制本地 file:// 图片并缩放到 --max-width，避免文件过大；
4. 生成"导出版"HTML（去掉在线字体、改本地图片）；
5. 调用 LibreOffice（soffice）无头转换为 .docx。

依赖:
- LibreOffice：soffice 需在 PATH 中，或用 --soffice 指定路径；
- 远程图片需要网络；无网络时加 --skip-remote 直接跳过下载。
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

IMG_TAG_RE = re.compile(r'<img[^>]*src="([^"]+)"[^>]*>')
SRC_RE = re.compile(r'(src=")([^"]+)(")')


def run(cmd, **kw):
    print(">>", " ".join(str(c) for c in cmd))
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def downscale(src: Path, dst: Path, max_width: int) -> bool:
    """用 macOS sips 缩放图片；不可用时直接复制。"""
    sips = shutil.which("sips")
    if sips:
        r = run([sips, "-Z", str(max_width), str(src), "--out", str(dst)])
        return r.returncode == 0 and dst.exists()
    shutil.copy2(src, dst)
    return dst.exists()


def download(url: str, dst: Path, timeout: int) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            if not data:
                return False
            dst.write_bytes(data)
            return dst.stat().st_size > 0
    except Exception as exc:  # 网络/超时/404 都按失败处理
        print(f"   ! 下载失败 {url}: {exc}")
        return False


def main() -> None:
    ap = argparse.ArgumentParser(description="导出旅行计划为 Word（docx）")
    ap.add_argument("plan", help="计划 HTML 路径")
    ap.add_argument("outdir", help="输出目录")
    ap.add_argument("--timeout", type=int, default=10, help="远程图片下载超时（秒）")
    ap.add_argument("--max-width", type=int, default=900, help="本地图片缩放最大宽度")
    ap.add_argument("--skip-remote", action="store_true", help="跳过远程图片下载")
    ap.add_argument("--soffice", default=shutil.which("soffice"), help="soffice 可执行文件路径")
    args = ap.parse_args()

    if not args.soffice:
        sys.exit("未找到 soffice（LibreOffice）。请安装 LibreOffice 或用 --soffice 指定路径。")

    plan_path = Path(args.plan)
    out_dir = Path(args.outdir)
    if not plan_path.exists():
        sys.exit(f"计划文件不存在: {plan_path}")
    out_dir.mkdir(parents=True, exist_ok=True)

    html_text = plan_path.read_text(encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="plan-export-") as tmp:
        work = Path(tmp)
        os.environ.setdefault("XDG_CACHE_HOME", str(work / "fontcache"))
        img_dir = work / "imgs"
        img_dir.mkdir()

        # 去掉在线字体链接，避免转换时联网
        html_text = re.sub(
            r'<link[^>]+fonts\.(googleapis|gstatic)\.com[^>]*>', "", html_text)
        html_text = re.sub(
            r'<link[^>]+rel="preconnect"[^>]*>', "", html_text)

        # 统计所有 img src，逐个处理
        srcs = SRC_RE.findall(html_text)
        used_names = set()
        remote_fail = []
        for _, src, _ in srcs:
            if src.startswith("file://"):
                local = Path(urllib.parse.unquote(src[len("file://"):]))
                if not local.exists():
                    continue
                name = f"local_{len(used_names)}{local.suffix.lower() or '.jpg'}"
                dst = img_dir / name
                downscale(local, dst, args.max_width)
                used_names.add(name)
                html_text = html_text.replace(
                    f'"{src}"', f'"imgs/{urllib.parse.quote(name)}"')
            elif src.startswith(("http://", "https://")):
                if args.skip_remote:
                    remote_fail.append(src)
                    continue
                ext = Path(urllib.parse.urlparse(src).path).suffix or ".jpg"
                name = f"remote_{len(used_names)}{ext}"
                dst = img_dir / name
                ok = download(src, dst, args.timeout)
                if ok:
                    used_names.add(name)
                    html_text = html_text.replace(
                        f'"{src}"', f'"imgs/{urllib.parse.quote(name)}"')
                else:
                    remote_fail.append(src)
            # data: URI 原样保留

        # 下载失败的远程图片：整张 <img> 退化为原图链接
        for src in remote_fail:
            tag_m = IMG_TAG_RE.search(html_text)
            while tag_m and tag_m.group(1) == src:
                alt_m = re.search(r'alt="([^"]*)"', tag_m.group(0))
                alt = alt_m.group(1) if alt_m else "图片"
                html_text = html_text.replace(
                    tag_m.group(0),
                    f'<p class="note">🔗 {alt}：<a href="{src}">查看原图</a>（导出时未能下载）</p>',
                    1,
                )
                tag_m = IMG_TAG_RE.search(html_text)

        export_html = work / "plan-export.html"
        export_html.write_text(html_text, encoding="utf-8")

        for fmt, filter_name in (("docx", "MS Word 2007 XML"),):
            convert_to = f"{fmt}:{filter_name}" if filter_name else fmt
            profile = work / f"lo_profile_{fmt}"
            base_cmd = [
                args.soffice, "--headless", "--norestore",
                "-env:UserInstallation=" + profile.as_uri(),
                "--convert-to", convert_to, "--outdir", str(out_dir), str(export_html),
            ]
            r = run(base_cmd)
            if r.returncode != 0:  # 首次失败重试一次
                r = run(base_cmd)
            if r.returncode != 0:
                print(r.stderr[-2000:])
                print(f"   ! {fmt} 转换失败")

        base = plan_path.stem
        for fmt in ("docx",):
            src = out_dir / f"plan-export.{fmt}"
            dst = out_dir / f"{base}.{fmt}"
            if src.exists():
                src.replace(dst)
        docx = out_dir / f"{base}.docx"
        print("导出完成：")
        print("  ", docx, docx.stat().st_size if docx.exists() else "(未生成)")
        if remote_fail:
            print(f"提示：{len(remote_fail)} 张远程图片未能下载（已退化为链接）。"
                  f"如需嵌入图片，请在有网络的网络环境重跑，或先用浏览器另存图片。")


if __name__ == "__main__":
    main()

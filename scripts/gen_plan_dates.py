#!/usr/bin/env python3
"""生成穷游计划的日期/星期/抢票日期对照表。

用法示例:
    python3 gen_plan_dates.py 2026-08-20 5 --departures 2026-08-20 2026-08-22
    python3 gen_plan_dates.py 2026-08-20 5 --presale 15

参数:
    start        行程开始日期，格式 YYYY-MM-DD
    days         行程天数（正整数）
    --departures 需要买票的出发日期列表（默认等于每一天）
    --presale    预售天数（含出发当天），默认 15；开售日 = 出发日 - (presale - 1)

说明:
    - 普通票目前预售期 15 天（含当天），即 8月20日的票 8月6日开售。
    - 京沪高铁/京沪铁路试点"预约购票"（出发前 60~17 天填报、20~16 天兑现），
      需要时可加 --presale 60 看最早可预约日；兑现规则以计划时的最新公告为准。
"""

import argparse
import sys
from datetime import date, datetime, timedelta

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def parse_date(s: str) -> date:
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        sys.exit(f"日期格式错误: {s}（应为 YYYY-MM-DD）")


def main() -> None:
    ap = argparse.ArgumentParser(description="生成旅行日期/星期/抢票日期对照表")
    ap.add_argument("start", help="行程开始日期 YYYY-MM-DD")
    ap.add_argument("days", type=int, help="行程天数")
    ap.add_argument("--departures", nargs="+", help="需要买票的出发日期（默认每一天）")
    ap.add_argument("--presale", type=int, default=15, help="预售天数（含出发当天），默认 15")
    args = ap.parse_args()

    start = parse_date(args.start)
    if args.days < 1:
        sys.exit("days 必须为正整数")
    if args.presale < 1:
        sys.exit("presale 必须为正整数")

    dates = [start + timedelta(days=i) for i in range(args.days)]

    print("=" * 56)
    print(f"行程日期（{args.days} 天）")
    print("=" * 56)
    for i, d in enumerate(dates, 1):
        print(f"Day{i:<2} {d.isoformat()} {WEEKDAYS[d.weekday()]}")

    departures = [parse_date(s) for s in (args.departures or [d.isoformat() for d in dates])]
    print()
    print("=" * 56)
    print(f"抢票提醒（预售期 {args.presale} 天，含出发当天）")
    print("=" * 56)
    for dep in departures:
        sale = dep - timedelta(days=args.presale - 1)
        print(f"出发 {dep.isoformat()} {WEEKDAYS[dep.weekday()]}  →  开售 {sale.isoformat()} {WEEKDAYS[sale.weekday()]}")


if __name__ == "__main__":
    main()

import argparse
import logging
import os
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .config import BEIJING
from .http import LOG
from .market import collect_hardware_quotes, collect_market
from .model import summarize
from .site import build
from .sources import collect_news

ROOT = Path(__file__).resolve().parent.parent


def report_date(now: datetime | None = None) -> date:
    return (now or datetime.now(BEIJING)).astimezone(BEIJING).date()


def include_weekly(day: date, force: bool = False) -> bool:
    return force or day.weekday() == 0


def load_key(path: Path) -> str:
    if key := os.environ.get("ZHIPU_API_KEY", "").strip():
        return key
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == "ZHIPU_API_KEY":
                return value.strip().strip("\"'")
    return ""


def generate(day: date, key: str, *, force: bool = False) -> dict[str, Any]:
    weekly = include_weekly(day, force)
    market = collect_market(day)
    hardware_quotes = collect_hardware_quotes(day)
    sections = {}
    for kind, entries in collect_news(day, weekly).items():
        items, edited = summarize(kind, entries, key)
        sections[kind] = {"items": [asdict(item) for item in items], "edited": edited}
    return {"date": str(day), "weekly": weekly, "market": market,
            "hardware_quotes": hardware_quotes, "sections": sections}


def main() -> None:
    parser = argparse.ArgumentParser(description="抓取行业资讯并生成静态早报")
    parser.add_argument("--date", type=date.fromisoformat, help="北京时间早报日期 YYYY-MM-DD")
    parser.add_argument("--include-weekly", action="store_true", help="强制生成周报，仅用于本地试跑")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    key = load_key(ROOT / ".env.local")
    if not key:
        LOG.warning("未配置 ZHIPU_API_KEY，资讯使用原文摘录")
    day = args.date or report_date()
    if day > report_date():
        parser.error("--date 不能晚于北京时间今天")
    output = ROOT / "dist"
    cache = ROOT / ".cache" / "archive"
    if args.include_weekly:
        output = output / "weekly-preview"
        cache = ROOT / ".cache" / "weekly-preview"
    dates = build(generate(day, key, force=args.include_weekly), output, cache)
    LOG.info("已生成 %s/index.html，保留 %d 期", output.relative_to(ROOT), len(dates))


if __name__ == "__main__":
    main()

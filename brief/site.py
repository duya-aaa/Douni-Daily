import json
import re
import shutil
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from html import escape
from pathlib import Path
from string import Template
from typing import Any

from .config import REFERENCE_LINKS
from .http import public_url

ASSETS = Path(__file__).resolve().parent.parent / "site"
NAMES = {
    "finance": "财经要闻", "ai": "AI 技术与开源", "hardware": "硬件与存储行情",
    "papers": "重点论文精讲", "satellite": "标准与产业动态",
}
WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
FX_DETAIL = re.compile(r"1\s*美元\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*人民币")


def h(text: object) -> str:
    return escape(str(text), quote=True)


def _format_decimal(raw: str, decimals: int) -> str | None:
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    quantized = value.quantize(Decimal("1." + "0" * decimals) if decimals else Decimal("1"))
    return f"{quantized:,}"


def _format_value(raw: str, decimals: int = 2) -> tuple[str, str]:
    number_part, sep, unit = raw.strip().partition(" ")
    formatted = _format_decimal(number_part, decimals)
    if formatted is None:
        return raw, ""
    return formatted, unit if sep else ""


def _trend_badge(card: dict[str, str]) -> tuple[str, str]:
    name = card.get("name", "")
    if "黄金" in name or "金价" in name:
        tag = "XAU" if "国际" in name else "参考"
        return f'<span class="trend gold-tag">{tag}</span>', "gold"
    detail = (card.get("change") or card.get("detail") or "").strip()
    if not detail.endswith("%"):
        return "", ""
    try:
        change = Decimal(detail[:-1])
    except InvalidOperation:
        return f'<span class="trend flat">{h(detail)}</span>', ""
    if change > 0:
        sign = "" if detail.startswith("+") else "+"
        return f'<span class="trend up">{h(sign + detail)}</span>', ""
    if change < 0:
        return f'<span class="trend down">{h(detail)}</span>', ""
    return f'<span class="trend flat">{h(detail)}</span>', ""


def _quote_foot(card: dict[str, str]) -> str:
    parts = [card["day"], card["source"]]
    detail = card.get("detail", "").strip()
    if detail and not detail.endswith("%"):
        match = FX_DETAIL.search(detail)
        if match and (rate := _format_decimal(match[1], 4)):
            parts.insert(0, f"1 美元 ≈ {rate} 元")
        else:
            parts.insert(0, detail)
    return " · ".join(part for part in parts if part)


def _quote_card(card: dict[str, str], extra_class: str = "", missing_text: str = "今日行情数字暂未取到") -> str:
    name = h(card["name"])
    if "reason" in card:
        classes = " ".join(part for part in ("quote", extra_class) if part)
        body = (f'<div class="quote-top"><h3>{name}</h3><span class="trend flat">暂缺</span></div>'
                f'<p class="value missing">{h(missing_text)}</p>'
                f'<p class="quote-foot">{h(card["reason"])}</p>')
        return f'<article class="{classes}">{body}</article>'
    badge, kind_class = _trend_badge(card)
    classes = " ".join(part for part in ("quote", kind_class, extra_class) if part)
    number_str, unit = _format_value(card["value"], 2)
    unit_label = "USD/oz" if unit == "美元/金衡盎司" else unit
    unit_html = f'<span class="unit">{h(unit_label)}</span>' if unit_label else ""
    body = (f'<div class="quote-top"><h3>{name}</h3>{badge}</div>'
            f'<p class="value">{h(number_str)}{unit_html}</p>'
            f'<p class="quote-foot">{h(_quote_foot(card))}</p>')
    return f'<article class="{classes}">{body}</article>'


def market_html(cards: list[dict[str, str]]) -> str:
    result = []
    for card in cards:
        extra = []
        if "reason" in card and ("黄金" in card["name"] or "金价" in card["name"]):
            extra.append("gold")
        if "人民币" in card["name"]:
            extra.append("gold-wide")
        result.append(_quote_card(card, " ".join(extra)))
    return "".join(result)


def hardware_board_html(cards: list[dict[str, str]]) -> str:
    if not cards:
        return ""
    tiles = "".join(_quote_card(card, "hw", "今日参考价暂未取到") for card in cards)
    return (
        '<div class="hardware-board">'
        '<div class="hardware-board-head">'
        '<strong>存储渠道与海外零售参考价</strong>'
        '<span>直连 CFM闪存市场 · MemoryIndex 美元报价（非模型推算）</span>'
        '</div>'
        f'<div class="hardware-quotes">{tiles}</div>'
        '</div>'
    )


def _section_head(kind: str) -> str:
    ref = REFERENCE_LINKS.get(kind)
    sub = ""
    if ref and public_url(ref[1]):
        sub = (f'<a class="section-sub ref-link" href="{h(ref[1])}" '
               f'target="_blank" rel="noopener noreferrer">参考合集：{h(ref[0])} ↗</a>')
    return f'<div class="section-head"><h2>{NAMES[kind]}</h2>{sub}</div>'


def editorial_html(kind: str, section: dict[str, Any], lead_html: str = "") -> str:
    items = []
    for item in section["items"]:
        entry, notes = item["entry"], item["notes"]
        title, link = h(entry["title"]), entry["url"]
        if public_url(link):
            title = f'<a href="{h(link)}" target="_blank" rel="noopener noreferrer">{title}</a>'
        if kind == "papers" and section["edited"]:
            labels = ("问题", "方法", "结论")
            rows = "".join(f'<div class="paper-row"><dt>{label}</dt><dd>{h(note)}</dd></div>'
                           for label, note in zip(labels, notes, strict=True))
            body = f'<dl class="paper-list">{rows}</dl>'
        else:
            body = "".join(f'<p class="story-body">{h(note)}</p>' for note in notes if note)
        tag = f'<span class="tag-pill">{h(item["category"])}</span>' if item.get("category") else ""
        meta = (f'<p class="meta"><span class="badges">'
                f'<span class="source-pill {h(kind)}">{h(entry["source"])}</span>{tag}</span>'
                f'<span class="date-chip">{h(entry["day"])}</span></p>')
        items.append(f'<article class="story">{meta}<h3>{title}</h3>{body}</article>')
    heading = _section_head(kind)
    if not items:
        return f'{heading}{lead_html}<p class="empty">本期暂未取得符合条件的来源。</p>'
    status = "" if section["edited"] else '<p class="empty">中文提炼暂不可用，以下为来源原文摘录。</p>'
    container = "ai-grid" if kind in {"ai", "hardware"} else "stack"
    return f'{heading}{lead_html}{status}<div class="{container}">{"".join(items)}</div>'


def render(report: dict[str, Any], archive: list[str]) -> str:
    day = report["date"]
    weekday = WEEKDAYS[date.fromisoformat(day).weekday()]
    weekly = report["weekly"]
    sections = report["sections"]
    hardware_quotes = report.get("hardware_quotes") or []
    has_hardware = "hardware" in sections or bool(hardware_quotes)
    visible_kinds = (("finance", "ai")
                     + (("hardware",) if has_hardware else ())
                     + (("papers", "satellite") if weekly else ()))
    total = sum(len(sections.get(kind, {}).get("items", ())) for kind in visible_kinds)
    links = "".join(f'<li><a href="{h(day_link)}.html"'
                    f'{" aria-current=page" if day_link == day else ""}>{h(day_link)}</a></li>'
                    for day_link in archive)
    finance_sec = sections.get("finance", {"items": [], "edited": True})
    ai_sec = sections.get("ai", {"items": [], "edited": True})
    choices = [("all", "全部内容"), ("market", "A股与黄金"),
               ("finance", f"财经要闻 · {len(finance_sec['items'])}"),
               ("ai", f"AI 技术与开源 · {len(ai_sec['items'])}")]
    if has_hardware:
        hw_sec = sections.get("hardware", {"items": [], "edited": True})
        choices.append(("hardware", f"硬件行情 · {len(hw_sec['items'])}"))
    if weekly:
        weekly_count = (len(sections.get("papers", {}).get("items", ()))
                        + len(sections.get("satellite", {}).get("items", ())))
        choices.append(("weekly", f"科研周报 · {weekly_count}"))
    filters = "".join(
        f'<button type="button" data-filter="{kind}" aria-pressed="{str(kind == "all").lower()}">{h(label)}</button>'
        for kind, label in choices
    )
    market = (
        '<div class="section-head"><h2>A 股收盘与黄金报价</h2>'
        '<span class="section-sub">数字直连行情接口 · 非模型推算</span></div>'
        '<div class="quotes">' + market_html(report["market"]) + "</div>"
    )
    content = [f'<section data-category="market">{market}</section>']
    daily_columns = "".join(f'<section data-category="{kind}">{editorial_html(kind, sections.get(kind, {"items": [], "edited": True}))}</section>'
                            for kind in ("finance", "ai"))
    content.append(f'<div class="daily-grid">{daily_columns}</div>')
    if has_hardware:
        hw_sec = sections.get("hardware", {"items": [], "edited": True})
        content.append(
            f'<section data-category="hardware">'
            f'{editorial_html("hardware", hw_sec, hardware_board_html(hardware_quotes))}'
            f'</section>'
        )
    if weekly:
        weekly_head = (
            '<div class="weekly-head">'
            '<div class="weekly-title"><span class="weekly-badge">每周一更新</span>'
            '<h2>卫星通信科研周报</h2></div>'
            '<span class="section-sub">IEEE · OpenAlex · arXiv · 3GPP NTN</span></div>'
        )
        weekly_body = '<div class="weekly-grid">' + "".join(
            f'<div>{editorial_html(kind, sections.get(kind, {"items": [], "edited": True}))}</div>'
            for kind in ("papers", "satellite")
        ) + "</div>"
        content.append(f'<section class="weekly" data-category="weekly">{weekly_head}{weekly_body}</section>')
    template = Template((ASSETS / "index.html").read_text(encoding="utf-8"))
    return template.substitute(
        day=h(day), weekday=h(weekday), total=total,
        archive=links, filters=filters, content="".join(content),
    )


def write_text(path: Path, value: str) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(value, encoding="utf-8")
    temp.replace(path)


def dated_files(folder: Path, suffix: str) -> dict[date, Path]:
    files = {}
    for path in folder.glob(f"????-??-??.{suffix}"):
        try:
            day = date.fromisoformat(path.stem)
        except ValueError:
            continue
        files[day] = path
    return files


def build(report: dict[str, Any], output: Path, cache: Path) -> list[str]:
    output.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    day = date.fromisoformat(report["date"])
    write_text(cache / f"{day}.json", json.dumps(report, ensure_ascii=False, default=str))
    records = dated_files(cache, "json")
    start = max(records) - timedelta(days=29)
    retained = sorted((d for d in records if d >= start), reverse=True)
    names = [str(d) for d in retained]
    for archived_day in retained:
        data = json.loads(records[archived_day].read_text(encoding="utf-8"))
        page = render(data, names)
        write_text(output / f"{archived_day}.html", page)
        if archived_day == retained[0]:
            write_text(output / "index.html", page)
    for asset in ("style.css", "filter.js", "_routes.json"):
        shutil.copyfile(ASSETS / asset, output / asset)
    for d, path in dated_files(output, "html").items():
        if d not in retained:
            path.unlink()
    for d, path in records.items():
        if d < start:
            path.unlink()
    return names

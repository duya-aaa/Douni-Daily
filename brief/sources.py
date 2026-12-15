import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from itertools import zip_longest
from time import sleep
from urllib.parse import urlencode
from xml.etree import ElementTree as ET

from .config import (
    AI,
    AI_MIXED_SOURCES,
    AI_TERMS,
    BEIJING,
    FINANCE,
    HARDWARE,
    HARDWARE_TERMS,
    HF_ORGS,
    IEEE,
    NTN_TERMS,
    SATELLITE_NEWS,
)
from .http import FetchError, checked, get_json, public_url, request

PATH_DATE = re.compile(r"/([0-9]{4})([-/]?)([0-9]{2})\2([0-9]{2})/")
NTN_PATTERN = re.compile(r"\b(?:" + "|".join(NTN_TERMS) + r")\b", re.IGNORECASE)
def _keyword_pattern(terms: tuple[str, ...]) -> re.Pattern[str]:
    parts = [f"(?<![A-Za-z]){term}(?![A-Za-z])" if term.isascii() and term.isalpha() else term for term in terms]
    return re.compile("|".join(parts), re.IGNORECASE)


AI_PATTERN = _keyword_pattern(AI_TERMS)
HARDWARE_PATTERN = _keyword_pattern(HARDWARE_TERMS)
OPENALEX_TERMS = ("satellite communication", "non-terrestrial network", "LEO satellite")


@dataclass(frozen=True)
class Entry:
    title: str
    url: str
    source: str
    day: date
    excerpt: str


class TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def plain(value: str, limit: int) -> str:
    parser = TextParser()
    parser.feed(value)
    parser.close()
    return " ".join(" ".join(parser.parts).split())[:limit]


def source_date(value: str) -> date:
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        stamp = parsedate_to_datetime(value)
    return stamp.astimezone(BEIJING).date() if stamp.utcoffset() is not None else stamp.date()


def relevant(text: str) -> bool:
    return NTN_PATTERN.search(re.sub(r"[\s\-\u2010-\u2015]+", " ", text)) is not None


def date_from_path(values: tuple[str, ...], start: date, target: date) -> date | None:
    for value in values:
        for year, _, month, day in PATH_DATE.findall(value):
            try:
                parsed = date(int(year), int(month), int(day))
            except ValueError:
                continue
            if start <= parsed <= target:
                return parsed
    return None


def parse_feed(body: bytes, label: str, target: date, days: int, *, ntn: bool = False,
               matcher: Callable[[str, str], bool] | None = None) -> list[Entry]:
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise FetchError("数据校验失败") from None
    if root.tag.split("}")[-1].lower() not in {"rss", "feed", "rdf"}:
        raise FetchError("数据校验失败")
    start = target - timedelta(days=days)
    rows = []
    for node in [*root.findall(".//{*}item"), *root.findall(".//{*}entry")]:
        def field(*names: str) -> str:
            for name in names:
                item = node.find(f"{{*}}{name}")
                if item is not None:
                    return "".join(item.itertext()).strip()
            return ""

        link = next((el.get("href") or (el.text or "").strip() for el in node.findall("{*}link")
                     if el.get("rel", "alternate") == "alternate"), "")
        if not public_url(link):
            continue
        content = tuple(field(name) for name in ("description", "summary", "encoded", "content"))
        try:
            day = source_date(field("pubDate", "published", "date", "updated"))
        except (ValueError, TypeError, OverflowError):
            # 原始内容的图片地址可能带日期，需在去除 HTML 属性之前解析。
            day = date_from_path((link, field("guid", "id"), *content), start, target)
        title = plain(field("title"), 300)
        excerpt = plain(next((value for value in content if value), ""), 1000)
        if (day is not None and start <= day <= target and title
                and (not ntn or relevant(f"{title} {excerpt}"))
                and (not matcher or matcher(title, excerpt))):
            rows.append(Entry(title, link, label, day, excerpt))
    return sorted(rows, key=lambda row: row.day, reverse=True)[:12]


def fetch_feeds(feeds: tuple[tuple[str, str], ...], target: date, days: int,
                *, ntn: bool = False,
                matcher_for: Callable[[str], Callable[[str, str], bool] | None] | None = None) -> list[Entry]:
    rows = []
    for label, url in feeds:
        matcher = matcher_for(label) if matcher_for else None
        batch, _ = checked(label, lambda: parse_feed(request(url), label, target, days,
                                                     ntn=ntn, matcher=matcher))
        rows.extend(batch or [])
    return rows


def openalex(term: str, target: date) -> list[Entry]:
    start = target - timedelta(days=28)
    query = urlencode({
        "search": term, "filter": f"from_publication_date:{start},to_publication_date:{target},type:article|conference-paper",
        "sort": "publication_date:desc", "per_page": 30,
        "select": "display_name,doi,publication_date,primary_location,abstract_inverted_index",
    })
    data = get_json(f"https://api.openalex.org/works?{query}")
    rows = []
    for work in data["results"]:
        if not isinstance(work, dict):
            continue
        location = work.get("primary_location") or {}
        source = location.get("source") or {}
        venue = source.get("display_name") or ""
        if source.get("type") not in {"journal", "conference"}:
            continue
        title = plain(work.get("display_name") or "", 300)
        words = work.get("abstract_inverted_index") or {}
        excerpt = " ".join(word for _, word in sorted((i, word) for word, indices in words.items()
                                                       for i in indices))[:1000]
        link = next((link for link in (work.get("doi"), location.get("landing_page_url"))
                     if public_url(link)), "")
        try:
            day = date.fromisoformat(work.get("publication_date") or "")
        except ValueError:
            continue
        if venue and link and title and start <= day <= target and relevant(f"{title} {excerpt}"):
            rows.append(Entry(title, link, venue, day, excerpt))
    # 在近期候选中优先保留 IEEE 期刊/会议，同时覆盖其他正式渠道。
    return sorted(rows, key=lambda row: ("ieee" in row.source.casefold(), row.day), reverse=True)[:12]


def arxiv(target: date) -> list[Entry]:
    query = urlencode({
        "search_query": '(cat:cs.NI OR cat:eess.SP OR cat:cs.IT) AND (all:satellite OR all:"non-terrestrial network")',
        "sortBy": "submittedDate", "sortOrder": "descending", "max_results": 30,
    })
    return parse_feed(request(f"https://export.arxiv.org/api/query?{query}"),
                      "arXiv · 预印本", target, 14, ntn=True)


def deduplicate(rows: list[Entry], limit: int) -> list[Entry]:
    titles, urls, selected = set(), set(), []
    for row in rows:
        title = "".join(c for c in row.title.casefold() if c.isalnum())
        if title in titles or row.url in urls:
            continue
        titles.add(title)
        urls.add(row.url)
        selected.append(row)
        if len(selected) == limit:
            break
    return selected


def balanced(rows: list[Entry], limit: int, per_source: int) -> list[Entry]:
    by_source: dict[str, list[Entry]] = {}
    for row in rows:
        by_source.setdefault(row.source, []).append(row)
    groups = [deduplicate(group, per_source) for group in by_source.values()]
    interleaved = [row for batch in zip_longest(*groups) for row in batch if row is not None]
    return deduplicate(interleaved, limit)


def _ai_matcher(label: str) -> Callable[[str, str], bool] | None:
    if label not in AI_MIXED_SOURCES:
        return None
    return lambda title, excerpt: AI_PATTERN.search(f"{title} {excerpt}") is not None


def _hardware_matcher(label: str) -> Callable[[str, str], bool] | None:
    return lambda title, _excerpt: HARDWARE_PATTERN.search(title) is not None


def hn_hot(target: date) -> list[Entry]:
    data = get_json("https://hn.algolia.com/api/v1/search?tags=front_page")
    start = target - timedelta(days=5)
    rows = []
    for hit in data.get("hits") or []:
        if not isinstance(hit, dict):
            continue
        title = plain(hit.get("title") or "", 300)
        object_id = str(hit.get("objectID") or "").strip()
        link = hit.get("url") or (f"https://news.ycombinator.com/item?id={object_id}" if object_id else "")
        if not title or not public_url(link):
            continue
        try:
            day = source_date(hit.get("created_at") or "")
        except (ValueError, TypeError, OverflowError):
            continue
        if not start <= day <= target or not AI_PATTERN.search(f"{title} {link}"):
            continue
        points = int(hit.get("points") or 0)
        rows.append((points, Entry(title, link, "Hacker News", day, f"Hacker News 热榜（{points} 赞）：{title}")))
    return [row for _, row in sorted(rows, key=lambda item: (item[0], item[1].day), reverse=True)[:8]]


def _hf_org_models(org: str, target: date) -> tuple[tuple[int, int, date], Entry] | None:
    start = target - timedelta(days=3)
    query = urlencode({"author": org, "sort": "lastModified", "direction": "-1", "limit": 5})
    models = get_json(f"https://huggingface.co/api/models?{query}")
    if not isinstance(models, list):
        raise ValueError("invalid model list")
    best: tuple[tuple[int, int, date], Entry] | None = None
    for item in models:
        if not isinstance(item, dict):
            continue
        model_id = str(item.get("id") or "").strip()
        link = f"https://huggingface.co/{model_id}"
        if not model_id or not public_url(link):
            continue
        try:
            day = source_date(item.get("lastModified") or "")
        except (ValueError, TypeError, OverflowError):
            continue
        if not start <= day <= target:
            continue
        likes = int(item.get("likes") or 0)
        downloads = int(item.get("downloads") or 0)
        pipeline = str(item.get("pipeline_tag") or "").strip()
        note = f"（任务：{pipeline}）" if pipeline else ""
        entry = Entry(
            f"{model_id} 开源模型上新",
            link,
            "Hugging Face 开源上新",
            day,
            f"开源机构 {org} 于 {day} 发布或更新模型 {model_id}{note}，当前 {likes} likes。",
        )
        score = (likes, downloads, day)
        if best is None or score > best[0]:
            best = (score, entry)
    return best


def hf_releases(target: date) -> list[Entry]:
    picked: list[tuple[tuple[int, int, date], Entry]] = []
    for org in HF_ORGS:
        row, _ = checked(f"Hugging Face / {org}", lambda: _hf_org_models(org, target))
        if row is not None:
            picked.append(row)
    return [entry for _, entry in sorted(picked, key=lambda item: item[0], reverse=True)[:8]]


def collect_news(target: date, weekly: bool) -> dict[str, list[Entry]]:
    finance_rows = fetch_feeds(FINANCE, target, 3)
    hn_rows, _ = checked("Hacker News 热榜", lambda: hn_hot(target))
    ai_rows = (hn_rows or []) + fetch_feeds(AI, target, 5, matcher_for=_ai_matcher) + hf_releases(target)
    hardware_rows = fetch_feeds(HARDWARE, target, 4, matcher_for=_hardware_matcher)
    result = {
        "finance": balanced(finance_rows, 24, 8),
        "ai": balanced(ai_rows, 30, 5),
        "hardware": balanced(hardware_rows, 24, 6),
    }
    if weekly:
        papers = []
        for index, term in enumerate(OPENALEX_TERMS):
            if index:
                sleep(0.35)
            rows, _ = checked(f"OpenAlex / {term}", lambda: openalex(term, target))
            papers.extend(rows or [])
        ieee = fetch_feeds(IEEE, target, 35, ntn=True)
        preprints, _ = checked("arXiv", lambda: arxiv(target))
        result["papers"] = deduplicate(ieee[:6] + papers[:18] + (preprints or [])[:8] + papers[18:], 30)
        result["satellite"] = deduplicate(fetch_feeds(SATELLITE_NEWS, target, 10, ntn=True), 18)
    return result

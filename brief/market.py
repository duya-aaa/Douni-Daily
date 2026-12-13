import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from html import unescape
from html.parser import HTMLParser
from time import sleep
from typing import Any, Callable
from urllib.parse import quote, urlencode

from .config import BEIJING
from .http import FetchError, checked, get_json, request

INDICES = (
    ("上证指数", "1.000001", "sh000001"),
    ("深证成指", "0.399001", "sz399001"),
    ("创业板指", "0.399006", "sz399006"),
)
TROY_OUNCE = Decimal("31.1034768")
INDEX_REQUEST_DELAY = 0.4
TENCENT_DAILY = "腾讯历史日线"
CFM_URL = "https://www.chinaflashmarket.com/"
MEMORYINDEX_URL = "https://memoryindex.io/ram-prices"
CFM_ITEMS = (
    ("ddrchannel", "DDR5 UDIMM 16GB 5600", "渠道 DDR5 16GB", "5600 渠道本周价 · 美元"),
    ("ssdchannel", "SSD(PCIe 4.0) 1TB", "渠道 1TB SSD", "PCIe 4.0 渠道本周价 · 美元"),
)
MEMORYINDEX_ITEMS = (
    ("RTL-32G", "海外零售 DDR5 32G", "6000 C30 套条均价 · 美元"),
    ("NAND-TLC-512G", "512Gb TLC 闪存颗粒", "NAND 现货参考 · 美元"),
)


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._row = []
        elif tag in {"th", "td"} and self._row is not None:
            self._cell = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"th", "td"} and self._row is not None and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if any(self._row):
                self.rows.append(self._row)
            self._row = None


def _parse_usd(raw: str) -> Decimal:
    cleaned = unescape(raw).replace("$", "").replace(",", "").strip()
    return number(cleaned)


def _parse_pct(raw: str) -> str:
    cleaned = unescape(raw).strip()
    if not cleaned.endswith("%"):
        raise ValueError("invalid percent")
    number(cleaned[:-1], positive=False)
    return cleaned


def number(value: Any, *, positive: bool = True) -> Decimal:
    if isinstance(value, (bool, float)) or not isinstance(value, (Decimal, str, int)):
        raise ValueError("invalid number")
    result = Decimal(value)
    if not result.is_finite() or (positive and result <= 0):
        raise ValueError("invalid number")
    return result


def recent(day: date, target: date, max_age: int, min_age: int = 0) -> None:
    if not min_age <= (target - day).days <= max_age:
        raise FetchError("无符合日期的数据")


def eastmoney(symbol: str, target: date) -> tuple[date, Decimal, str]:
    query = urlencode({
        "secid": symbol, "klt": 101, "fqt": 0, "lmt": 12,
        "end": (target - timedelta(days=1)).strftime("%Y%m%d"),
        "fields1": "f1,f2,f3,f4,f5,f6", "fields2": "f51,f53,f59",
    })
    rows = get_json(f"https://push2his.eastmoney.com/api/qt/stock/kline/get?{query}")["data"]["klines"]
    day, close, change = rows[-1].split(",")
    number(change, positive=False)
    return date.fromisoformat(day), number(close), change


def tencent(symbol: str, target: date) -> tuple[date, Decimal, str]:
    payload = request(f"https://qt.gtimg.cn/q={symbol}").decode("gb18030")
    fields = payload.split('"')[1].split("~")
    if fields[2] != symbol[2:]:
        raise ValueError("unexpected symbol")
    stamp = datetime.strptime(fields[30], "%Y%m%d%H%M%S")
    if stamp.hour < 15 or stamp.date() >= target:
        raise FetchError("无符合日期的数据")
    number(fields[32], positive=False)
    return stamp.date(), number(fields[3]), fields[32]


def tencent_daily(symbol: str, target: date) -> tuple[date, Decimal, str]:
    start = target - timedelta(days=20)
    end = target - timedelta(days=1)
    # 第六个参数必须存在，留空指定不复权日线。
    query = urlencode({"param": f"{symbol},day,{start},{end},20,"})
    data = get_json(f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?{query}")
    closes = {}
    for fields in data["data"][symbol]["day"]:
        day = date.fromisoformat(fields[0])
        if start <= day < target and day.weekday() < 5:
            closes[day] = number(fields[2])
    dates = sorted(closes)
    if len(dates) < 2:
        raise FetchError("无符合日期的数据")
    previous_day, day = dates[-2:]
    recent(day, target, 8, 1)
    close = closes[day]
    # 日线接口不含百分比，按同一来源的两个相邻交易日收盘点位计算。
    change = (close - closes[previous_day]) * 100 / closes[previous_day]
    return day, close, f"{change:.2f}"


def yahoo_rows(symbol: str) -> dict[date, Decimal]:
    query = urlencode({"interval": "1d", "range": "1mo"})
    data = get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol, safe='')}?{query}")
    series = data["chart"]["result"][0]
    closes = series["indicators"]["quote"][0]["close"]
    zone = timezone(timedelta(seconds=series["meta"]["gmtoffset"]))
    return {datetime.fromtimestamp(stamp, zone).date(): number(close)
            for stamp, close in zip(series["timestamp"], closes, strict=True) if close is not None}


def yahoo_fx(day: date) -> Decimal:
    rows = yahoo_rows("CNY=X")
    if day not in rows:
        raise FetchError("无符合日期的数据")
    return rows[day]


def spot(target: date) -> tuple[date, Decimal]:
    data = get_json("https://api.gold-api.com/price/XAU")
    if data["symbol"] != "XAU":
        raise ValueError("unexpected symbol")
    timestamp = datetime.fromisoformat(data["updatedAt"])
    if timestamp.utcoffset() is None or timestamp > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise FetchError("无符合日期的数据")
    day = timestamp.astimezone(BEIJING).date()
    recent(day, target, 3)
    return day, number(data["price"])


def futures(target: date) -> tuple[date, Decimal]:
    # 美东日线按交易所日期标注。早报只取已结束交易日。
    rows = yahoo_rows("GC=F")
    days = [day for day in rows if 1 <= (target - day).days <= 4 and day.weekday() < 5]
    if not days:
        raise FetchError("无符合日期的数据")
    day = max(days)
    return day, rows[day]


def frankfurter(day: date) -> Decimal:
    data = get_json(f"https://api.frankfurter.dev/v1/{day}?base=USD&symbols=CNY")
    if data["date"] != str(day) or data["base"] != "USD":
        raise FetchError("无符合日期的数据")
    return number(data["rates"]["CNY"])


def collect_market(target: date) -> list[dict[str, str]]:
    cards = []
    requested_index = False
    for name, em, tx in INDICES:
        reasons = []
        providers = (
            ("东方财富", eastmoney, em),
            ("腾讯行情", tencent, tx),
            (TENCENT_DAILY, tencent_daily, tx),
        )
        for source, function, symbol in providers:
            def load() -> tuple[date, Decimal, str]:
                day, close, change = function(symbol, target)
                recent(day, target, 8, 1)
                return day, close, change

            if requested_index:
                sleep(INDEX_REQUEST_DELAY)
            requested_index = True
            row, reason = checked(f"{name} / {source}", load)
            if function is eastmoney and reason in {"网络错误", "超时"}:
                sleep(INDEX_REQUEST_DELAY)
                row, reason = checked(f"{name} / {source}（重试）", load)
            if row:
                cards.append(index_card(name, source, row))
                break
            reasons.append(reason)
        else:
            cards.append(unavailable(name, reasons))

    reasons = []
    for source, name, function in (
        ("Gold API", "国际现货黄金", spot), ("Yahoo Finance", "COMEX 黄金期货", futures),
    ):
        row, reason = checked(f"国际金价 / {source}", lambda: function(target))
        if row:
            day, price = row
            cards.append({"name": name, "day": str(day), "value": f"{price:f} 美元/金衡盎司",
                          "source": source})
            cards.append(convert(day, price, source))
            break
        reasons.append(reason)
    else:
        cards.extend([unavailable("国际金价", reasons),
                      unavailable("人民币金价参考", ["缺少国际金价"])])
    return cards


def index_card(name: str, source: str, row: tuple[date, Decimal, str]) -> dict[str, str]:
    day, close, change = row
    detail = f"{change}%"
    if source == TENCENT_DAILY:
        detail += " · 由相邻收盘点位计算"
    return {"name": name, "day": str(day), "value": f"{close:f} 点",
            "detail": detail, "source": source}


def unavailable(name: str, reasons: list[str]) -> dict[str, str]:
    return {"name": name, "reason": " / ".join(dict.fromkeys(reasons))}


def convert(day: date, price: Decimal, gold_source: str) -> dict[str, str]:
    name = "人民币金价参考"
    sources: tuple[tuple[str, Callable[[date], Decimal]], ...] = (
        ("Frankfurter", frankfurter), ("Yahoo Finance", yahoo_fx),
    )
    reasons = []
    for source, function in sources:
        rate, reason = checked(f"美元兑人民币 / {source}", lambda: function(day))
        if rate is not None:
            return {"name": name, "day": str(day), "value": f"{price * rate / TROY_OUNCE:.2f} 元/克",
                    "detail": f"同日汇率换算 · 1 美元 = {rate:f} 人民币",
                    "source": f"{gold_source} / {source}"}
        reasons.append(reason)
    return unavailable(name, reasons)


def cfm_quotes(target: date) -> dict[str, dict[str, str]]:
    html = request(CFM_URL).decode("utf-8", errors="replace")
    parsed: dict[str, dict[str, str]] = {}
    for slug, product, name, detail in CFM_ITEMS:
        match = re.search(
            rf'href="/price/{slug}".*?(\d{{4}}-\d{{2}}-\d{{2}})\s+\d{{2}}:\d{{2}}.*?<table[^>]*>(.*?)</table>',
            html,
            re.S,
        )
        if not match:
            continue
        day = date.fromisoformat(match[1])
        recent(day, target, 10)
        parser = _TableParser()
        parser.feed(match[2])
        parser.close()
        for row in parser.rows:
            if len(row) >= 4 and row[0] == product:
                price = _parse_usd(row[1])
                pct = _parse_pct(row[3])
                parsed[name] = {
                    "name": name, "day": str(day), "value": f"${price:,.2f}",
                    "detail": detail, "change": pct, "source": "CFM闪存市场",
                }
                break
    if not parsed:
        raise FetchError("数据校验失败")
    return parsed


def memoryindex_quotes(target: date) -> dict[str, dict[str, str]]:
    html = request(MEMORYINDEX_URL).decode("utf-8", errors="replace")
    stamp_match = re.search(r'Last updated.*?dateTime="([0-9T:.Z+-]+)"', html)
    if not stamp_match:
        raise FetchError("数据校验失败")
    stamp = datetime.fromisoformat(stamp_match[1].replace("Z", "+00:00"))
    day = stamp.astimezone(BEIJING).date() if stamp.utcoffset() is not None else stamp.date()
    recent(day, target, 4)
    parsed: dict[str, dict[str, str]] = {}
    for slug, name, detail in MEMORYINDEX_ITEMS:
        match = re.search(
            r">" + re.escape(slug) + r"</span><span[^>]*>\$([0-9,.]+)</span><span[^>]*>([+-]?[0-9.]+%)</span>",
            html,
        )
        if not match:
            continue
        price = _parse_usd(match[1])
        pct = _parse_pct(match[2])
        parsed[name] = {
            "name": name, "day": str(day), "value": f"${price:,.2f}",
            "detail": detail, "change": pct, "source": "MemoryIndex",
        }
    if not parsed:
        raise FetchError("数据校验失败")
    return parsed


def collect_hardware_quotes(target: date) -> list[dict[str, str]]:
    cards: list[dict[str, str]] = []
    cfm_data, cfm_reason = checked("存储渠道报价 / CFM闪存市场", lambda: cfm_quotes(target))
    for _, _, name, _ in CFM_ITEMS:
        if cfm_data and name in cfm_data:
            cards.append(cfm_data[name])
        else:
            cards.append(unavailable(name, [cfm_reason or "数据校验失败"]))
    mi_data, mi_reason = checked("存储现货与零售 / MemoryIndex", lambda: memoryindex_quotes(target))
    for _, name, _ in MEMORYINDEX_ITEMS:
        if mi_data and name in mi_data:
            cards.append(mi_data[name])
        else:
            cards.append(unavailable(name, [mi_reason or "数据校验失败"]))
    return cards

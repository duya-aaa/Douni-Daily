from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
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

import gzip
import json
import logging
from zlib import error as ZlibError
from collections.abc import Callable
from decimal import Decimal
from http.client import HTTPException
from typing import Any, TypeVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

T = TypeVar("T")
LOG = logging.getLogger("industry-brief")
DATA_ERRORS = (ValueError, KeyError, TypeError, IndexError, ArithmeticError, AttributeError)


class FetchError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def public_url(value: object) -> bool:
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value):
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme in {"http", "https"} and bool(parts.hostname)
    except ValueError:
        return False


def request(url: str, *, timeout: int = 12, payload: dict | None = None,
            key: str = "") -> bytes:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; IndustryBrief/1.0)"}
    body = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        headers["Content-Type"] = "application/json"
    outgoing = Request(url, data=body, headers=headers)
    if payload is not None:
        outgoing.add_unredirected_header("Authorization", f"Bearer {key}")
    try:
        with urlopen(outgoing, timeout=timeout) as response:
            content = response.read(4_000_001)
            if len(content) > 4_000_000:
                raise FetchError("响应过大")
            encoding = response.headers.get("Content-Encoding", "").lower()
            if encoding == "gzip" or content.startswith(b"\x1f\x8b"):
                try:
                    content = gzip.decompress(content)
                except (OSError, EOFError, ZlibError):
                    raise FetchError("数据校验失败") from None
                if len(content) > 4_000_000:
                    raise FetchError("响应过大")
            return content
    except HTTPError as error:
        reason = {429: "限流", 401: "鉴权失败", 403: "访问受限", 418: "访问受限"}.get(error.code)
        raise FetchError(reason or ("服务端错误" if error.code >= 500 else "HTTP 请求失败")) from None
    except TimeoutError:
        raise FetchError("超时") from None
    except URLError as error:
        raise FetchError("超时" if isinstance(error.reason, TimeoutError) else "网络错误") from None
    except (OSError, HTTPException):
        raise FetchError("网络错误") from None


def get_json(url: str, **kwargs: Any) -> Any:
    return json.loads(request(url, **kwargs), parse_float=Decimal)


def checked(label: str, fetch: Callable[[], T]) -> tuple[T | None, str]:
    try:
        result = fetch()
    except FetchError as error:
        reason = error.reason
    except DATA_ERRORS:
        reason = "数据校验失败"
    else:
        LOG.info("%s｜成功%s", label, f"（{len(result)} 条有效候选）" if isinstance(result, list) else "")
        return result, ""
    LOG.warning("%s｜%s", label, reason)
    return None, reason

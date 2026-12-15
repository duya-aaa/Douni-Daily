import gzip
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from unittest.mock import call, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from brief import http, market, model, sources
from brief.__main__ import generate, include_weekly, report_date
from brief.site import build, render

MONDAY = date(2026, 12, 7)
TUESDAY = MONDAY + timedelta(days=1)
ENTRY = sources.Entry("卫星网络研究", "https://example.org/article", "IEEE", MONDAY, "使用波束赋形")
RSS = b"""<rss version="2.0"><channel><item><title>Satellite NTN</title>
<link>https://example.org/a?x=1&amp;y=2</link><description>&lt;b&gt;Beam&lt;/b&gt;</description>
<pubDate>Mon, 07 Dec 2026 01:00:00 GMT</pubDate></item></channel></rss>"""


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))


class OfflineTests(unittest.TestCase):
    def setUp(self) -> None:
        blocked = patch("brief.http.urlopen", side_effect=AssertionError("offline tests must not use the network"))
        blocked.start()
        self.addCleanup(blocked.stop)
        for target in ("brief.market.sleep", "brief.sources.sleep"):
            delay = patch(target)
            delay.start()
            self.addCleanup(delay.stop)

    def test_market_parses_numbers_and_exact_date_conversion(self) -> None:
        def api(url: str) -> dict:
            if "eastmoney" in url:
                self.assertIn("end=20261207", url)
                return {"data": {"klines": ["2026-12-07,3012.50,-0.31"]}}
            if "gold-api" in url:
                return {"symbol": "XAU", "price": Decimal("3110.34768"),
                        "updatedAt": "2026-12-07T20:00:00Z"}
            self.assertIn("2026-12-08?", url)
            return {"date": str(TUESDAY), "base": "USD", "rates": {"CNY": Decimal("7.00")}}

        with patch("brief.market.get_json", side_effect=api), patch("brief.market.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 12, 8, 1, tzinfo=timezone.utc)
            clock.fromisoformat.side_effect = datetime.fromisoformat
            cards = market.collect_market(TUESDAY)
        self.assertEqual([card["value"] for card in cards[:3]], ["3012.50 点"] * 3)
        self.assertEqual(cards[0]["detail"], "-0.31%")
        self.assertEqual(cards[0]["day"], str(MONDAY))
        self.assertEqual(cards[3]["value"], "3110.34768 美元/金衡盎司")
        self.assertEqual(cards[4]["value"], "700.00 元/克")
        self.assertIn("同日汇率换算", cards[4]["detail"])

    def test_tencent_fallback_keeps_published_percent_and_rejects_intraday(self) -> None:
        fields = [""] * 33
        fields[2], fields[3], fields[30], fields[32] = "000001", "3388.30", "20261207150003", "0.24"
        with patch("brief.market.request", return_value=('v_sh000001="' + "~".join(fields) + '";').encode()):
            self.assertEqual(market.tencent("sh000001", TUESDAY), (MONDAY, Decimal("3388.30"), "0.24"))
            with self.assertRaises(http.FetchError):
                market.tencent("sh000001", MONDAY)

    def test_tencent_daily_uses_previous_trading_day_even_with_newer_rows(self) -> None:
        rows = [["2026-12-08", "3400.00", "3500.00"],
                ["2026-12-04", "3300.00", "3300.00"],
                ["2026-12-07", "3301.00", "3333.00"],
                ["2026-12-09", "3400.00", "3700.00"]]
        with patch("brief.market.get_json", return_value={"data": {"sh000001": {"day": rows}}}) as fetch:
            self.assertEqual(market.tencent_daily("sh000001", TUESDAY),
                             (MONDAY, Decimal("3333.00"), "1.00"))
            param = parse_qs(urlsplit(fetch.call_args.args[0]).query)["param"][0]
            self.assertEqual(param.split(","), ["sh000001", "day",
                             str(TUESDAY - timedelta(days=20)), str(MONDAY), "20", ""])
            with self.assertRaisesRegex(http.FetchError, "无符合日期"):
                market.tencent_daily("sh000001", MONDAY)

    def test_index_fallback_order_and_transient_retry(self) -> None:
        events = []

        def api(url: str) -> dict:
            params = parse_qs(urlsplit(url).query)
            if "eastmoney" in url:
                secid = params["secid"][0]
                events.append(("eastmoney", secid))
                if secid == "1.000001":
                    raise http.FetchError("超时")
                if secid == "0.399001":
                    raise http.FetchError("限流")
                return {"data": {"klines": ["2026-12-07,1000.00,-0.50"]}}
            if "fqkline" in url:
                symbol = params["param"][0].split(",")[0]
                events.append(("daily", symbol))
                return {"data": {symbol: {"day": [["2026-12-04", "3300", "3300"],
                                                  ["2026-12-07", "3301", "3333"]]}}}
            raise http.FetchError("限流")

        def snapshot(url: str) -> bytes:
            symbol = parse_qs(urlsplit(url).path.removeprefix("/"))["q"][0]
            events.append(("snapshot", symbol))
            fields = [""] * 33
            fields[2], fields[3], fields[30], fields[32] = symbol[2:], "3500.00", "20261208150100", "0.24"
            return ('v_' + symbol + '="' + "~".join(fields) + '";').encode()

        with patch("brief.market.get_json", side_effect=api), \
             patch("brief.market.request", side_effect=snapshot), \
             patch("brief.market.sleep") as delay, self.assertLogs("industry-brief"):
            cards = market.collect_market(TUESDAY)
        self.assertEqual(events, [("eastmoney", "1.000001"), ("eastmoney", "1.000001"),
                                  ("snapshot", "sh000001"), ("daily", "sh000001"),
                                  ("eastmoney", "0.399001"), ("snapshot", "sz399001"), ("daily", "sz399001"),
                                  ("eastmoney", "0.399006")])
        self.assertEqual(delay.call_args_list, [call(0.4)] * (len(events) - 1))
        self.assertEqual([card["source"] for card in cards[:3]], ["腾讯历史日线", "腾讯历史日线", "东方财富"])
        self.assertEqual(cards[0]["detail"], "1.00% · 由相邻收盘点位计算")

    def test_http_maps_actual_429_to_controlled_reason(self) -> None:
        with patch("brief.http.urlopen", side_effect=HTTPError("https://example.org", 429, "raw", {}, None)):
            with self.assertRaisesRegex(http.FetchError, "^限流$"):
                http.request("https://example.org")

    def test_all_market_sources_rate_limited_news_still_renders(self) -> None:
        with patch("brief.market.get_json", side_effect=http.FetchError("限流")), \
             patch("brief.market.request", side_effect=http.FetchError("限流")), \
             patch("brief.__main__.collect_news", return_value={"finance": [ENTRY], "ai": []}), \
             self.assertLogs("industry-brief", "WARNING") as logs:
            report = generate(TUESDAY, "")
        page = render(report, [str(TUESDAY)])
        self.assertEqual(page.count("今日行情数字暂未取到"), 5)
        self.assertIn("限流", page)
        self.assertIn(ENTRY.url, page)
        self.assertIn("Gold API｜限流", "\n".join(logs.output))
        self.assertIn("Yahoo Finance｜限流", "\n".join(logs.output))
        self.assertNotIn("美元/金衡盎司", page)

    def test_stale_quote_and_mismatched_fx_are_rejected(self) -> None:
        with self.assertRaisesRegex(http.FetchError, "无符合日期"):
            market.recent(TUESDAY - timedelta(days=9), TUESDAY, 8)
        with patch("brief.market.get_json", return_value={"date": str(MONDAY), "base": "USD",
                                                         "rates": {"CNY": Decimal("7")}}):
            with self.assertRaisesRegex(http.FetchError, "无符合日期"):
                market.frankfurter(TUESDAY)

    def test_gold_falls_back_to_futures_and_keeps_usd_when_fx_is_missing(self) -> None:
        stamp = int(datetime(2026, 12, 7, 14, tzinfo=timezone.utc).timestamp())

        def api(url: str) -> dict:
            if "eastmoney" in url:
                return {"data": {"klines": ["2026-12-07,3012.50,-0.31"]}}
            if "gold-api" in url:
                raise http.FetchError("超时")
            if "GC%3DF" in url:
                return {"chart": {"result": [{"timestamp": [stamp], "meta": {"gmtoffset": -18000},
                                              "indicators": {"quote": [{"close": [Decimal("3123.50")]}]}}]}}
            raise http.FetchError("限流")

        with patch("brief.market.get_json", side_effect=api), self.assertLogs("industry-brief"):
            cards = market.collect_market(TUESDAY)
        self.assertEqual(cards[3]["name"], "COMEX 黄金期货")
        self.assertEqual(cards[3]["value"], "3123.50 美元/金衡盎司")
        self.assertEqual(cards[3]["day"], str(MONDAY))
        self.assertEqual(cards[4], {"name": "人民币金价参考", "reason": "限流"})

    def test_source_failure_does_not_discard_other_feeds(self) -> None:
        feeds = (("坏源", "https://bad.example"), ("好源", "https://good.example"))
        with patch("brief.sources.request", side_effect=[http.FetchError("超时"), RSS]):
            rows = sources.fetch_feeds(feeds, MONDAY, 5)
        self.assertEqual(rows, [sources.Entry("Satellite NTN", "https://example.org/a?x=1&y=2",
                                              "好源", MONDAY, "Beam")])
        self.assertEqual(sources.parse_feed(RSS, "好源", MONDAY - timedelta(days=1), 3, ntn=False), [])

    def test_rss_path_date_fallback_rejects_missing_invalid_and_outdated_items(self) -> None:
        target = date(2026, 12, 11)
        body = """<rss><channel>
        <item><title>正文</title><link>https://example.org/body</link><description>
        <![CDATA[<img src="https://img.example.org/101/original/20261211/example.jpg">正文]]>
        </description></item>
        <item><title>原文</title><link>https://example.org/2026-12-10/link</link></item>
        <item><title>标识</title><link>https://example.org/id</link>
        <guid>https://example.org/2026/12/09/guid</guid></item>
        <item><title>过期</title><link>https://example.org/20261201/old</link></item>
        <item><title>未来</title><link>https://example.org/20261212/future</link></item>
        <item><title>非法</title><link>https://example.org/20261232/invalid</link></item>
        <item><title>无日期</title><link>https://example.org/undated</link></item>
        <item><title>发布日期优先</title><link>https://example.org/20261211/reused</link>
        <pubDate>Tue, 01 Dec 2026 01:00:00 GMT</pubDate></item>
        </channel></rss>""".encode()
        result = sources.parse_feed(body, "界面新闻 · 财经", target, 3, ntn=False)
        self.assertEqual([(row.title, row.day) for row in result],
                         [("正文", target), ("原文", target - timedelta(days=1)),
                          ("标识", target - timedelta(days=2))])

    def test_ai_candidates_are_interleaved_and_capped_by_source(self) -> None:
        labels = ("Hugging Face Blog", "Hacker News", "GitHub AI & ML")
        rows = [sources.Entry(f"{label} {n}", f"https://example.org/{index}/{n}", label, MONDAY, "")
                for index, (label, size) in enumerate(zip(labels, (11, 12, 6))) for n in range(size)]
        with patch("brief.sources.fetch_feeds", side_effect=[[], rows, []]), \
             patch("brief.sources.hn_hot", return_value=[]), \
             patch("brief.sources.hf_releases", return_value=[]):
            result = sources.collect_news(MONDAY, False)["ai"]
        self.assertEqual([row.source for row in result[:6]], list(labels) * 2)
        self.assertEqual([sum(row.source == label for row in result) for label in labels], [5, 5, 5])

    def test_satellite_filter_rejects_wifi_navigation_and_accepts_communication(self) -> None:
        body = b"""<rss><channel>
        <item><title>LTE-Conditioned Gating for Wi-Fi Fingerprint Localization Under Temporal Drift</title>
        <link>https://example.org/wifi</link><description>when satellite navigation is unavailable (GNSS)</description>
        <pubDate>Mon, 07 Dec 2026 01:00:00 GMT</pubDate></item>
        <item><title>Beamforming in LEO Satellite Communications</title><link>https://example.org/leo</link>
        <pubDate>Mon, 07 Dec 2026 01:00:00 GMT</pubDate></item></channel></rss>"""
        self.assertEqual([row.url for row in sources.parse_feed(body, "IEEE", MONDAY, 7, ntn=True)],
                         ["https://example.org/leo"])
        self.assertTrue(sources.relevant("Release 19 NTN for non‑terrestrial networks"))
        self.assertTrue(sources.relevant("Inter-satellite routing for LEO constellations"))
        self.assertFalse(sources.relevant("A new antenna, tested with GPS/GNSS in satellite navigation"))

    def test_openalex_published_venue_and_abstract(self) -> None:
        row = {"display_name": "Satellite NTN", "publication_date": str(MONDAY),
               "doi": "https://doi.org/10.1000/example",
               "primary_location": {"source": {"type": "journal", "display_name": "IEEE TVT"}},
               "abstract_inverted_index": {"links": [1], "Satellite": [0]}}
        preprint = dict(row, primary_location={"source": {"type": "repository", "display_name": "arXiv"}})
        with patch("brief.sources.get_json", return_value={"results": [row, preprint]}) as fetch:
            entries = sources.openalex("satellite communication", MONDAY)
        self.assertEqual(entries, [sources.Entry("Satellite NTN", row["doi"], "IEEE TVT",
                                                 MONDAY, "Satellite links")])
        filters = parse_qs(urlsplit(fetch.call_args.args[0]).query)["filter"][0].split(",")
        self.assertIn("type:article|conference-paper", filters)
        self.assertNotIn("proceedings-article", ",".join(filters))

    def test_openalex_cooldown_is_between_topic_requests(self) -> None:
        with patch("brief.sources.fetch_feeds", return_value=[]), \
             patch("brief.sources.hn_hot", return_value=[]), \
             patch("brief.sources.hf_releases", return_value=[]), \
             patch("brief.sources.openalex", return_value=[]) as fetch, \
             patch("brief.sources.arxiv", return_value=[]), patch("brief.sources.sleep") as delay:
            sources.collect_news(MONDAY, True)
        self.assertEqual(fetch.call_args_list, [call(term, MONDAY) for term in
                         ("satellite communication", "non-terrestrial network", "LEO satellite")])
        self.assertEqual(delay.call_args_list, [call(0.35), call(0.35)])

    def test_fabricated_or_mismatched_urls_are_rejected(self) -> None:
        rows = [{"source_id": "1", "url": "https://fake.example", "summary": "伪造"},
                {"source_id": "99", "url": ENTRY.url, "summary": "伪造"},
                {"source_id": "1", "url": ENTRY.url + "/", "summary": "改写地址"},
                {"source_id": "1", "url": ENTRY.url, "summary": "包含 https://fake.example"},
                {"source_id": "1", "url": ENTRY.url, "summary": "有据可查"},
                {"source_id": "1", "url": ENTRY.url, "summary": "重复"}]
        self.assertEqual(model.validated({"items": rows}, {"1": ENTRY}, "ai"),
                         [model.Digest(ENTRY, ("有据可查",))])

    def test_timeout_retries_once_then_uses_backup_without_search(self) -> None:
        answer = {"items": [{"source_id": "1", "url": ENTRY.url, "summary": "中文摘要"}]}
        response = {"choices": [{"message": {"content": json.dumps(answer)}}]}
        with patch("brief.model.get_json", side_effect=[http.FetchError("超时"), http.FetchError("超时"),
                                                       response]) as call:
            rows, edited = model.summarize("finance", [ENTRY], "fixture")
        self.assertTrue(edited)
        self.assertEqual(rows[0].notes, ("中文摘要",))
        payloads = [c.kwargs["payload"] for c in call.call_args_list]
        self.assertEqual([p["model"] for p in payloads],
                         ["glm-4-flash-250414", "glm-4-flash-250414", "glm-4.7-flash"])
        self.assertEqual(payloads[-1]["thinking"], {"type": "disabled"})
        for item in call.call_args_list:
            self.assertEqual(item.args[0], model.ENDPOINT)
            self.assertEqual(item.kwargs["timeout"], 60)
            self.assertNotIn("tools", item.kwargs["payload"])

    def test_weekly_date_and_forced_mode(self) -> None:
        utc = datetime(2026, 12, 6, 16, tzinfo=timezone.utc)
        self.assertEqual(report_date(utc), MONDAY)
        self.assertTrue(include_weekly(MONDAY))
        for offset in range(1, 7):
            self.assertFalse(include_weekly(MONDAY + timedelta(days=offset)))
        self.assertTrue(include_weekly(TUESDAY, force=True))
        with patch("brief.__main__.collect_market", return_value=[]), \
             patch("brief.__main__.collect_hardware_quotes", return_value=[]), \
             patch("brief.__main__.collect_news", wraps=sources.collect_news), \
             patch("brief.sources.fetch_feeds", return_value=[]), \
             patch("brief.sources.hn_hot", return_value=[]), \
             patch("brief.sources.hf_releases", return_value=[]), \
             patch("brief.sources.openalex", return_value=[]), patch("brief.sources.arxiv", return_value=[]):
            monday = generate(MONDAY, "")
            tuesday = generate(TUESDAY, "")
            forced = generate(TUESDAY, "", force=True)
        for report in (monday, forced):
            self.assertIn("卫星通信科研周报", render(report, [report["date"]]))
            self.assertIn("papers", report["sections"])
        self.assertNotIn("卫星通信科研周报", render(tuesday, [str(TUESDAY)]))
        self.assertNotIn("papers", tuesday["sections"])

    def test_html_escaping_link_integrity_and_read_only_controls(self) -> None:
        entry = {"title": '<img src=x onerror="alert(1)">', "url": "https://example.org/?x=1&y=2",
                 "source": "<iframe>", "day": str(MONDAY)}
        report = {"date": str(MONDAY), "weekly": False, "market": [],
                  "sections": {"finance": {"edited": True, "items": [
                      {"entry": entry, "notes": ["<script>alert(1)</script>"], "category": "<i>"},
                      {"entry": dict(entry, url="javascript:alert(1)"), "notes": [], "category": ""}]},
                               "ai": {"edited": False, "items": []}}}
        page = render(report, [str(MONDAY)])
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertIn("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;", page)
        self.assertNotIn("javascript:", page)
        self.assertNotIn("待办", page)
        self.assertNotIn("转为任务", page)
        parsed = PageParser()
        parsed.feed(page)
        self.assertFalse(any(tag in {"input", "form", "img", "iframe"} for tag, _ in parsed.tags))
        self.assertTrue(all("data-filter" in attrs for tag, attrs in parsed.tags if tag == "button"))
        self.assertIn(("a", {"href": entry["url"], "target": "_blank", "rel": "noopener noreferrer"}),
                      parsed.tags)

    def test_archive_keeps_30_calendar_days_and_latest_home(self) -> None:
        def fixture(day: date) -> dict:
            return {"date": str(day), "weekly": False, "market": [],
                    "sections": {kind: {"items": [], "edited": False} for kind in ("finance", "ai")}}

        with tempfile.TemporaryDirectory() as folder:
            output, cache = Path(folder) / "dist", Path(folder) / "cache"
            expired, boundary = TUESDAY - timedelta(days=30), TUESDAY - timedelta(days=29)
            for day in (expired, TUESDAY, boundary):
                names = build(fixture(day), output, cache)
            self.assertEqual(names, [str(TUESDAY), str(boundary)])
            self.assertFalse((output / f"{expired}.html").exists())
            self.assertFalse((cache / f"{expired}.json").exists())
            self.assertIn(f'<time datetime="{TUESDAY}">', (output / "index.html").read_text(encoding="utf-8"))
            self.assertIn(f'href="{TUESDAY}.html"', (output / f"{boundary}.html").read_text(encoding="utf-8"))
            self.assertEqual(json.loads((output / "_routes.json").read_text())["include"], ["/*"])

    def test_market_trend_classes_gold_formatting_and_dark_theme_support(self) -> None:
        report = {
            "date": str(MONDAY),
            "weekly": True,
            "market": [
                {"name": "上证指数", "day": "2026-12-04", "value": "3652.71 点", "detail": "0.49%", "source": "东方财富"},
                {"name": "深证成指", "day": "2026-12-04", "value": "10795.10 点", "detail": "-0.31%", "source": "腾讯日线"},
                {"name": "国际现货黄金", "day": str(MONDAY), "value": "3724.810059 美元/金衡盎司", "source": "Gold API"},
                {"name": "人民币金价参考", "day": str(MONDAY), "value": "799.57 元/克",
                 "detail": "同日汇率换算 · 1 美元 = 6.6767001 人民币", "source": "Gold API / Yahoo Finance"},
            ],
            "sections": {
                "finance": {"edited": True, "items": []},
                "ai": {"edited": True, "items": []},
                "papers": {"edited": True, "items": [{
                    "entry": {"title": "NTN Paper", "url": "https://example.org/p", "source": "IEEE", "day": str(MONDAY)},
                    "notes": ["干扰大", "联合波束赋形", "容量提升 20%"], "category": "卫星网络",
                }]},
                "satellite": {"edited": True, "items": []},
            },
        }
        page = render(report, [str(MONDAY)])
        self.assertIn('content="light dark"', page)
        self.assertIn('<span class="trend up">+0.49%</span>', page)
        self.assertIn('<span class="trend down">-0.31%</span>', page)
        self.assertIn("3,652.71", page)
        self.assertIn("3,724.81", page)
        self.assertIn("1 美元 ≈ 6.6767 元", page)
        self.assertIn('<div class="paper-row"><dt>问题</dt><dd>干扰大</dd></div>', page)
        css = (Path(__file__).resolve().parent.parent / "site" / "style.css").read_text(encoding="utf-8")
        self.assertIn("@media (prefers-color-scheme: dark)", css)

    def test_http_decompresses_gzip_payload(self) -> None:
        raw_xml = b"<rss><channel><item><title>DeepMind</title></item></channel></rss>"
        compressed = gzip.compress(raw_xml)
        mock_resp = BytesIO(compressed)
        mock_resp.headers = {"Content-Encoding": "gzip"}
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = lambda s, *args: None
        with patch("brief.http.urlopen", return_value=mock_resp):
            self.assertEqual(http.request("https://example.org/rss.xml"), raw_xml)

    def test_ai_and_hardware_keyword_filters(self) -> None:
        rss_mixed = """<rss version="2.0"><channel>
        <item><title>F1赛历变更</title><link>https://example.org/f1</link>
        <pubDate>Mon, 07 Dec 2026 01:00:00 GMT</pubDate></item>
        <item><title>GPT-6.3 Astra发布与DeepSeek推理升级</title><link>https://example.org/gpt</link>
        <pubDate>Mon, 07 Dec 2026 01:00:00 GMT</pubDate></item>
        <item><title>NAND现货价暴跌与RTX 5070行情</title><link>https://example.org/gpu</link>
        <pubDate>Mon, 07 Dec 2026 01:00:00 GMT</pubDate></item>
        </channel></rss>""".encode("utf-8")
        ai_rows = sources.parse_feed(rss_mixed, "极客公园", MONDAY, 5,
                                     matcher=sources._ai_matcher("极客公园"))
        self.assertEqual([r.url for r in ai_rows], ["https://example.org/gpt"])
        hw_rows = sources.parse_feed(rss_mixed, "超能网", MONDAY, 4,
                                     matcher=sources._hardware_matcher("超能网"))
        self.assertEqual([r.url for r in hw_rows], ["https://example.org/gpu"])
        self.assertIsNone(sources._ai_matcher("OpenAI News"))

    def test_hardware_quotes_parse_cfm_memoryindex_and_partial_failure(self) -> None:
        cfm_html = """
        <a href="/price/ddrchannel">内存条(渠道市场)</a><span>2026-12-07 11:00</span>
        <table><tr><th>DDR5 UDIMM 16GB 5600</th><td>$ 190.00</td><td>-5.00</td><td>-2.56%</td></tr></table>
        <a href="/price/ssdchannel">SSD(渠道市场)</a><span>2026-12-07 11:00</span>
        <table><tr><th>SSD(PCIe 4.0) 1TB</th><td>$ 110.00</td><td>-4.00</td><td>-3.51%</td></tr></table>
        """.encode("utf-8")
        mi_html = """
        Last updated <time dateTime="2026-12-08T01:00:00.000Z">2026-12-08</time>
        <span>RTL-32G</span><span>$1,099.00</span><span>+1.71%</span>
        <span>NAND-TLC-512G</span><span>$12.78</span><span>-8.01%</span>
        """.encode("utf-8")
        with patch("brief.market.request", side_effect=[cfm_html, mi_html]):
            cards = market.collect_hardware_quotes(TUESDAY)
        self.assertEqual([(c["name"], c["value"], c["change"]) for c in cards], [
            ("渠道 DDR5 16GB", "$190.00", "-2.56%"),
            ("渠道 1TB SSD", "$110.00", "-3.51%"),
            ("海外零售 DDR5 32G", "$1,099.00", "+1.71%"),
            ("512Gb TLC 闪存颗粒", "$12.78", "-8.01%"),
        ])
        with patch("brief.market.request", side_effect=[http.FetchError("超时"), mi_html]), \
             self.assertLogs("industry-brief", "WARNING"):
            partial = market.collect_hardware_quotes(TUESDAY)
        self.assertEqual(partial[0], {"name": "渠道 DDR5 16GB", "reason": "超时"})
        self.assertEqual(partial[2]["value"], "$1,099.00")

    def test_hardware_section_renders_pinned_board_and_filters(self) -> None:
        hw_entry = {"title": "NAND现货下跌", "url": "https://example.org/nand", "source": "超能网", "day": str(MONDAY)}
        report = {
            "date": str(MONDAY),
            "weekly": False,
            "market": [],
            "hardware_quotes": [
                {"name": "渠道 DDR5 16GB", "day": str(MONDAY), "value": "$190.00",
                 "detail": "5600 渠道本周价 · 美元", "change": "-2.56%", "source": "CFM闪存市场"},
                {"name": "渠道 1TB SSD", "reason": "网络错误"},
            ],
            "sections": {
                "finance": {"edited": True, "items": []},
                "ai": {"edited": True, "items": []},
                "hardware": {"edited": True, "items": [
                    {"entry": hw_entry, "notes": ["闪存现货本周回调。"], "category": "存储报价"},
                ]},
            },
        }
        page = render(report, [str(MONDAY)])
        self.assertIn("硬件与存储行情", page)
        self.assertIn("硬件行情 · 1", page)
        self.assertIn("$190.00", page)
        self.assertIn('<span class="trend down">-2.56%</span>', page)
        self.assertIn("今日参考价暂未取到", page)
        self.assertIn("芝士华莱士", page)
        self.assertIn("黑鸦Heya", page)

    def test_hn_hot_filters_ai_and_handles_missing_url(self) -> None:
        payload = {"hits": [
            {"objectID": "10", "title": "Arm licensing update", "url": "https://example.org/arm",
             "points": 900, "created_at": "2026-12-07T12:00:00Z"},
            {"objectID": "11", "title": "Ask HN: DeepSeek coding tips", "url": None,
             "points": 120, "created_at": "2026-12-07T12:00:00Z"},
            {"objectID": "12", "title": "DeepSeek-v4.1-Flash-1214", "url": "https://api-docs.deepseek.com/zh-cn/updates/",
             "points": 1858, "created_at": "2026-12-07T12:40:17Z"},
        ]}
        with patch("brief.sources.get_json", return_value=payload):
            rows = sources.hn_hot(TUESDAY)
        self.assertEqual([(row.title, row.url) for row in rows], [
            ("DeepSeek-v4.1-Flash-1214", "https://api-docs.deepseek.com/zh-cn/updates/"),
            ("Ask HN: DeepSeek coding tips", "https://news.ycombinator.com/item?id=11"),
        ])
        self.assertIn("1858 赞", rows[0].excerpt)

    def test_hf_releases_picks_top_model_per_org_day_and_handles_failures(self) -> None:
        ds_models = [
            {"id": "deepseek-ai/DeepSeek-V4.1-Flash-1214", "lastModified": "2026-12-07T15:00:11.000Z",
             "likes": 1999, "downloads": 0, "pipeline_tag": "text-generation"},
            {"id": "deepseek-ai/DeepSeek-V4.1-Flash-1214-FP8", "lastModified": "2026-12-07T16:00:00.000Z",
             "likes": 50, "downloads": 0, "pipeline_tag": "text-generation"},
            {"id": "deepseek-ai/Old-Model", "lastModified": "2026-11-01T00:00:00.000Z",
             "likes": 9999, "downloads": 9999},
        ]
        with patch("brief.sources.HF_ORGS", ("deepseek-ai", "Qwen")), \
             patch("brief.sources.get_json", side_effect=[ds_models, http.FetchError("超时")]), \
             self.assertLogs("industry-brief"):
            rows = sources.hf_releases(TUESDAY)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].url, "https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214")
        self.assertIn("1999 likes", rows[0].excerpt)

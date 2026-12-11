# tests/test_social.py
# 社群聲量量測班（階段一）守門：免 token／免網路，ptt.cc 走 fixture 目錄。
# 涵蓋 docs/social-phase1.md §4 A1 清單：板首頁解析／文章頁解析（含「爆」「X3」）／跨日歸屬／
# 代號與全名抽取（含負例）／聚合不變式／robots disallow／節流計數與上限／產物無 body 欄／金鑰遮罩。
# 情緒分類已於 2026-12-12 拿掉：另守「不呼叫任何 LLM、sent 全 null、llm.skipped=no-llm」。
from __future__ import annotations

import json
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import build_social as bs  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "social")
TARGET = date(2026, 9, 26)
FAKE_KEY = "sk-ant-api03-FAKEFAKEFAKEFAKEFAKEFAKE"


def _read(name: str) -> str:
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def _info() -> dict:
    with open(os.path.join(FIX, "stock_info.json"), encoding="utf-8") as f:
        return bs._info_from_rows(json.load(f))


def _fetcher(**kw) -> bs.PttFetcher:
    return bs.PttFetcher(session=None, fixture_dir=FIX, min_interval=0, sleep=lambda s: None, **kw)


class FakeResp:
    def __init__(self, status=200, payload=None, text=None):
        self.status_code = status
        self.ok = 200 <= status < 300
        self._payload = payload
        self.text = text if text is not None else json.dumps(payload or {})

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


# ── 解析 ────────────────────────────────────────────────────────────────
def test_parse_board_entries_prev_link_pinned_and_deleted():
    entries, prev = bs.parse_board(_read("index.html"))
    assert prev == "/bbs/Stock/index9999.html"
    by_href = {e["href"]: e for e in entries if e["href"]}
    assert by_href["/bbs/Stock/M.1758900001.A.001.html"]["nrec"] == "爆"
    assert by_href["/bbs/Stock/M.1758900002.A.002.html"]["nrec"] == "X3"
    assert by_href["/bbs/Stock/M.1758900001.A.001.html"]["author"] == "user_a"
    assert by_href["/bbs/Stock/M.1758900001.A.001.html"]["md"] == "9/26"
    assert by_href["/bbs/Stock/M.1758900001.A.001.html"]["title"] == "[標的] 台積電 2330 多"
    deleted = [e for e in entries if "本文已被刪除" in e["title"]]
    assert len(deleted) == 1 and deleted[0]["href"] is None and bs.is_skippable(deleted[0])
    pinned = [e for e in entries if e["pinned"]]
    assert len(pinned) == 1 and pinned[0]["title"].startswith("[公告]")


def test_nrec_to_int():
    assert bs.nrec_to_int("爆") == 100
    assert bs.nrec_to_int("X3") == -30
    assert bs.nrec_to_int("XX") == -100
    assert bs.nrec_to_int("12") == 12
    assert bs.nrec_to_int("") == 0 and bs.nrec_to_int(None) == 0


def test_parse_article_meta_time_push_boo_and_body():
    a = bs.parse_article(_read("M.1758900001.A.001.html"))
    assert a["author"].startswith("user_a")
    assert a["title"] == "[標的] 台積電 2330 多"
    assert a["ts"].strftime("%Y-%m-%d %H:%M:%S") == "2026-09-26 21:03:15"
    assert (a["push"], a["boo"]) == (3, 1)          # 推 3、噓 1、→ 1 不算
    assert "先進製程滿載" in a["body"]
    assert "發信站" not in a["body"] and "push-content" not in a["body"] and ": 推" not in a["body"]
    assert bs.parse_article("<html><body>nothing</body></html>") is None
    assert bs.parse_article_ts("garbage") is None


def test_board_md_to_date_and_year_rollover():
    assert bs.md_to_date(" 9/26", TARGET) == TARGET
    assert bs.md_to_date("12/31", date(2027, 1, 2)) == date(2026, 12, 31)
    assert bs.md_to_date("2/30", TARGET) is None
    assert bs.md_to_date("", TARGET) is None


def test_collect_day_cross_day_attribution_and_failed_count():
    f = _fetcher()
    col = bs.collect_day(f, TARGET, _info())
    aids = [a["aid"] for a in col["articles"]]
    assert "M.1758900003.A.003" not in aids          # 板首頁 9/26、文章頁 9/27 00:05 → 不屬 9/26
    assert "M.1758990000.A.010" not in aids          # 9/27 列不抓
    assert "M.1700000000.A.AAA" not in aids          # 置底公告不抓
    assert set(aids) == {"M.1758900001.A.001", "M.1758900002.A.002", "M.1758900004.A.004"}
    assert col["pages_fetched"] == 3 and col["articles_n"] == 5
    assert col["articles_fetched_n"] == 4 and col["failed_n"] == 1   # 005 沒有 fixture
    assert f.requests_n == 3 + 5 + 1                  # 3 頁 + 5 篇 + 缺檔那篇的重試 1 次
    assert "bodies" not in col                       # 正文不保留（H3）


# ── 標的抽取 ────────────────────────────────────────────────────────────
def test_extract_codes_positive_and_negative():
    info = _info()
    assert "9999" not in info                        # type 非 twse/tpex 不進清單
    t = "2026 年看 00631L 與 2330A，台積電 2330 與鴻海；穩懋 3105 也提一下"
    assert bs.extract_codes(t, info) == ["2330", "2317", "3105"]
    assert bs.extract_codes("2026 年 2330A 00631L 1234", info) == []       # 年份／假代號／不在清單
    assert bs.extract_codes("中華電 5G", {"2412": "中華電", "0000": "中華"}) == ["2412"]  # 長名優先
    assert bs.extract_codes("", info) == []
    many = {str(1000 + i): None for i in range(20)}
    assert len(bs.extract_codes(" ".join(many), many)) == bs.SOCIAL_MAX_CODES_PER_ARTICLE


def test_extract_codes_yearlike_needs_name_evidence():
    """2026-09-28 首班：2023 燁輝／2024 志聯／2025 千興 被年份灌成排行前幾名。"""
    info = {"2023": "燁輝", "2024": "志聯", "2025": "千興", "2330": "台積電", "1990": "某股"}
    assert bs.extract_codes("2025 年營收可望成長，2024 表現平平", info) == []   # 無股名佐證
    assert bs.extract_codes("2025年目標", info) == []
    assert bs.extract_codes("2025/09/28 盤後 2025-09 月報 2025.9 公布", info) == []
    assert bs.extract_codes("2023 2024 2025 三年都在漲", info) == []
    assert bs.extract_codes("1990 年代", info) == []                            # 區間下界
    assert bs.extract_codes("2025千興 今天漲停", info) == ["2025"]               # 代號後緊鄰股名
    assert bs.extract_codes("看好 2025 千興", info) == ["2025"]
    assert bs.extract_codes("千興(2025) 與 燁輝（2023）", info) == ["2025", "2023"]
    assert bs.extract_codes("千興 2025", info) == ["2025"]
    assert bs.extract_codes("代號 2025 那檔，就是千興", info) == ["2025"]        # 同篇有股名
    assert bs.extract_codes("2330 台積電 2330", info) == ["2330"]                 # 非年份區間不受影響
    # 後接日期的那次出現不算：位置改以股名為準（影響排序與截斷）
    assert bs.extract_codes("2025年 台積電 與 千興", info) == ["2330", "2025"]
    assert bs.extract_codes("2025 台積電 與 千興", info) == ["2025", "2330"]
    # 日期格式（/ - . ．）那次出現同樣不算、位置改以股名為準（驗收建議：原本只有「年」被守住）
    assert bs.extract_codes("2025/09/28 台積電 千興", info) == ["2330", "2025"]
    assert bs.extract_codes("2025-09 台積電 千興", info) == ["2330", "2025"]
    assert bs.extract_codes("2025.9 台積電 千興", info) == ["2330", "2025"]
    assert bs.extract_codes("2025．9 台積電 千興", info) == ["2330", "2025"]


def test_extract_codes_alias_world_vanguard():
    """2026-09-29 使用者裁決：「世界」在停用清單，但全名「世界先進」要算 5347。"""
    info = {"5347": "世界", "2330": "台積電"}
    assert bs.extract_codes("世界先進 今天漲停", info) == ["5347"]
    assert bs.extract_codes("全世界都在買台積電", info) == ["2330"]          # 單寫「世界」仍不算
    assert bs.extract_codes("台積電 與 世界先進", info) == ["2330", "5347"]   # 依位置排序
    # 代號對應變了（5347 不再叫「世界」）→ 別名自動失效
    assert bs.extract_codes("世界先進 今天漲停", {"5347": "某某", "2330": "台積電"}) == []
    assert bs.extract_codes("世界先進 今天漲停", {"2330": "台積電"}) == []


def test_extract_codes_name_stopwords_only_with_adjacent_code():
    info = {"3167": "大量", "5287": "數字", "9921": "巨大", "2412": "中華電", "2204": "中華",
            "2317": "鴻海"}
    assert "大量" in bs.NAME_STOPWORDS and "中華" in bs.NAME_STOPWORDS
    assert bs.extract_codes("外資大量買進，數字很巨大", info) == []
    assert bs.extract_codes("3167大量 今天爆量", info) == ["3167"]
    assert bs.extract_codes("大量(3167) 與 鴻海", info) == ["3167", "2317"]
    assert bs.extract_codes("中華電 配息穩定", info) == ["2412"]                  # 長名不受停用詞影響
    assert bs.extract_codes("中華民國", info) == []
    assert bs.extract_codes("鴻海大量出貨", info) == ["2317"]


# ── 聚合 ────────────────────────────────────────────────────────────────
def test_aggregate_invariant_pos_neg_neu_unk_equals_n():
    arts = [
        {"codes": ["2330", "2317"], "push": 5, "boo": 1, "sent": {"2330": "pos", "2317": "weird"}},
        {"codes": ["2330"], "push": 2, "boo": 0, "sent": None},
        {"codes": ["2330"], "push": 1, "boo": 1, "sent": {"2330": "neg"}},
    ]
    s = bs.aggregate(arts, {"2330": "台積電"})
    assert s["2330"] == {"name": "台積電", "n": 3, "push": 8, "boo": 2, "pos": 1, "neg": 1, "neu": 0, "unk": 1}
    assert s["2317"]["unk"] == 1 and s["2317"]["name"] is None
    for v in s.values():
        assert v["pos"] + v["neg"] + v["neu"] + v["unk"] == v["n"]


# ── 不再呼叫 LLM ───────────────────────────────────────────────────────
def test_no_llm_volume_data_kept_and_sent_null(capsys):
    out = bs.build(TARGET, _fetcher(), _info())
    llm = out["llm"]
    assert llm["skipped"] == "no-llm" and llm["via"] is None and llm["model"] is None
    assert llm["prompt_ver"] is None and llm["classified_n"] == 0 and llm["failed_n"] == 0
    assert out["articles_n"] == 5 and len(out["articles"]) == 3
    assert all(a["sent"] is None for a in out["articles"])
    assert all(v["unk"] == v["n"] for v in out["stocks"].values())
    assert not hasattr(bs, "classify") and not hasattr(bs, "URL_MESSAGES")


def test_build_without_out_dir_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bs.build(TARGET, _fetcher(), _info())
    assert not os.path.exists("data")


def test_collect_day_keeps_no_bodies():
    col = bs.collect_day(_fetcher(), TARGET, _info())
    assert "bodies" not in col


# ── robots ─────────────────────────────────────────────────────────────
def test_robots_verdict_parsing():
    assert bs.robots_verdict(_read("robots_allow.txt")) == "allow"
    assert bs.robots_verdict(_read("robots_disallow.txt")) == "disallow"
    assert bs.robots_verdict("User-agent: *\nDisallow: /\n") == "disallow"
    assert bs.robots_verdict("User-agent: Googlebot\nDisallow: /\n") == "allow"
    assert bs.robots_verdict("User-agent: foo\nUser-agent: *\nDisallow: /bbs\n") == "disallow"
    assert bs.robots_verdict("") == "allow"
    assert bs.robots_verdict(None) == "unreachable"


def test_robots_wildcard_and_dollar_rules():
    assert bs.robots_verdict("User-agent: *\nDisallow: /bbs/*/\n") == "disallow"       # 萬用字元
    assert bs.robots_verdict("User-agent: *\nDisallow: /*/Stock/\n") == "disallow"
    assert bs.robots_verdict("User-agent: *\nDisallow: /bbs/Stock/index*\n") == "disallow"
    assert bs.robots_verdict("User-agent: *\nDisallow: /bbs/$\n") == "disallow"        # 精確結尾命中 /bbs/
    assert bs.robots_verdict("User-agent: *\nDisallow: /bbs/Other/*\n") == "allow"
    assert bs.robots_verdict("User-agent: *\nDisallow: /*.png$\n") == "allow"
    assert bs.robots_verdict("User-agent: Bad\nDisallow: /bbs/*/\nUser-agent: *\nDisallow: /ask/\n") == "allow"


def test_robots_crawl_delay_parsed_and_applied_to_fetcher(tmp_path):
    rb = bs.parse_robots("User-agent: *\nCrawl-delay: 3\nDisallow: /ask/\nUser-agent: X\nCrawl-delay: 99\n")
    assert rb == {"verdict": "allow", "crawl_delay": 3.0}
    assert bs.parse_robots("User-agent: *\nCrawl-delay: abc\n")["crawl_delay"] is None
    assert bs.parse_robots("User-agent: *\nDisallow: /ask/\n")["crawl_delay"] is None
    d = tmp_path / "fix"
    d.mkdir()
    for n in os.listdir(FIX):
        (d / n).write_bytes(open(os.path.join(FIX, n), "rb").read())
    (d / "robots.txt").write_text("User-agent: *\nCrawl-delay: 3\n", encoding="utf-8")
    f = bs.PttFetcher(session=None, fixture_dir=str(d), min_interval=1.0, sleep=lambda s: None)
    out = bs.build(TARGET, f, _info())
    assert f.min_interval == 3.0 and out["robots_crawl_delay"] == 3.0 and out["robots"] == "allow"
    f2 = bs.PttFetcher(session=None, fixture_dir=str(d), min_interval=5.0, sleep=lambda s: None)
    bs.build(TARGET, f2, _info())
    assert f2.min_interval == 5.0                    # 取 max(Crawl-delay, 既有間隔)
    out0 = bs.build(TARGET, _fetcher(), _info())
    assert out0["robots_crawl_delay"] == 1.0         # robots_allow.txt


def test_robots_disallow_fetches_nothing(tmp_path, capsys):
    d = tmp_path / "fix"
    d.mkdir()
    for n in os.listdir(FIX):
        (d / n).write_bytes(open(os.path.join(FIX, n), "rb").read())
    (d / "robots.txt").write_text(_read("robots_disallow.txt"), encoding="utf-8")
    f = bs.PttFetcher(session=None, fixture_dir=str(d), min_interval=0, sleep=lambda s: None)
    out = bs.build(TARGET, f, _info())
    assert out["robots"] == "disallow" and out["articles_n"] == 0 and out["articles"] == []
    assert f.requests_n == 1                          # 只打了 robots
    assert out["llm"]["skipped"] == "robots" and out["stocks"] == {}
    assert "::warning::" in capsys.readouterr().out


# ── 節流（H4）────────────────────────────────────────────────────────────
def test_throttle_interval_ua_cookie_and_request_cap():
    class Sess:
        def __init__(self):
            self.n = 0
            self.headers = []

        def get(self, url, headers=None, cookies=None, timeout=None):
            self.n += 1
            self.headers.append((headers, cookies))
            assert url.startswith(bs.PTT_BASE)
            return FakeResp(200, None, text="<html></html>")

    t = {"now": 0.0}
    sleeps: list[float] = []

    def sleep(s):
        sleeps.append(s)
        t["now"] += s

    def clock():
        t["now"] += 0.1        # 每次看鐘過 0.1 秒（模擬處理時間）
        return t["now"]

    sess = Sess()
    f = bs.PttFetcher(session=sess, min_interval=1.0, max_requests=5, sleep=sleep, clock=clock)
    for i in range(7):
        f.get(f"/bbs/Stock/index{i}.html")
    assert sess.n == 5 and f.requests_n == 5 and f.exhausted
    assert len(sleeps) == 4 and all(s > 0 for s in sleeps)   # 前 5 次之間 4 個間隔都補睡到 ≥1 秒
    assert all(h["User-Agent"] == bs.SOCIAL_UA and "taiwan-stock-news" in h["User-Agent"]
               and c == {"over18": "1"} for h, c in sess.headers)
    assert bs.SOCIAL_MIN_INTERVAL >= 1.0 and bs.SOCIAL_MAX_REQUESTS <= 400


def _status_session(code: int, url: str = "https://www.ptt.cc/robots.txt"):
    """robots.txt 回指定 status；其餘路徑讀 fixture 檔（模擬 ptt.cc 沒有 robots.txt 但站台正常）。"""
    class Sess:
        def get(self, u, **kw):
            if u.endswith("/robots.txt"):
                r = FakeResp(code, None, text="nope")
                r.url = url
                return r
            p = os.path.join(FIX, os.path.basename(u))
            if not os.path.exists(p):
                return FakeResp(404, None, text="")
            return FakeResp(200, None, text=open(p, encoding="utf-8").read())
    return Sess()


@pytest.mark.parametrize("code", [404, 403])
def test_robots_4xx_is_absent_and_fetch_proceeds(code, capsys):
    """RFC 9309 §2.3.1.3：4xx＝unavailable＝crawler 可存取任何資源。第二班實測 ptt.cc robots.txt 回 404。"""
    f = bs.PttFetcher(session=_status_session(code), min_interval=1.0, sleep=lambda s: None)
    out = bs.build(TARGET, f, _info())
    assert out["robots"] == "absent" and out["robots_crawl_delay"] is None
    assert out["robots_detail"]["status"] == code and out["robots_detail"]["attempts"] == 2
    assert out["articles_n"] == 5 and len(out["articles"]) == 3 and out["pages_fetched"] == 3
    assert out["llm"]["skipped"] == "no-llm"                  # 不是 "robots"
    assert f.min_interval == bs.SOCIAL_MIN_INTERVAL == 1.0
    assert "RFC 9309" in capsys.readouterr().out


@pytest.mark.parametrize("code", [500, 503])
def test_robots_5xx_is_unreachable_and_fetch_skipped(code):
    """RFC 9309 §2.3.1.4：5xx＝unreachable＝視為全站 disallow。"""
    f = bs.PttFetcher(session=_status_session(code), min_interval=0, sleep=lambda s: None)
    out = bs.build(TARGET, f, _info())
    assert out["robots"] == "unreachable" and out["articles_n"] == 0 and f.requests_n == 2
    assert out["llm"]["skipped"] == "robots"


def test_robots_connection_error_is_unreachable():
    class Down:
        def get(self, url, **kw):
            raise TimeoutError("connect timeout")

    f = bs.PttFetcher(session=Down(), min_interval=0, sleep=lambda s: None)
    out = bs.build(TARGET, f, _info())
    assert out["robots"] == "unreachable" and out["articles_n"] == 0 and out["llm"]["skipped"] == "robots"
    assert out["robots_detail"]["err"].startswith("TimeoutError")
    assert bs.robots_verdict(None, 404) == "absent" and bs.robots_verdict(None, 500) == "unreachable"
    assert bs.robots_verdict(None, None) == "unreachable" and bs.robots_verdict("", 200) == "allow"


def test_robots_detail_distinguishes_blocked_from_unreachable(capsys):
    """線上首跑 robots=unreachable 只知道抓不到；補 robots_detail／fetch_errors 分辨「被擋」與「連不到」。"""
    class Blocked:
        def get(self, url, **kw):
            r = FakeResp(403, None, text="forbidden")
            r.url = "https://www.ptt.cc/ask/over18?from=%2Frobots.txt"
            return r

    f = bs.PttFetcher(session=Blocked(), min_interval=0, sleep=lambda s: None)
    out = bs.build(TARGET, f, _info())
    assert out["robots"] == "absent"                          # 4xx → absent（照抓；本假站台其餘頁也 403 → 板首頁抓不到）
    assert out["robots_detail"] == {"status": 403, "err": None, "attempts": 2,
                                    "final_url": "https://www.ptt.cc/ask/over18?from=%2Frobots.txt"}
    assert out["fetch_errors"][:2] == [{"path": "/robots.txt", "status": 403, "err": None}] * 2
    assert out["fetch_errors"][2]["path"] == bs.PTT_INDEX_PATH and out["pages_fetched"] == 0
    log = capsys.readouterr().out
    assert "robots fetch: verdict=absent status=403" in log and "final_url=https://www.ptt.cc/ask/over18" in log

    class Down:
        def get(self, url, **kw):
            raise ConnectionError("proxy refused token=" + FAKE_KEY + " " + "x" * 300)

    f = bs.PttFetcher(session=Down(), min_interval=0, sleep=lambda s: None)
    out = bs.build(TARGET, f, _info())
    d = out["robots_detail"]
    assert d["status"] is None and d["final_url"] is None and d["attempts"] == 2
    assert d["err"].startswith("ConnectionError: proxy refused") and len(d["err"]) <= 200
    assert FAKE_KEY not in d["err"] and FAKE_KEY not in json.dumps(out["fetch_errors"])
    assert "sk-ant-***" in d["err"] or "token=***" in d["err"]
    assert "robots fetch: verdict=unreachable status=None err=ConnectionError" in capsys.readouterr().out


def test_fetch_errors_capped_and_path_without_query():
    class Flaky:
        def get(self, url, **kw):
            return FakeResp(500, None, text="")

    f = bs.PttFetcher(session=Flaky(), min_interval=0, sleep=lambda s: None, max_requests=1000)
    for i in range(12):
        f.get(f"/bbs/Stock/index{i}.html?x=1")
    assert f.errors_total == 24 and len(f.errors) == bs.FETCH_ERRORS_MAX == 10
    assert f.errors[0] == {"path": "/bbs/Stock/index0.html", "status": 500, "err": None}
    assert all("?" not in e["path"] for e in f.errors)
    ok = bs.PttFetcher(session=None, fixture_dir=FIX, min_interval=0, sleep=lambda s: None)
    ok.get(bs.PTT_ROBOTS_PATH)
    assert ok.last_detail == {"status": 200, "err": None, "final_url": None, "attempts": 1} and ok.errors == []


def test_fetch_retries_once_on_non_200():
    class Sess:
        def __init__(self):
            self.codes = iter([503, 200])

        def get(self, url, **kw):
            return FakeResp(next(self.codes), None, text="<html>ok</html>")

    slept = []
    f = bs.PttFetcher(session=Sess(), min_interval=0, sleep=slept.append, retry_sleep=7)
    assert f.get("/bbs/Stock/index.html") == "<html>ok</html>"
    assert f.requests_n == 2 and slept == [7]


# ── 產物（H3／H9）與金鑰（H6）────────────────────────────────────────────
def test_output_schema_no_body_no_judgement_and_index(tmp_path):
    out = bs.build(TARGET, _fetcher(), _info(), fixture=True)
    path = bs.write_outputs(out, str(tmp_path))
    raw = open(path, encoding="utf-8").read()
    j = json.loads(raw)
    assert "body" not in raw and "先進製程滿載" not in raw
    for a in j["articles"]:
        assert set(a) == {"aid", "title", "author", "ts", "push", "boo", "cat", "url", "codes", "sent"}
    for k in ("偏多", "偏空", "建議", "signal", "score", "bias"):
        assert k not in raw
    assert set(j) == {"schema", "date", "generated_at", "source", "robots", "pages_fetched", "articles_n",
                      "articles_fetched_n", "failed_n", "requests_n", "elapsed_s", "llm", "stocks",
                      "articles", "teardown", "fixture", "robots_crawl_delay", "robots_detail", "fetch_errors"}
    assert j["robots_detail"] == {"status": 200, "err": None, "final_url": None, "attempts": 1}
    assert j["fetch_errors"] == [{"path": "/bbs/Stock/M.1758900005.A.005.html", "status": None,
                                  "err": "FixtureMissing: no such file"}] * 2   # 缺檔那篇兩次嘗試各一筆
    assert j["robots_crawl_delay"] == 1.0            # robots_allow.txt 宣告 Crawl-delay: 1
    assert set(j["llm"]) == {"model", "prompt_ver", "via", "skipped", "classified_n", "failed_n", "usage"}
    assert j["fixture"] is True and j["teardown"]["since"] == bs.SOCIAL_SAMPLE_SINCE
    idx = json.load(open(tmp_path / "index.json", encoding="utf-8"))
    assert [d["date"] for d in idx["days"]] == ["2026-09-26"] and idx["days"][0]["fixture"] is True
    # 同日重寫不重複、跨日排序
    out2 = dict(out, date="2026-09-25")
    bs.write_outputs(out2, str(tmp_path))
    bs.write_outputs(out, str(tmp_path))
    idx = json.load(open(tmp_path / "index.json", encoding="utf-8"))
    assert [d["date"] for d in idx["days"]] == ["2026-09-25", "2026-09-26"]


def test_mask_secret_and_no_key_in_logs(capsys, tmp_path, monkeypatch):
    assert "FAKE" not in bs.mask_secret(f"401 unauthorized key={FAKE_KEY}", FAKE_KEY)
    assert bs.mask_secret("x sk-ant-abc_123 y") == "x sk-ant-*** y"
    assert bs.mask_secret("token=abcdef&x=1", "") == "token=***&x=1"
    assert bs.mask_secret("short", "ab") == "short"
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    bs.main(["--from-fixture", FIX, "--stock-info", os.path.join(FIX, "stock_info.json"),
             "--date", "2026-09-26", "--out-dir", str(tmp_path)])
    assert FAKE_KEY not in capsys.readouterr().out


def test_teardown_due_warning(capsys):
    since = date.fromisoformat(bs.SOCIAL_SAMPLE_SINCE)
    assert bs.teardown_info(since)["due"] is False
    t = bs.teardown_info(date.fromordinal(since.toordinal() + bs.SOCIAL_TEARDOWN_DUE_DAYS))
    assert t["due"] is True and t["age_days"] == bs.SOCIAL_TEARDOWN_DUE_DAYS
    due_day = date.fromordinal(since.toordinal() + bs.SOCIAL_TEARDOWN_DUE_DAYS)
    out = bs.build(due_day, _fetcher(), _info(), fixture=True)   # fixture 無該日文章也照提醒
    assert out["teardown"]["due"] is True
    assert "社群量測班已滿" in capsys.readouterr().out


def test_load_stock_info_from_path_and_missing_token(tmp_path, capsys, monkeypatch):
    info = bs.load_stock_info(os.path.join(FIX, "stock_info.json"), "20260926", None, "")
    assert info["2330"] == "台積電" and "9999" not in info
    monkeypatch.setattr(bs, "CACHE_DIR", str(tmp_path))
    assert bs.load_stock_info(None, "20260926", None, "") is None
    assert "::warning::" in capsys.readouterr().out


def test_main_from_fixture_writes_files(tmp_path):
    rc = bs.main(["--from-fixture", FIX, "--stock-info", os.path.join(FIX, "stock_info.json"),
                  "--no-llm", "--date", "2026-09-26", "--out-dir", str(tmp_path)])
    assert rc == 0
    j = json.load(open(tmp_path / "2026-09-26.json", encoding="utf-8"))
    assert j["llm"]["skipped"] == "no-llm" and j["fixture"] is True and j["stocks"]["2330"]["n"] == 2


def test_main_ignores_api_key_and_exits_0(tmp_path, monkeypatch):
    """環境裡就算還留著 ANTHROPIC_API_KEY，也不呼叫任何外部 API（網路一律擋），exit 0。"""
    def no_network(*a, **k):
        raise AssertionError("不應有對外連線")

    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setattr(bs.requests.Session, "post", no_network)
    monkeypatch.setattr(bs.requests.Session, "get", no_network)
    rc = bs.main(["--from-fixture", FIX, "--stock-info", os.path.join(FIX, "stock_info.json"),
                  "--date", "2026-09-26", "--out-dir", str(tmp_path)])
    assert rc == 0
    j = json.load(open(tmp_path / "2026-09-26.json", encoding="utf-8"))
    assert j["llm"]["skipped"] == "no-llm" and all(a["sent"] is None for a in j["articles"])


def test_main_exit_0_on_robots_disallow(tmp_path):
    d = tmp_path / "fix"
    d.mkdir()
    for n in os.listdir(FIX):
        (d / n).write_bytes(open(os.path.join(FIX, n), "rb").read())
    (d / "robots.txt").write_text(_read("robots_disallow.txt"), encoding="utf-8")
    assert bs.main(["--from-fixture", str(d), "--stock-info", os.path.join(FIX, "stock_info.json"),
                    "--date", "2026-09-26", "--out-dir", str(tmp_path / "c")]) == 0


@pytest.mark.parametrize("title,cat", [("[標的] 台積電 多", "標的"), ("Re: [新聞] x", "新聞"), ("無分類", None)])
def test_title_cat(title, cat):
    assert bs.title_cat(title) == cat

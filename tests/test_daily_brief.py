#!/usr/bin/env python3
# tests/test_daily_brief.py
# 每日晨報產製物守門：對 repo 內現行 daily-brief.html 與 daily-brief-card.json
# 驗 CLAUDE.md「每日晨報產製規範」的四條硬規範（純 Python、免網路、免 token）。
#   a. card.json 的 quote：≤120 字、≤3 句（全形句讀 。；！？）、單行純文字、必要欄位齊全
#   b. daily-brief.html 當期正文（<section class="archive"> 之前）漢字 ≤5,000
#   c. 歷史存檔恰 7 期（archive 區內的 <details> 數）
#   d. </body> 前的 postMessage 自動高度 script 存在，且訊息契約與 index.html 接收端一致
#      （接收端只認 {t:"brief-h", h:<數字>}；見 index.html 的 "brief-h" 監聽器）
#   e. 晚報起點 #sec-eve（2026-12-14 起每期必備，CLAUDE.md 第 5 條）：在今日三件事之前、目錄第一個錨點、
#      p.evebase 內唯一 .tg（五擇一）＋「晚報 M/D」「第 N 期」、p.why 以【相對晚報：維持／上修／下修】開頭；
#      或整節寫「晚報未取得」。刊頭日期早於 2026-12-14 的期別不檢查（改版前的舊期）。
# 另以字串 fixture（不落檔）驗證各條規範在超標時確實會紅。
#
# 用法：python -m pytest tests/ -q

from __future__ import annotations

import json
import os
import re

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
BRIEF_HTML = os.path.join(ROOT, "daily-brief.html")
CARD_JSON = os.path.join(ROOT, "daily-brief-card.json")

QUOTE_MAX_CHARS = 120
QUOTE_MAX_SENTENCES = 3
BODY_MAX_CJK = 5000
ARCHIVE_EDITIONS = 7
CARD_REQUIRED_KEYS = ("schema", "date", "edition", "generated_at", "quote")

ARCHIVE_MARK = '<section class="archive">'
# CJK 統一表意文字（基本區＋擴充 A＋相容區）；不計標點、數字、英文
CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
SENTENCE_SPLIT_RE = re.compile(r"[。；！？]")
HTML_TAG_RE = re.compile(r"<[^>]+>")

EVE_FROM = "2026-12-14"   # 晚報起點從這一期起必備
EVE_TAGS = ("偏多", "觀望偏多", "觀望", "觀望偏空", "偏空")
EVE_MAX_CJK = 300
DATELINE_RE = re.compile(r'<p class="dateline">(?:(?!</p>).)*?(\d{4}) 年 (\d{1,2}) 月 (\d{1,2}) 日', re.S)


# ---------- 檢查函式（回傳問題清單；空＝通過） ----------

def check_quote(card: dict) -> list[str]:
    problems = []
    for k in CARD_REQUIRED_KEYS:
        if k not in card:
            problems.append(f"card.json 缺必要欄位 {k!r}")
    q = card.get("quote")
    if not isinstance(q, str) or not q.strip():
        problems.append("quote 必須是非空字串")
        return problems
    q = q.strip()
    if "\n" in q or "\r" in q:
        problems.append("quote 必須單行（含換行）")
    if HTML_TAG_RE.search(q):
        problems.append("quote 必須是純文字（含 HTML 標籤）")
    if len(q) > QUOTE_MAX_CHARS:
        problems.append(f"quote {len(q)} 字 > {QUOTE_MAX_CHARS}")
    sentences = [s for s in SENTENCE_SPLIT_RE.split(q) if s.strip()]
    if len(sentences) > QUOTE_MAX_SENTENCES:
        problems.append(f"quote {len(sentences)} 句 > {QUOTE_MAX_SENTENCES}")
    return problems


def split_brief(html: str) -> tuple[str, str]:
    """回 (當期正文, 歷史存檔區)。當期正文＝<body 起到 archive 標記前。"""
    i = html.find(ARCHIVE_MARK)
    assert i >= 0, f"daily-brief.html 找不到歷史存檔分界標記 {ARCHIVE_MARK}"
    b = html.find("<body")
    assert b >= 0 and b < i, "daily-brief.html 找不到 <body> 或它位於存檔區之後"
    tail = html[i:]
    end = tail.find("</section>")
    assert end >= 0, "歷史存檔 <section> 沒有閉合"
    return html[b:i], tail[: end + len("</section>")]


def count_cjk(text: str) -> int:
    return len(CJK_RE.findall(text))


def check_body_budget(html: str) -> list[str]:
    body, _ = split_brief(html)
    n = count_cjk(body)
    return [f"當期正文 {n} 漢字 > {BODY_MAX_CJK}"] if n > BODY_MAX_CJK else []


def count_archive_editions(html: str) -> int:
    _, archive = split_brief(html)
    return len(re.findall(r"<details(?=[\s>])", archive))


def check_archive(html: str) -> list[str]:
    n = count_archive_editions(html)
    return [] if n == ARCHIVE_EDITIONS else [f"歷史存檔 {n} 期 ≠ {ARCHIVE_EDITIONS}"]


# 契約（與 index.html 接收端一致）：postMessage 第一參數為物件字面量，含 t:"brief-h"
# 與 h:<數值>（數字或 *Height 屬性）；第二參數 targetOrigin 為同 origin 值或 "*"。
# 現行產製物用 "*"——接收端以 e.origin 守門、訊息只帶高度數字，"*" 不放寬安全邊界；
# 規範要求該 script「原樣保留」，故 "*" 與 location.origin 兩者皆接受。
POST_RE = re.compile(
    r"postMessage\(\s*\{(?P<obj>[^{}]*)\}\s*,\s*"
    r"(?P<origin>\"\*\"|'\*'|(?:window\.)?location\.origin)\s*\)"
)
T_RE = re.compile(r"""(?:^|[,{\s])(?:t|"t"|'t')\s*:\s*(?:"brief-h"|'brief-h')""")
H_RE = re.compile(r"""(?:^|[,{\s])(?:h|"h"|'h')\s*:\s*(?:\d+(?:\.\d+)?|[\w.]*(?:scrollHeight|offsetHeight))""")


def check_post_message(html: str) -> list[str]:
    body_end = html.rfind("</body>")
    if body_end < 0:
        return ["找不到 </body>"]
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", html[:body_end], flags=re.S)
    if not scripts:
        return ["</body> 前沒有任何 <script>"]
    last = scripts[-1]
    m = POST_RE.search(last)
    if not m:
        return ["</body> 前最後一個 <script> 沒有 postMessage({...}, location.origin|\"*\")"]
    obj = m.group("obj")
    problems = []
    if not T_RE.search(obj):
        problems.append('postMessage 物件缺 t:"brief-h"')
    if not H_RE.search(obj):
        problems.append("postMessage 物件缺 h:<數字>")
    return problems


# ---------- 現行產製物 ----------

@pytest.fixture(scope="module")
def brief_html() -> str:
    with open(BRIEF_HTML, encoding="utf-8") as f:
        return f.read()


@pytest.fixture(scope="module")
def card() -> dict:
    with open(CARD_JSON, encoding="utf-8") as f:
        return json.load(f)


def test_card_quote(card):
    assert check_quote(card) == []


def test_body_cjk_budget(brief_html):
    assert check_body_budget(brief_html) == []


def test_archive_seven_editions(brief_html):
    assert check_archive(brief_html) == []


def test_mobile_table_css_kept(brief_html):
    # 2026-12-09：手機寬度下 table.pos 第 4 欄（備註）排到該列下方；產製 session 沿用 CSS 時不得弄丟，
    # 表格也必須維持四欄（否則 grid 排版會錯位）。
    style = re.search(r"<style>(.*?)</style>", brief_html, re.S).group(1)
    assert "@media (max-width: 560px)" in style
    assert re.search(r"table\.pos td:nth-child\(4\)\s*\{[^}]*grid-column:\s*1\s*/\s*-1", style)
    cur = brief_html.split(ARCHIVE_MARK, 1)[0]
    for tbl in re.findall(r'<table class="pos">(.*?)</table>', cur, re.S):
        for row in re.findall(r"<tr>(.*?)</tr>", tbl, re.S):
            assert len(re.findall(r"<t[hd][ >]", row)) == 4, row[:60]


def test_post_message_contract(brief_html):
    assert check_post_message(brief_html) == []


def brief_date(html: str) -> str:
    """刊頭日期 YYYY-MM-DD（只看 <body> 之後的 p.dateline）；認不出回空字串。"""
    b = html.find("<body")
    m = DATELINE_RE.search(html, b if b >= 0 else 0)
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""


def check_eve(html: str) -> list[str]:
    d = brief_date(html)
    if not d:
        return ["刊頭 p.dateline 認不出日期"]
    if d < EVE_FROM:
        return []
    body, _ = split_brief(html)
    m = re.search(r'<section class="block" id="sec-eve">(.*?)</section>', body, re.S)
    if not m:
        return ["缺晚報起點 <section class=\"block\" id=\"sec-eve\">"]
    problems = []
    three = body.find('id="sec-three"')
    if three >= 0 and m.start() > three:
        problems.append("#sec-eve 必須在今日三件事之前")
    toc = re.search(r'<nav class="toc">(.*?)</nav>', body, re.S)
    if not toc or not re.match(r'\s*<a href="#sec-eve">', toc.group(1)):
        problems.append("目錄第一個錨點必須是 #sec-eve")
    sec = m.group(1)
    if count_cjk(HTML_TAG_RE.sub("", sec)) > EVE_MAX_CJK:
        problems.append(f"#sec-eve 漢字 > {EVE_MAX_CJK}")
    if re.search(r'<p class="why">\s*晚報未取得', sec):
        if '<span class="tg' in sec:
            problems.append("晚報未取得時不得寫傾向 .tg")
        return problems
    base = re.search(r'<p class="evebase">(.*?)</p>', sec, re.S)
    if not base:
        return problems + ["缺 p.evebase（晚報日期、期數與傾向）"]
    tags = re.findall(r'<span class="tg[^"]*">(.*?)</span>', base.group(1), re.S)
    if len(tags) != 1 or tags[0].strip() not in EVE_TAGS:
        problems.append(f"p.evebase 必須恰有一個 .tg 且為五擇一，實得 {tags!r}")
    text = HTML_TAG_RE.sub("", base.group(1))
    if not re.search(r"晚報 \d{1,2}/\d{1,2}", text) or not re.search(r"第 \d+ 期", text):
        problems.append("p.evebase 要寫「晚報 M/D」與「第 N 期」")
    why = re.search(r'<p class="why">(.*?)</p>', sec, re.S)
    if not why or not re.match(r"\s*【相對晚報：(維持|上修|下修)】", HTML_TAG_RE.sub("", why.group(1))):
        problems.append("p.why 要以【相對晚報：維持／上修／下修】開頭")
    return problems


def test_evening_start(brief_html):
    assert check_eve(brief_html) == []


# ---------- fixture：超標必須紅 ----------

def _brief(body_cjk: int, editions: int, script: str) -> str:
    body = "<p>" + ("漢" * body_cjk) + "</p>"
    archive = "".join(
        f"<details><summary>2026-09-0{i} · 第 {i} 期</summary><ul><li>x</li></ul></details>"
        for i in range(editions)
    )
    return (
        "<!doctype html><html><head><meta charset=utf-8></head><body><div>"
        + body
        + f'{ARCHIVE_MARK}<h2>歷史存檔</h2>{archive}</section></div>'
        + script
        + "</body></html>"
    )


GOOD_SCRIPT = (
    "<script>(function(){var post=function(){"
    'parent.postMessage({t:"brief-h",h:document.documentElement.scrollHeight},"*");};'
    'addEventListener("load",post);})();</script>'
)


def test_fixture_quote_130_chars_fails():
    bad = {k: "x" for k in CARD_REQUIRED_KEYS}
    bad["quote"] = "字" * 130
    assert any("字 >" in p for p in check_quote(bad))


def test_fixture_quote_ok_passes():
    ok = {k: "x" for k in CARD_REQUIRED_KEYS}
    ok["quote"] = "第一句。第二句；第三句！"
    assert check_quote(ok) == []


def test_fixture_quote_four_sentences_fails():
    bad = {k: "x" for k in CARD_REQUIRED_KEYS}
    bad["quote"] = "一。二。三。四。"
    assert any("句 >" in p for p in check_quote(bad))


def test_fixture_quote_multiline_or_html_fails():
    bad = {k: "x" for k in CARD_REQUIRED_KEYS}
    bad["quote"] = "第一行\n第二行"
    assert any("單行" in p for p in check_quote(bad))
    bad["quote"] = "含 <b>標籤</b>"
    assert any("純文字" in p for p in check_quote(bad))


def test_fixture_quote_missing_key_fails():
    bad = {"quote": "好。"}
    assert any("缺必要欄位 'date'" in p for p in check_quote(bad))


def test_fixture_body_5100_cjk_fails():
    html = _brief(5100, ARCHIVE_EDITIONS, GOOD_SCRIPT)
    assert check_body_budget(html) != []
    assert check_body_budget(_brief(5000, ARCHIVE_EDITIONS, GOOD_SCRIPT)) == []


def test_fixture_archive_8_editions_fails():
    assert check_archive(_brief(10, 8, GOOD_SCRIPT)) != []
    assert check_archive(_brief(10, 6, GOOD_SCRIPT)) != []
    assert check_archive(_brief(10, 7, GOOD_SCRIPT)) == []


def test_fixture_missing_post_message_fails():
    assert check_post_message(_brief(10, 7, "")) != []
    # 有 script 但訊息型別錯／欄位錯／targetOrigin 不合契約，也要紅
    wrong_t = GOOD_SCRIPT.replace('t:"brief-h"', 't:"height"')
    assert check_post_message(_brief(10, 7, wrong_t)) != []
    wrong_h = GOOD_SCRIPT.replace("h:document.documentElement.scrollHeight", 'h:"tall"')
    assert check_post_message(_brief(10, 7, wrong_h)) != []
    wrong_origin = GOOD_SCRIPT.replace('},"*")', '},"https://evil.example")')
    assert check_post_message(_brief(10, 7, wrong_origin)) != []
    same_origin = GOOD_SCRIPT.replace('},"*")', "},location.origin)")
    assert check_post_message(_brief(10, 7, same_origin)) == []
    assert check_post_message(_brief(10, 7, GOOD_SCRIPT)) == []


# ---------- 晚報起點 fixture ----------

def _eve_brief(date: str, eve: str, toc_first: str = "#sec-eve", eve_first: bool = True) -> str:
    y, m, d = date.split("-")
    three = '<section class="block" id="sec-three"><h2>今日三件事</h2></section>'
    sec = f'<section class="block" id="sec-eve"><h2>從昨晚晚報出發</h2>{eve}</section>'
    parts = (sec + three) if eve_first else (three + sec)
    return (
        "<!doctype html><html><head><meta charset=utf-8></head><body><div>"
        f'<header class="masthead"><p class="dateline"><strong>{y} 年 {int(m)} 月 {int(d)} 日（週一）</strong> · 第 129 期</p></header>'
        f'<nav class="toc"><a href="{toc_first}">晚報起點</a>｜<a href="#sec-three">三件事</a></nav>'
        + parts
        + f"{ARCHIVE_MARK}<h2>歷史存檔</h2></section></div>{GOOD_SCRIPT}</body></html>"
    )


EVE_OK = ('<article class="item"><p class="evebase">晚報 12/11（週五）第 2 期：<span class="tg short">觀望偏空</span>'
          '｜多單：夜盤不做｜空單：反彈遇壓才布</p><p class="why">【相對晚報：維持】週末無交易。</p></article>')


def test_fixture_eve_ok_passes():
    assert check_eve(_eve_brief("2026-12-14", EVE_OK)) == []
    assert check_eve(_eve_brief("2026-12-14", EVE_OK.replace("【相對晚報：維持】", "【相對晚報：上修】"))) == []
    assert check_eve(_eve_brief("2026-12-14", '<p class="why">晚報未取得（daily-evening.html 讀不到）</p>')) == []


def test_fixture_eve_old_edition_not_checked():
    html = _eve_brief("2026-12-13", EVE_OK).replace('id="sec-eve"', 'id="sec-x"')
    assert check_eve(html) == []


def test_fixture_eve_missing_or_misplaced_fails():
    assert check_eve(_eve_brief("2026-12-14", EVE_OK).replace('id="sec-eve"', 'id="sec-x"')) != []
    assert check_eve(_eve_brief("2026-12-14", EVE_OK, eve_first=False)) != []
    assert check_eve(_eve_brief("2026-12-14", EVE_OK, toc_first="#sec-three")) != []


def test_fixture_eve_bad_content_fails():
    assert check_eve(_eve_brief("2026-12-14", EVE_OK.replace("觀望偏空", "強力買進"))) != []
    assert check_eve(_eve_brief("2026-12-14", EVE_OK.replace("</span>", '</span><span class="tg long">偏多</span>', 1))) != []
    assert check_eve(_eve_brief("2026-12-14", EVE_OK.replace("【相對晚報：維持】", ""))) != []
    assert check_eve(_eve_brief("2026-12-14", EVE_OK.replace("第 2 期", ""))) != []
    assert check_eve(_eve_brief("2026-12-14", EVE_OK.replace('<p class="evebase">', '<p>'))) != []
    assert check_eve(_eve_brief("2026-12-14", '<p class="why">晚報未取得 <span class="tg short">偏空</span></p>')) != []
    assert check_eve(_eve_brief("2026-12-14", EVE_OK.replace("週末無交易。", "漢" * 300))) != []
    assert check_eve("<html><body><p>沒有刊頭</p></body></html>") != []


def test_fixture_eve_copied_h3_span_fails():
    # 照抄晚報 h3 連「多單／空單」的 .tg 一起抄進來，evebase 會有三個 .tg，規範要求只抄文字
    bad = EVE_OK.replace("｜多單：夜盤不做", '｜<span class="tg long">多單</span> 夜盤不做')
    assert check_eve(_eve_brief("2026-12-14", bad)) != []


def test_fixture_dateline_without_date_does_not_borrow_body_date():
    html = _eve_brief("2026-12-14", EVE_OK).replace("2026 年 12 月 14 日", "（日期缺）")
    html = html.replace("</nav>", "</nav><p>2026 年 12 月 1 日的舊聞</p>")
    assert brief_date(html) == ""

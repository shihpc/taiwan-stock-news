#!/usr/bin/env python3
# tests/test_daily_evening.py
# 每日晚報產製物守門：對 repo 內現行 daily-evening.html 驗 docs/evening-report.md 第 3 節硬規範
# （純 Python、免網路、免 token）。產製 session push 後 CI 會跑；紅了要回頭改產製物。
#   a. 固定標示「AI 研判，未經回測，非保證」出現在當期正文（鐵律 8）
#   b. 必要 section id 齊全，且 sec-plan 同時含「多單」與「空單」
#   c. 刊頭含日期與期數
#   d. 當期正文漢字 ≤3,500；歷史存檔 ≤7 期
#   e. postMessage 自動高度 script 存在且契約為 t:"evening-h"，index.html 接收端認得
# 用法：python -m pytest tests/ -q

from __future__ import annotations

import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
EVENING_HTML = os.path.join(ROOT, "daily-evening.html")
INDEX_HTML = os.path.join(ROOT, "index.html")

LABEL = "AI 研判，未經回測，非保證"
SECTION_IDS = ("sec-today", "sec-inst", "sec-bias", "sec-plan", "sec-cal", "sec-play", "sec-risk")
BODY_MAX_CJK = 3500
ARCHIVE_MAX = 7
ARCHIVE_MARK = '<section class="archive">'
CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
STYLE_RE = re.compile(r"<style>.*?</style>", re.S)
TAG_RE = re.compile(r"<[^>]+>")
DATE_RE = re.compile(r"\d{4} 年 \d{1,2} 月 \d{1,2} 日（週[一二三四五]）")
EDITION_RE = re.compile(r"第 \d+ 期")
MSG_RE = re.compile(r"""parent\.postMessage\(\s*\{[^}]*\bt\s*:\s*["']evening-h["'][^}]*\bh\s*:""")


def split_body(html: str) -> tuple[str, str]:
    """回傳（當期正文, 歷史存檔區）；不含 HTML 註解與 <style>。"""
    html = STYLE_RE.sub("", COMMENT_RE.sub("", html))
    if ARCHIVE_MARK not in html:
        return html, ""
    cur, arch = html.split(ARCHIVE_MARK, 1)
    return cur, arch


def section(html: str, sid: str) -> str:
    m = re.search(r'<section[^>]*\bid="%s"[^>]*>(.*?)</section>' % re.escape(sid), html, re.S)
    return m.group(1) if m else ""


def check_evening(html: str) -> list[str]:
    problems = []
    cur, arch = split_body(html)
    if LABEL not in TAG_RE.sub("", cur):
        problems.append(f"當期正文缺固定標示「{LABEL}」")
    for sid in SECTION_IDS:
        if not section(cur, sid):
            problems.append(f"缺 section #{sid}")
    plan = TAG_RE.sub("", section(cur, "sec-plan"))
    for side in ("多單", "空單"):
        if side not in plan:
            problems.append(f"sec-plan 缺「{side}」欄")
    head = TAG_RE.sub("", cur.split("</header>", 1)[0])
    if not DATE_RE.search(head):
        problems.append("刊頭缺日期（YYYY 年 M 月 D 日（週X））")
    if not EDITION_RE.search(head):
        problems.append("刊頭缺期數（第 N 期）")
    n = len(CJK_RE.findall(TAG_RE.sub("", cur)))
    if n > BODY_MAX_CJK:
        problems.append(f"當期正文 {n} 漢字 > {BODY_MAX_CJK}")
    if not arch:
        problems.append("缺歷史存檔區")
    k = len(re.findall(r"<details\b", arch))
    if k > ARCHIVE_MAX:
        problems.append(f"歷史存檔 {k} 期 > {ARCHIVE_MAX}")
    if not MSG_RE.search(html):
        problems.append('缺 postMessage 自動高度 script（t:"evening-h"）')
    return problems


def read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def test_current_evening_ok():
    assert check_evening(read(EVENING_HTML)) == []


def test_index_wires_evening_tab():
    idx = read(INDEX_HTML)
    assert 'data-tab="evening"' in idx
    assert 'id="eveningFrame"' in idx
    assert '"evening-h": "eveningFrame"' in idx
    assert '"brief-h": "dailyFrame"' in idx  # 晨報契約不得被拿掉
    m = re.search(r"const HASH_TABS = \[([^\]]*)\]", idx)
    assert m and '"evening"' in m.group(1) and '"daily"' in m.group(1)
    assert 'bust("daily-evening.html")' in idx


# ---------- 超標時確實會紅（字串 fixture，不落檔） ----------

def _good() -> str:
    return read(EVENING_HTML)


def test_missing_label_is_red():
    assert any("固定標示" in p for p in check_evening(_good().replace(LABEL, "")))


def test_one_sided_plan_is_red():
    html = _good()
    cur, _ = split_body(html)
    plan = section(cur, "sec-plan")
    bad = html.replace(plan, plan.replace("多單", "部位"))
    assert any("多單" in p for p in check_evening(bad))


def test_missing_section_is_red():
    assert any("sec-inst" in p for p in check_evening(_good().replace('id="sec-inst"', 'id="sec-x"')))


def test_wrong_message_type_is_red():
    assert any("postMessage" in p for p in check_evening(_good().replace('t:"evening-h"', 't:"brief-h"')))


def test_too_long_is_red():
    bad = _good().replace('<section class="block" id="sec-risk">', '<p>' + "長" * 4000 + '</p><section class="block" id="sec-risk">')
    assert any("漢字" in p for p in check_evening(bad))


def test_archive_overflow_is_red():
    bad = _good().replace(ARCHIVE_MARK, ARCHIVE_MARK + "<details><summary>x</summary></details>" * 8)
    assert any("歷史存檔" in p for p in check_evening(bad))

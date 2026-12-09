#!/usr/bin/env python3
# tests/test_daily_evening.py
# 每日晚報產製物守門：對 repo 內現行 daily-evening.html 驗 docs/evening-report.md 第 3 節硬規範
# （純 Python、免網路、免 token）。產製 session push 後 CI 會跑；紅了要回頭改產製物。
#   a. 固定標示「AI 研判，未經回測，非保證」出現在刊頭（鐵律 8）
#   b. 必要 section id 齊全；sec-plan 恰兩個 .side（多單、空單）；sec-inst 有兩張表或明寫「未取得」
#   c. 刊頭含日期與期數，星期驗算；盤勢／法人節資料日等於刊頭日
#   c3. 台指期夜盤：sec-today 有夜盤列、sec-plan 每欄有「夜盤」「日盤」各一列、sec-cal 每列一個時段標籤
#   c2. sec-bias 與 sec-cal 的傾向用語限 docs/evening-report.md §2 清單；事件日期星期驗算、
#       不得早於刊頭日（當日晚間事件放行）
#   d. 當期正文漢字 ≤3,500；歷史存檔 ≤7 期
#   e. postMessage 自動高度 script 存在且契約為 t:"evening-h"，index.html 接收端認得
#   反向測試一律對 tests/fixtures/evening_sample.html（凍結樣本）做變異，不依賴現行頁面的日期與內容
# 用法：python -m pytest tests/ -q

from __future__ import annotations

import datetime
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
EVENING_HTML = os.path.join(ROOT, "daily-evening.html")
INDEX_HTML = os.path.join(ROOT, "index.html")
# 反向測試（「壞產出要紅」）用的固定樣本＝第 1 期（2026-12-07）的凍結副本。
# 不可拿現行 daily-evening.html 做變異：那些測試寫死了樣本裡的日期與用語，頁面一換期就會全紅
#（2026-12-08 首次排程實跑因此被擋下、沒有出刊）。現行頁只由 test_current_evening_ok 檢查。
SAMPLE_HTML = os.path.join(ROOT, "tests", "fixtures", "evening_sample.html")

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


BIAS_WORDS = ("偏多", "觀望偏多", "觀望", "觀望偏空", "偏空")
EVENT_WORDS = ("偏多", "小偏多", "中性", "中性偏空", "小偏空", "偏空", "波動大")
WEEKDAYS = "一二三四五六日"
HEAD_DATE_RE = re.compile(r"(\d{4}) 年 (\d{1,2}) 月 (\d{1,2}) 日（週([一二三四五六日])）")
H2_DAY_RE = re.compile(r"<h2[^>]*>[^<]*資料日 (\d{1,2})/(\d{1,2})")
ROW_RE = re.compile(r"<tr>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>", re.S)
ROW_DAY_RE = re.compile(r"(\d{1,2})/(\d{1,2})（([一二三四五六日])）")
SES_WORDS = ("日盤", "夜盤", "空窗")
SES_RE = re.compile(r'<span class="ses">([^<]*)</span>')
TG_RE = re.compile(r'<span class="tg[^"]*">([^<]*)</span>')


def check_evening(html: str) -> list[str]:
    problems = []
    cur, arch = split_body(html)
    head_html = cur.split("</header>", 1)[0]
    head = TAG_RE.sub("", head_html)
    if LABEL not in head:
        problems.append(f"刊頭缺固定標示「{LABEL}」")
    for sid in SECTION_IDS:
        if not section(cur, sid):
            problems.append(f"缺 section #{sid}")

    # 刊頭日期：格式、星期驗算、限交易日
    issue = None
    m = HEAD_DATE_RE.search(head)
    if not m:
        problems.append("刊頭缺日期（YYYY 年 M 月 D 日（週X））")
    else:
        try:
            issue = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            problems.append("刊頭日期不是合法日期")
        if issue and WEEKDAYS[issue.weekday()] != m.group(4):
            problems.append(f"刊頭星期不符：{issue} 應為週{WEEKDAYS[issue.weekday()]}")
        if issue and issue.weekday() > 4:
            problems.append("刊頭日期落在週末（休市日不產製）")
    if not EDITION_RE.search(head):
        problems.append("刊頭缺期數（第 N 期）")

    # 盤勢與法人節：標題資料日須等於刊頭日；法人節要有兩張表或明寫「未取得」
    for sid in ("sec-today", "sec-inst"):
        sec = section(cur, sid)
        d = H2_DAY_RE.search(sec)
        if sec and not d:
            problems.append(f"#{sid} 標題缺資料日")
        elif d and issue and (int(d.group(1)), int(d.group(2))) != (issue.month, issue.day):
            problems.append(f"#{sid} 資料日 {d.group(1)}/{d.group(2)} 與刊頭日期不符")
    inst = section(cur, "sec-inst")
    if inst:
        tables = re.findall(r'<table class="pos inst">(.*?)</table>', inst, re.S)
        rows = sum(len(re.findall(r"<tr><td>.*?\d", t, re.S)) for t in tables)
        if "未取得" not in TAG_RE.sub("", inst) and (len(tables) < 2 or rows < 6):
            problems.append("#sec-inst 需有現貨與期貨兩張 table.inst（含數字列），或明寫「未取得」")

    # 整體傾向：五擇一
    bias = re.search(r'<p class="bias">(.*?)</p>', section(cur, "sec-bias"), re.S)
    bias_tg = TG_RE.findall(bias.group(1)) if bias else []
    if len(bias_tg) != 1 or bias_tg[0].strip() not in BIAS_WORDS:
        problems.append("#sec-bias 的 p.bias 需恰有一個 .tg，且為 " + "／".join(BIAS_WORDS))

    # 明日策略：恰兩欄，h3 分別含多單、空單
    sides = re.findall(r'<div class="side">\s*<h3>(.*?)</h3>(.*?)</div>', section(cur, "sec-plan"), re.S)
    titles = [TAG_RE.sub("", h) for h, _ in sides]
    if len(sides) != 2:
        problems.append(f"sec-plan 需恰有兩個 .side（現有 {len(sides)}）")
    for side in ("多單", "空單"):
        if not any(side in t for t in titles):
            problems.append(f"sec-plan 缺「{side}」欄")
    for h, body in sides:
        name = TAG_RE.sub("", h).strip()
        if len(re.findall(r"<li>", body)) < 2:
            problems.append(f"sec-plan「{name}」欄內容不足")
        for ses in ("夜盤", "日盤"):
            if not re.search(r"<li>\s*<b>%s</b>" % ses, body):
                problems.append(f"sec-plan「{name}」欄缺「{ses}」一列")

    # 今日盤勢：要有台指期夜盤一列（報價或「未取得」）
    if section(cur, "sec-today") and not re.search(r"<tr>\s*<td>(?:(?!</tr>).)*夜盤", section(cur, "sec-today"), re.S):
        problems.append("#sec-today 缺「台指期夜盤」一列（取不到報價寫未取得）")

    # 事件表：至少一列；傾向用語受限；日期星期驗算；不得早於刊頭日
    cal_rows = ROW_RE.findall(section(cur, "sec-cal"))
    if not cal_rows:
        problems.append("#sec-cal 事件表沒有任何列")
    for when, _what, lean in cal_rows:
        tg = TG_RE.findall(lean)
        if len(tg) != 1 or tg[0].strip() not in EVENT_WORDS:
            problems.append(f"#sec-cal 傾向用語不在規定清單：{TAG_RE.sub('', lean).strip()[:12]}")
        ses = SES_RE.findall(when)
        if len(ses) != 1 or ses[0].strip() not in SES_WORDS:
            problems.append(f"#sec-cal 時間欄需恰有一個時段標籤（日盤／夜盤／空窗）：{TAG_RE.sub('', when).strip()[:16]}")
        d = ROW_DAY_RE.search(TAG_RE.sub("", when))
        if not d:
            problems.append(f"#sec-cal 時間欄缺「M/D（週）」：{TAG_RE.sub('', when).strip()[:16]}")
        elif issue:
            mo, day = int(d.group(1)), int(d.group(2))
            year = issue.year + (1 if mo < issue.month else 0)
            try:
                ev = datetime.date(year, mo, day)
            except ValueError:
                problems.append(f"#sec-cal 日期不合法：{mo}/{day}")
                continue
            if WEEKDAYS[ev.weekday()] != d.group(3):
                problems.append(f"#sec-cal 星期不符：{mo}/{day} 應為（{WEEKDAYS[ev.weekday()]}）")
            # 刊頭當日的事件放行：晚報 18:00 產製，當晚（如 21:30 美國數據）尚未發生
            if ev < issue:
                problems.append(f"#sec-cal 含過期事件：{mo}/{day}")
            if (ev - issue).days > 16:
                problems.append(f"#sec-cal 事件超出兩週範圍：{mo}/{day}")
    n = len(CJK_RE.findall(TAG_RE.sub("", cur)))
    if n > BODY_MAX_CJK:
        problems.append(f"當期正文 {n} 漢字 > {BODY_MAX_CJK}")
    if not arch:
        problems.append("缺歷史存檔區")
    k = len(re.findall(r"<details\b", arch))
    if k > ARCHIVE_MAX:
        problems.append(f"歷史存檔 {k} 期 > {ARCHIVE_MAX}")
    arch_body = arch.split("</section>", 1)[0]
    stray = re.sub(r"<details\b.*?</details>", "", arch_body, flags=re.S)
    if len(CJK_RE.findall(TAG_RE.sub("", stray))) > 40:
        problems.append("歷史存檔區有不在 <details> 內的大段內容")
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
    return read(SAMPLE_HTML)


def test_sample_fixture_ok():
    # 樣本本身必須合格，否則下面的反向測試沒有意義
    assert check_evening(_good()) == []


def test_missing_label_is_red():
    assert any("固定標示" in p for p in check_evening(_good().replace(LABEL, "")))


def test_one_sided_plan_is_red():
    html = _good()
    cur, _ = split_body(html)
    plan = section(cur, "sec-plan")
    bad = html.replace(plan, plan.replace("多單", "部位"))
    assert any("多單" in p for p in check_evening(bad))
    # 空單欄整欄刪除、只在說明文字提到「空單」也要紅
    second = re.findall(r'<div class="side">.*?</div>', plan, re.S)[1]
    bad2 = html.replace(second, "<p>空單今日略</p>")
    assert any(".side" in p for p in check_evening(bad2))


def test_label_must_be_in_masthead():
    html = _good()
    moved = html.replace('<p class="label8">' + LABEL + "</p>", "").replace(
        '<p class="note">', '<p class="note">' + LABEL + "。")
    assert any("刊頭缺固定標示" in p for p in check_evening(moved))


def test_empty_inst_tables_is_red():
    html = _good()
    cur, _ = split_body(html)
    inst = section(cur, "sec-inst")
    h2 = re.search(r"<h2.*?</h2>", inst, re.S).group(0)
    assert any("sec-inst" in p for p in check_evening(html.replace(inst, h2)))
    # 明寫未取得則放行
    assert check_evening(html.replace(inst, h2 + "<p>未取得（taiwan-flows 尚未更新）</p>")) == []


def test_stale_data_day_is_red():
    bad = _good().replace("2026 年 12 月 7 日（週一）", "2026 年 12 月 8 日（週二）")
    probs = check_evening(bad)
    assert any("資料日" in p for p in probs)


def test_wrong_weekday_is_red():
    bad = _good().replace("2026 年 12 月 7 日（週一）", "2026 年 12 月 7 日（週五）")
    assert any("星期不符" in p for p in check_evening(bad))
    bad2 = _good().replace("12/10（四）03:00", "12/10（三）03:00")
    assert any("星期不符" in p for p in check_evening(bad2))


def test_empty_or_stale_calendar_is_red():
    html = _good()
    cur, _ = split_body(html)
    cal = section(cur, "sec-cal")
    tbody = re.search(r"<tbody>.*?</tbody>", cal, re.S).group(0)
    assert any("沒有任何列" in p for p in check_evening(html.replace(tbody, "<tbody></tbody>")))
    assert any("過期事件" in p for p in check_evening(html.replace("12/9（三）16:00", "12/4（五）16:00")))


def test_same_day_evening_event_is_allowed():
    # 刊頭 12/7（一）當晚的事件不算過期
    ok = _good().replace("12/9（三）16:00", "12/7（一）21:30")
    assert check_evening(ok) == []


def test_unknown_lean_word_is_red():
    bad = _good().replace('<span class="tg long">小偏多</span>', '<span class="tg long">強烈看多</span>')
    assert any("傾向用語" in p for p in check_evening(bad))
    bad2 = _good().replace('<span class="tg short">觀望偏空</span>', '<span class="tg short">看壞</span>')
    assert any("sec-bias" in p for p in check_evening(bad2))


def test_night_session_requirements():
    html = _good()
    # 策略欄缺夜盤一列
    bad = re.sub(r"<li><b>夜盤</b>.*?</li>", "", html, count=1, flags=re.S)
    assert any("缺「夜盤」一列" in p for p in check_evening(bad))
    # 事件列沒有時段標籤
    bad2 = html.replace('12/10（四）21:30<span class="ses">夜盤</span>', "12/10（四）21:30")
    assert any("時段標籤" in p for p in check_evening(bad2))
    # 時段標籤用語不在清單
    bad3 = html.replace('12/10（四）21:30<span class="ses">夜盤</span>', '12/10（四）21:30<span class="ses">盤後</span>')
    assert any("時段標籤" in p for p in check_evening(bad3))
    # 今日盤勢沒有夜盤列
    bad4 = re.sub(r"<tr><td><b>台指期夜盤</b>.*?</tr>", "", html, count=1, flags=re.S)
    assert any("台指期夜盤" in p for p in check_evening(bad4))
    # 夜盤報價取不到、寫未取得則放行
    ok = re.sub(r"<tr><td><b>台指期夜盤</b>.*?</tr>", "<tr><td><b>台指期夜盤</b></td><td>未取得</td><td></td><td></td></tr>", html, count=1, flags=re.S)
    assert check_evening(ok) == []


def test_archive_without_details_is_red():
    bad = _good().replace(ARCHIVE_MARK, ARCHIVE_MARK + "<p>" + "舊期內容" * 30 + "</p>")
    assert any("不在 <details>" in p for p in check_evening(bad))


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

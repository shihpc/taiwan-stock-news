#!/usr/bin/env python3
# tests/test_daily_evening.py
# 每日晚報（籌碼版，2026-12-09 起）產製物守門：對 repo 內現行 daily-evening.html 驗 docs/evening-report.md §3 硬規範
# （純 Python、免網路、免 token）。產製 session push 後 CI 會跑；紅了要回頭改產製物。
#   a. 刊頭：固定標示「AI 研判，未經回測，非保證」、日期（星期驗算、限交易日）、期數
#   b. section id 齊全；相對午報與籌碼兩節的資料日等於刊頭日，各有數字表或明寫未取得／未出刊
#   c. 整體傾向五擇一且交代「相對午報」；期指策略兩欄各有相對午報、夜盤、日盤
#   d. 個股名單：兩張表固定四欄；流入側有進場與停損且 停損 < 進場下緣 ≤ 進場上緣；
#      流出側用語受限（不得寫放空／賣出／做空），壓力 < 移出觀察價
#   e. 當期正文漢字 ≤3,500；歷史存檔 ≤7 期；postMessage script 契約 t:"evening-h"
#   反向測試一律對 tests/fixtures/evening_sample.html（凍結樣本）做變異，不依賴現行頁面的日期與內容。
# 用法：python -m pytest tests/ -q

from __future__ import annotations

import datetime
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
EVENING_HTML = os.path.join(ROOT, "daily-evening.html")
INDEX_HTML = os.path.join(ROOT, "index.html")
SAMPLE_HTML = os.path.join(ROOT, "tests", "fixtures", "evening_sample.html")

LABEL = "AI 研判，未經回測，非保證"
SECTION_IDS = ("sec-delta", "sec-chips", "sec-view", "sec-plan", "sec-picks", "sec-risk")
BIAS_WORDS = ("偏多", "觀望偏多", "觀望", "觀望偏空", "偏空")
OUT_FORBIDDEN = ("放空", "賣出", "做空", "融券賣")
BODY_MAX_CJK = 3500
ARCHIVE_MAX = 7
ARCHIVE_MARK = '<section class="archive">'
WEEKDAYS = "一二三四五六日"
CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
STYLE_RE = re.compile(r"<style>.*?</style>", re.S)
TAG_RE = re.compile(r"<[^>]+>")
HEAD_DATE_RE = re.compile(r"(\d{4}) 年 (\d{1,2}) 月 (\d{1,2}) 日（週([一二三四五六日])）")
EDITION_RE = re.compile(r"第 \d+ 期")
H2_DAY_RE = re.compile(r"<h2[^>]*>[^<]*資料日 (\d{1,2})/(\d{1,2})")
TG_RE = re.compile(r'<span class="tg[^"]*">([^<]*)</span>')
MSG_RE = re.compile(r"""parent\.postMessage\(\s*\{[^}]*\bt\s*:\s*["']evening-h["'][^}]*\bh\s*:""")
NUM = r"([\d,]+(?:\.\d+)?)"
ENTRY_RE = re.compile(r"進場 %s–%s" % (NUM, NUM))
STOP_RE = re.compile(r"停損 %s" % NUM)
RESIST_RE = re.compile(r"壓力 %s" % NUM)
EMPTY_ROW_RE = re.compile(r'^\s*<td colspan="4">[^<]*今日無[^<]*</td>\s*$')
INVALID_RE = re.compile(r"站上 %s 移出觀察" % NUM)


def f(s: str) -> float:
    return float(s.replace(",", ""))


def split_body(html: str) -> tuple[str, str]:
    html = STYLE_RE.sub("", COMMENT_RE.sub("", html))
    if ARCHIVE_MARK not in html:
        return html, ""
    cur, arch = html.split(ARCHIVE_MARK, 1)
    return cur, arch


def section(html: str, sid: str) -> str:
    m = re.search(r'<section[^>]*\bid="%s"[^>]*>(.*?)</section>' % re.escape(sid), html, re.S)
    return m.group(1) if m else ""


def text(html: str) -> str:
    return TAG_RE.sub("", html)


def num_rows(sec: str, cls: str) -> int:
    n = 0
    for tbl in re.findall(r'<table class="pos %s">(.*?)</table>' % cls, sec, re.S):
        body = tbl.split("</thead>", 1)[-1]
        n += len(re.findall(r"<tr>(?:(?!</tr>).)*\d", body, re.S))
    return n


def check_evening(html: str) -> list[str]:
    problems = []
    cur, arch = split_body(html)
    head = text(cur.split("</header>", 1)[0])
    if LABEL not in head:
        problems.append(f"刊頭缺固定標示「{LABEL}」")
    for sid in SECTION_IDS:
        if not section(cur, sid):
            problems.append(f"缺 section #{sid}")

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

    # 相對午報、籌碼更新：資料日＝刊頭日；要有數字表，或明寫未取得／未出刊
    for sid, min_rows, escape in (("sec-delta", 4, ("未出刊", "未取得")), ("sec-chips", 4, ("未取得",))):
        sec = section(cur, sid)
        if not sec:
            continue
        d = H2_DAY_RE.search(sec)
        if not d:
            problems.append(f"#{sid} 標題缺資料日")
        elif issue and (int(d.group(1)), int(d.group(2))) != (issue.month, issue.day):
            problems.append(f"#{sid} 資料日 {d.group(1)}/{d.group(2)} 與刊頭日期不符")
        if num_rows(sec, "inst") < min_rows and not any(w in text(sec) for w in escape):
            problems.append(f"#{sid} 需有數字表（table.inst，至少 {min_rows} 列），或明寫「{'／'.join(escape)}」")
    delta = re.search(r'<p class="delta">(.*?)</p>', section(cur, "sec-delta"), re.S)
    if section(cur, "sec-delta") and (not delta or len(CJK_RE.findall(delta.group(1))) < 8):
        problems.append("#sec-delta 缺一句話交代相對午報改了什麼（p.delta）")

    # 盤勢綜合研判
    view = section(cur, "sec-view")
    bias = re.search(r'<p class="bias">(.*?)</p>', view, re.S)
    bias_tg = TG_RE.findall(bias.group(1)) if bias else []
    if len(bias_tg) != 1 or bias_tg[0].strip() not in BIAS_WORDS:
        problems.append("#sec-view 的 p.bias 需恰有一個 .tg，且為 " + "／".join(BIAS_WORDS))
    if view and "相對午報" not in text(view):
        problems.append("#sec-view 缺「相對午報：維持／上修／下修」")

    # 期指策略
    sides = re.findall(r'<div class="side">\s*<h3>(.*?)</h3>(.*?)</div>', section(cur, "sec-plan"), re.S)
    titles = [text(h) for h, _ in sides]
    if len(sides) != 2:
        problems.append(f"sec-plan 需恰有兩個 .side（現有 {len(sides)}）")
    for side in ("多單", "空單"):
        if not any(side in t for t in titles):
            problems.append(f"sec-plan 缺「{side}」欄")
    for h, body in sides:
        name = text(h).strip()
        rel = re.search(r'<p class="rel">(.*?)</p>', body, re.S)
        if not rel or "相對午報" not in rel.group(1):
            problems.append(f"sec-plan「{name}」欄缺 p.rel「相對午報：…」")
        for ses in ("夜盤", "日盤"):
            if not re.search(r"<li>\s*<b>%s</b>" % ses, body):
                problems.append(f"sec-plan「{name}」欄缺「{ses}」一列")

    # 個股名單
    # 整節「未取得」只在節內完全沒有 table.picks 時才放行；有表就照常逐列檢查。
    # 某一側 0 檔：該表保留，tbody 放單一列 <td colspan="4">今日無…</td>（EMPTY_ROW_RE）。
    picks = section(cur, "sec-picks")
    tables = re.findall(r'<table class="pos picks">(.*?)</table>', picks, re.S)
    if picks and not tables and "未取得" not in text(picks):
        problems.append("#sec-picks 需有兩張 table.picks（流入側、流出側）；整節取不到請寫「未取得」")
    if picks and tables:
        if len(tables) != 2:
            problems.append(f"#sec-picks 需恰有兩張 table.picks（流入側、流出側），現有 {len(tables)}；整節取不到請寫「未取得」")
        heads = re.findall(r"<h3[^>]*>(.*?)</h3>", picks, re.S)
        if not any("流入" in text(h) for h in heads) or not any("流出" in text(h) and "減碼觀察" in text(h) for h in heads):
            problems.append("#sec-picks 兩張表的小標需為「資金流入側」與「資金流出側（減碼觀察）」")
        for ti, tbl in enumerate(tables[:2]):
            rows = re.findall(r"<tr>(.*?)</tr>", tbl.split("</thead>", 1)[-1], re.S)
            if len(rows) == 1 and EMPTY_ROW_RE.search(rows[0]):
                continue                       # 這一側今日 0 檔
            if not rows:
                problems.append("#sec-picks 表格沒有任何列；0 檔時請放一列 <td colspan=\"4\">今日無…</td>")
            for row in rows:
                if len(re.findall(r"<td[ >]", row)) != 4:
                    problems.append("#sec-picks 表格每列需四欄（個股｜收盤｜參考價位｜依據）")
                    break
            for row in rows:
                t = text(row)
                who = t[:10]
                if ti == 0:
                    e, s = ENTRY_RE.search(t), STOP_RE.search(t)
                    if not e or not s:
                        problems.append(f"#sec-picks 流入側缺進場或停損：{who}")
                    elif not (f(s.group(1)) < f(e.group(1)) <= f(e.group(2))):
                        problems.append(f"#sec-picks 流入側價位順序錯（需 停損 < 進場下緣 ≤ 上緣）：{who}")
                else:
                    r, i = RESIST_RE.search(t), INVALID_RE.search(t)
                    if not i:
                        problems.append(f"#sec-picks 流出側缺「站上 … 移出觀察」：{who}")
                    elif r and not (f(r.group(1)) < f(i.group(1))):
                        problems.append(f"#sec-picks 流出側價位順序錯（需 壓力 < 移出觀察價）：{who}")
        out_part = picks.split("資金流出側", 1)[-1] if "資金流出側" in picks else ""
        for w in OUT_FORBIDDEN:
            if w in text(out_part):
                problems.append(f"#sec-picks 流出側不得出現「{w}」（用語限減碼觀察／壓力／移出觀察）")

    n = len(CJK_RE.findall(text(cur)))
    if n > BODY_MAX_CJK:
        problems.append(f"當期正文 {n} 漢字 > {BODY_MAX_CJK}")
    if not arch:
        problems.append("缺歷史存檔區")
    k = len(re.findall(r"<details\b", arch))
    if k > ARCHIVE_MAX:
        problems.append(f"歷史存檔 {k} 期 > {ARCHIVE_MAX}")
    stray = re.sub(r"<details\b.*?</details>", "", arch.split("</section>", 1)[0], flags=re.S)
    if len(CJK_RE.findall(text(stray))) > 40:
        problems.append("歷史存檔區有不在 <details> 內的大段內容")
    if not MSG_RE.search(html):
        problems.append('缺 postMessage 自動高度 script（t:"evening-h"）')
    return problems


def read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def test_current_evening_ok():
    assert check_evening(read(EVENING_HTML)) == []


def test_index_wires_evening_tab():
    idx = read(INDEX_HTML)
    assert 'data-tab="evening"' in idx and 'id="eveningFrame"' in idx
    assert '"evening-h": "eveningFrame"' in idx and 'bust("daily-evening.html")' in idx
    m = re.search(r"const HASH_TABS = \[([^\]]*)\]", idx)
    assert m and '"evening"' in m.group(1) and '"noon"' in m.group(1) and '"daily"' in m.group(1)


def test_index_evening_tab_shows_cards():
    """2026-12-12：LINE 22:30 圖卡推播停掉，圖卡改放晚報 tab（讀 taiwan-flow-live-v2 manifest）。"""
    idx = read(INDEX_HTML)
    assert 'id="eveningCards"' in idx and "loadEveningCards()" in idx
    csp = re.search(r'Content-Security-Policy" content="([^"]*)"', idx).group(1)
    img = re.search(r"img-src ([^;]*);", csp).group(1).split()
    assert "https://raw.githubusercontent.com/shihpc/taiwan-flow-live-v2/" in img
    base = re.search(r'const EV_CARDS_BASE = "([^"]+)"', idx).group(1)
    assert base == "https://raw.githubusercontent.com/shihpc/taiwan-flow-live-v2/main/data/cards/latest/"
    ids = re.findall(r'\["([a-z0-9-]+)", "', idx[idx.index("const EV_CARDS = ["):])[:6]
    assert ids == ["v2-dash-1", "v2-ov-6", "flows-foreign-1", "flows-trust-1", "pm-aetf-2", "pm-aetf-5"]


# ---------- 反向測試：一律對凍結樣本做變異 ----------

def _good() -> str:
    return read(SAMPLE_HTML)


def _sec(html: str, sid: str) -> str:
    return section(split_body(html)[0], sid)


def test_sample_fixture_ok():
    assert check_evening(_good()) == []


def test_missing_label_or_section_is_red():
    assert any("固定標示" in p for p in check_evening(_good().replace(LABEL, "")))
    assert any("sec-picks" in p for p in check_evening(_good().replace('id="sec-picks"', 'id="sec-x"')))


def test_label_must_be_in_masthead():
    moved = _good().replace('<p class="label8">' + LABEL + "</p>", "")
    assert LABEL in moved          # 免責段仍有同樣字句，但不在刊頭
    assert any("刊頭缺固定標示" in p for p in check_evening(moved))


def test_date_checks_are_red():
    assert any("資料日" in p for p in check_evening(_good().replace("2026 年 12 月 8 日（週二）", "2026 年 12 月 9 日（週三）")))
    assert any("星期不符" in p for p in check_evening(_good().replace("2026 年 12 月 8 日（週二）", "2026 年 12 月 8 日（週五）")))


def test_empty_tables_are_red_unless_declared():
    html = _good()
    for sid, word in (("sec-delta", "午報未出刊，無初值"), ("sec-chips", "未取得（來源尚未更新）")):
        sec = _sec(html, sid)
        tbl = re.search(r'<div class="poswrap">.*?</div>', sec, re.S).group(0)
        assert any(sid in p for p in check_evening(html.replace(tbl, "")))
        assert check_evening(html.replace(tbl, f"<p>{word}</p>")) == []


def test_delta_sentence_required():
    html = _good()
    d = re.search(r'<p class="delta">.*?</p>', html, re.S).group(0)
    assert any("p.delta" in p for p in check_evening(html.replace(d, "")))


def test_view_requires_bias_word_and_relation():
    assert any("sec-view" in p for p in check_evening(_good().replace('<span class="tg neu">觀望</span>', '<span class="tg neu">看壞</span>')))
    html = _good()
    view = _sec(html, "sec-view")
    assert any("相對午報" in p for p in check_evening(html.replace(view, view.replace("相對午報", "比起下午"))))


def test_plan_requires_both_sides_rel_and_sessions():
    html = _good()
    plan = _sec(html, "sec-plan")
    second = re.findall(r'<div class="side">.*?</div>', plan, re.S)[1]
    assert any(".side" in p for p in check_evening(html.replace(second, "<p>空單今日略</p>")))
    assert any("p.rel" in p for p in check_evening(html.replace('<p class="rel">相對午報：維持</p>', "", 1)))
    assert any("缺「夜盤」一列" in p for p in check_evening(re.sub(r"<li><b>夜盤</b>.*?</li>", "", html, count=1, flags=re.S)))


def test_picks_structure_and_levels():
    html = _good()
    picks = _sec(html, "sec-picks")
    tables = re.findall(r'<div class="poswrap">\s*<table class="pos picks">.*?</table>\s*</div>', picks, re.S)
    # 少一張表 → 紅；整節寫未取得（且沒有表）→ 放行
    assert any("兩張 table.picks" in p for p in check_evening(html.replace(tables[1], "")))
    h2 = re.search(r"<h2.*?</h2>", picks, re.S).group(0)
    assert check_evening(html.replace(picks, h2 + "<p>未取得（市場總覽尚未更新到今日）</p>")) == []
    # 節內有表時，出現「未取得」三字不得讓檢查整段跳過
    sneaky = html.replace("停損 2,710", "停損 2,990").replace("<h3>資金流入側</h3>", "<h3>資金流入側</h3><p>部分欄位未取得</p>")
    assert any("價位順序錯" in p for p in check_evening(sneaky))
    # 某一側 0 檔：表保留、單列 colspan → 放行；tbody 留空 → 紅
    tbody_out = re.search(r"<tbody>.*?</tbody>", tables[1], re.S).group(0)
    empty = '<tbody>\n      <tr><td colspan="4">今日無命中 2 個以上來源的個股</td></tr>\n      </tbody>'
    assert check_evening(html.replace(tbody_out, empty)) == []
    assert any("沒有任何列" in p for p in check_evening(html.replace(tbody_out, "<tbody></tbody>")))
    # 流入側：缺停損、價位順序錯
    assert any("缺進場或停損" in p for p in check_evening(html.replace("停損 2,710", "防守 2,710")))
    assert any("價位順序錯" in p for p in check_evening(html.replace("停損 2,710", "停損 2,990")))
    # 流出側：禁用語、壓力高於移出觀察價
    assert any("不得出現「放空」" in p for p in check_evening(html.replace("站上 2,235 移出觀察", "站上 2,235 移出觀察，可放空")))
    assert any("壓力 < 移出觀察價" in p for p in check_evening(html.replace("站上 2,235 移出觀察", "站上 2,200 移出觀察")))
    # 少一欄
    first_row = re.search(r"<tbody>\s*(<tr>.*?</tr>)", tables[0], re.S).group(1)
    cut = re.sub(r"<td>命中.*?</td>", "", first_row, flags=re.S)
    assert any("四欄" in p for p in check_evening(html.replace(first_row, cut)))


def test_budget_archive_and_message_contract():
    html = _good()
    assert any("漢字" in p for p in check_evening(html.replace('<section class="block" id="sec-risk">', "<p>" + "長" * 4000 + '</p><section class="block" id="sec-risk">')))
    assert any("歷史存檔" in p for p in check_evening(html.replace(ARCHIVE_MARK, ARCHIVE_MARK + "<details><summary>x</summary></details>" * 8)))
    assert any("不在 <details>" in p for p in check_evening(html.replace(ARCHIVE_MARK, ARCHIVE_MARK + "<p>" + "舊期內容" * 30 + "</p>")))
    assert any("postMessage" in p for p in check_evening(html.replace('t:"evening-h"', 't:"noon-h"')))

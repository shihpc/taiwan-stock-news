#!/usr/bin/env python3
"""每日決策卡（docs/decision-card.md）：抽取、新舊比對與輸出契約。免網路、免 token。"""
import json
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import decision_card as dc  # noqa: E402

EVENING = os.path.join(ROOT, "daily-evening.html")


def side(bias, day, target, stop, fail):
    return (f'<div class="side"><h3><span class="tg {bias}">x</span> 標題</h3><p class="rel">相對午報：維持</p><ul>'
            f"<li><b>夜盤</b>（今晚）：略</li><li><b>日盤</b>（12/28）：{day}</li><li><b>部位</b>：小量</li>"
            f"<li><b>目標</b>：{target}</li><li><b>停損</b>：{stop}</li><li><b>出場期限</b>：夜盤單 12/25 05:00 前出場；12/28 日盤單當日 13:45 前減半</li><li><b>失效情境</b>：{fail}</li></ul></div>")


def pick(name, code, entry="進場 1,395–1,440", stop="停損 1,320（收盤−8%）"):
    return (f"<tr><td><b>{name}</b>（{code}）</td><td>1</td><td><span class=\"lv\">{entry}</span><span class=\"lv\">{stop}</span></td>"
            "<td>命中 2 項</td></tr>")


def page(bias="觀望偏多", picks=None, prev=("3443 創意", "3533 嘉澤"), date="12 月 24 日", long_day=None):
    picks = [pick("創意", "3443"), pick("藥華藥", "6446")] if picks is None else picks
    arch = "".join(f"<li>{p}｜流入側｜收 1｜進場 1–2、停損 1（20日線）</li>" for p in prev)
    return f"""<header><p class="dateline"><strong>2026 年 {date}（週四）</strong></p></header>
<section class="block" id="sec-view"><p class="bias"><span class="tg long">{bias}</span></p></section>
<section class="block" id="sec-plan"><div class="plan">
{side("long", long_day or "開盤守住 37,970 並站穩 38,306 再進；或站上 38,471 後回測不破小量順勢。開在 38,650 以上不追", "38,471，其次 38,650；再上看 39,100", "跌破 37,777",
      "川普簽署法案，或放任法案自動生效；費半重挫。")}
{side("short", "反彈至 38,650–39,100 站不上分批布空；開低再說", "37,970，其次 37,777", "站上 39,200", "外資續買（今日終值 +1 億，未成立）；其他")}
</div></section>
<section class="block" id="sec-picks"><table class="pos picks"><tbody>{"".join(picks)}</tbody></table>
<table class="pos picks"><tbody><tr><td colspan="4">今日無命中 2 個以上來源的個股</td></tr></tbody></table></section>
<section class="archive"><details><ul><li>加權</li>{arch}</ul></details><details><ul><li>9999 舊的｜流入側｜收 1</li></ul></details></section>"""


def card(html, prev=None):
    e = dc.parse_evening(html)
    return dc.build_card(e, prev, dc.build_glance(e["date"], e["bias"], {}), "now")


def test_action_day():
    c = card(page())
    assert (c["date"], c["next_date"], c["action"]) == ("2026-12-24", "2026-12-28", True)
    f = c["futures"]
    assert (f["side"], f["headline"], f["entry"], f["target"]) == (
        "long", "條件到了才小量做多", "開盤守住 37,970 並站穩 38,306 再進", "38,471，其次 38,650；再上看 39,100")
    assert f["entry_more"] == "或站上 38,471 後回測不破小量順勢。開在 38,650 以上不追"      # 限制與第二種進場法不得丟
    assert f["deadline"] == "夜盤單 12/25 05:00 前出場；12/28 日盤單當日 13:45 前減半" and f["size"] == "小量"
    assert [x["code"] for x in c["stocks"]["new"]] == ["6446"] and c["stocks"]["same"] == 1
    assert c["stocks"]["new"][0]["entry"] == "1,395–1,440" and c["stocks"]["new"][0]["stop"] == "1,320"
    assert c["stocks"]["gone"] == [{"code": "3533", "name": "嘉澤"}]
    assert c["risk"] == "川普簽署法案，或放任法案自動生效"
    assert c["label"] == "AI 研判，未經回測，非保證"


def test_short_side_and_watch():
    c = card(page("偏空"))
    assert c["futures"]["side"] == "short" and c["futures"]["stop"] == "站上 39,200" and c["risk"] == "外資續買"
    c = card(page("觀望"))
    assert c["futures"] == {"side": None, "headline": "觀望，兩側條件見晚報"} and "川普" in c["risk"]


def test_new_capped_at_three_and_total_disclosed():
    c = card(page(picks=[pick(f"股{i}", str(2000 + i)) for i in range(5)], prev=()))
    assert len(c["stocks"]["new"]) == 3 and c["stocks"]["new_total"] == 5


def prev_card(**kw):
    p = card(page())
    return {**p, "date": "2026-12-23", "next_date": "2026-12-24", **kw}


def test_no_action_only_when_nothing_changed():
    same = dict(picks=[pick("創意", "3443")], prev=("3443 創意",))
    day = "開盤守住 37,970 並站穩 38,306 再進；或站上 38,471 後回測不破小量順勢。開在 38,650 以上不追"
    assert card(page(**same), prev_card())["action"] is False
    for changed in ("開盤守住 37,900 並站穩 38,306 再進", day.replace("守住", "跌破"), "川普否決法案後，" + day, day.replace("38,650", "38,500")):
        assert card(page(long_day=changed, **same), prev_card())["action"] is True
    assert card(page("偏多", **same), prev_card())["action"] is True          # 傾向字樣變了
    assert card(page("偏空", **same), prev_card())["action"] is True
    assert card(page(**same), None)["action"] is True                          # 沒有前一張可比
    assert card(page(**same), prev_card(next_date="2026-12-23"))["action"] is True   # 中間漏了一期
    assert card(page(prev=("3443 創意",)), prev_card())["action"] is True      # 有新列入
    assert card(page(picks=[pick("創意", "3443")]), prev_card())["action"] is True   # 有移出
    w = {**card(page("觀望")), "date": "2026-12-23", "next_date": "2026-12-24"}
    assert card(page("觀望", **same), w)["action"] is False
    assert card(page("觀望", long_day="開盤守住 37,000 再進", **same), w)["action"] is True   # 觀望日也要比兩側價位


@pytest.mark.parametrize("a,b", [("當日 13:45 前減半", "當日開盤全數出場"), ("川普簽署法案，或放任", "法案已簽署，或放任"), ("小量", "1/3 口")])
def test_deadline_risk_size_change_is_a_change(a, b):
    same = dict(picks=[pick("創意", "3443")], prev=("3443 創意",))
    assert card(page(**same).replace(a, b), prev_card())["action"] is True


def test_night_plan_change_is_a_change():
    same = dict(picks=[pick("創意", "3443")], prev=("3443 創意",))
    c = card(page(**same).replace("今晚）：略", "今晚）：手上多單先出清"), prev_card())
    assert c["action"] is True and c["plan_same"] is False


def test_correction_of_noon_plan_is_flagged():
    assert card(page())["fixed"] is False
    assert card(page().replace("相對午報：維持", "相對午報：修正（手上空單至少減半）", 1))["fixed"] is True


def test_norm_keeps_meaningful_slashes():
    n = lambda s: dc.norm(s, ["12/28", "12/24"])  # noqa: E731
    assert n("12/28 前") == dc.norm("12/29 前", ["12/29", "12/28"])
    assert n("部位 1/2") != n("部位 1/3") and n("38,500/38,700") != n("38,520/37,700") and n("12/23 PCE") != n("12/25 PCE")


def test_split_stop_kept_whole():
    html = page("偏空").replace("站上 39,200", "38,640 布的，站回 38,952 出場；38,952 布的沿用 39,400")
    assert card(html)["futures"]["stop"] == "38,640 布的，站回 38,952 出場；38,952 布的沿用 39,400"


@pytest.mark.parametrize("src", [{"us": {"groups": [{"rows": None}]}}, {"us": []}, {"daysummary": {"date": "2026-12-24", "index": {"tse": {"val": 1}}}},
                                 {"daysummary": {"date": "2026-12-24", "index": {"tse": {"val": None, "chgP": 1, "chg": 1}}}, "txf": {"close": 1}},
                                 {"daysummary": {"date": "2026-12-24", "index": None}}, {"evening": {"inst_spot": {"tse": {}}, "futures": None}}])
def test_bad_source_only_blanks_that_cell(src):
    g = dc.build_glance("2026-12-24", "觀望", src)
    assert g["taiex"] is None and g["inst"] is None and g["line"] == "觀望"


def test_latest_never_goes_backwards(tmp_path, monkeypatch):
    h, out = tmp_path / "e.html", tmp_path / "card"
    monkeypatch.setattr("sys.argv", ["x", "--html", str(h), "--out", str(out), "--no-net"])
    for d in ("24", "23"):
        h.write_text(page(date=f"12 月 {d} 日"), encoding="utf-8")
        dc.main()
    assert json.loads((out / "latest.json").read_text(encoding="utf-8"))["date"] == "2026-12-24"
    assert (out / "2026-12-23.json").exists()


def test_missing_list_is_said_not_hidden():
    html = page().replace('<table class="pos picks">', '<table class="x">')
    c = card(html, prev_card())
    assert c["stocks"]["ok"] is False and c["action"] is True and c["stocks"]["gone"] == []


@pytest.mark.parametrize("a,b", [("<b>停損</b>", "<b>止損</b>"), ("<b>出場期限</b>", "<b>期限</b>"), (">觀望偏多<", ">看多<"), ("（12/28）", "（下週一）"),
                                 ("（12/28）", "（12/20）"), ("進場 1,395", "買 1,395")])
def test_unparseable_evening_fails_loudly(a, b):
    with pytest.raises(dc.CardError):
        dc.parse_evening(page().replace(a, b))


def test_failure_writes_nothing(tmp_path, monkeypatch):
    h = tmp_path / "e.html"
    h.write_text(page().replace("<b>目標</b>", "<b>x</b>"), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["x", "--html", str(h), "--out", str(tmp_path / "card"), "--no-net"])
    with pytest.raises(dc.CardError):
        dc.main()
    assert not (tmp_path / "card").exists()


def test_rerun_same_day_is_not_its_own_previous(tmp_path, monkeypatch):
    h, out = tmp_path / "e.html", tmp_path / "card"
    monkeypatch.setattr("sys.argv", ["x", "--html", str(h), "--out", str(out), "--no-net"])
    h.write_text(page(date="12 月 24 日"), encoding="utf-8")
    dc.main()
    first = json.loads((out / "latest.json").read_text(encoding="utf-8"))
    dc.main()                                           # 同一天重跑不得拿自己當「前一天」
    again = json.loads((out / "latest.json").read_text(encoding="utf-8"))
    assert first["action"] is again["action"] is True and again["plan_same"] is False


def test_glance():
    src = {"daysummary": {"date": "2026-12-24", "index": {"tse": {"val": 38040.02, "chgP": 768.89, "chg": 2.06}}},
           "txf": {"close": 38306.0, "chg": 1144.0, "contract": "202701"},
           "evening": {"inst_spot": {"tse": {"total": 223.79, "foreign": 253.0}}, "futures": {"cur": {"foreign_tx": -99484}, "chg": {"foreign_tx": -881}}},
           "us": {"groups": [{"rows": [{"s": "^SOX", "chg": -0.9, "d": "2026-12-24"}, {"s": "TSM", "chg": -0.5, "d": "2026-12-24"}]}]}}
    g = dc.build_glance("2026-12-24", "觀望偏多", src)
    assert g["txf"]["basis"] == 266.0 and g["us"]["tsm"]["chg"] == -0.5
    assert g["line"] == "觀望偏多，法人買超，外資期貨空單增加"
    assert dc.build_glance("2026-12-28", "觀望", src)["taiex"] is None       # 非當日收盤不得冒充
    assert dc.glance_line("偏空", -30, {"net": -5, "chg": 2}) == "偏空，法人賣超，外資期貨空單減少"
    assert dc.glance_line("觀望", 3, {"net": 5, "chg": 2}) == "觀望，法人現貨買賣接近持平，外資期貨多單增加"
    assert dc.glance_line("觀望", None, None) == "觀望"
    assert dc.glance_line("觀望", None, {"net": -500, "chg": -1500}) == "觀望，外資期貨由淨多轉淨空"


def test_pick_txf_near_month_day_session():
    mk = lambda c, v, s="position", d="2026-12-24", p=1.0: {"date": d, "trading_session": s, "contract_date": c, "volume": v, "close": p, "spread": 2}  # noqa: E731
    r = dc.pick_txf([mk("202701", 100, p=38306), mk("202702", 5), mk("202701/202702", 999), mk("202701", 500, "after_market")], "2026-12-24")
    assert r == {"close": 38306, "chg": 2, "contract": "202701"}
    assert dc.pick_txf([mk("202701", 1, d="2026-12-23")], "2026-12-24") is None and dc.pick_txf(None, "x") is None


def test_current_evening_is_parseable():
    """現行晚報必須抽得出決策卡：紅了代表晚報的標記或用語偏離契約（docs/decision-card.md §3），要回頭改晚報。"""
    with open(EVENING, encoding="utf-8") as f:
        c = card(f.read())
    if c["futures"]["side"]:
        assert all(c["futures"][k] and len(c["futures"][k]) <= 160 for k in ("entry", "stop", "target", "deadline"))
    assert c["risk"] and len(c["risk"]) <= 80


def test_card_page_contract():
    with open(os.path.join(ROOT, "card.html"), encoding="utf-8") as f:
        s = f.read()
    assert "innerHTML" not in s and 'fetch(u,{cache:"no-cache"})' in s
    assert 'data/card/latest.json' in s and 't:"card-h"' in s and "Content-Security-Policy" in s

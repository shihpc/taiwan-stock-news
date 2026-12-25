"""名單成績單（docs/scorecard.md）的算法守門：全用手算得出來的小資料。"""
import json
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import scorecard as sc  # noqa: E402

DAYS = [f"2026-11-{i:02d}" for i in range(1, 31)]


def market(ret, idx=None):
    return sc.Market(list(DAYS), ret, {c: [2e5] * 30 for c in ret}, idx or [None] + [0.0] * 29)


def test_entries_first_listing_and_reentry():
    s = {"2026-11-01": ["1", "2"], "2026-11-02": ["2"], "2026-11-03": ["1", "2"]}
    assert sc.entries(s) == [("2026-11-01", "1"), ("2026-11-01", "2"), ("2026-11-03", "1")]


def test_path_starts_after_entry_and_never_peeks():
    r = [0.0] * 30
    r[3], r[4] = 0.5, 0.1                         # 進場日當天的漲幅不能算進去
    mk = market({"1111": r})
    assert mk.path("1111", 3, 5)[0][0] == pytest.approx(0.1)
    assert mk.path("1111", 25, 5) is None and mk.path("1111", 24, 5) is not None      # 還沒到期就是 None
    r[6] = None
    assert mk.path("1111", 3, 5) is None


def test_big_is_relative_to_index_any_close():
    r = [0.0] * 30
    r[5], r[6] = 0.12, -0.11                      # 中途到過 12% 就算，最後收回來也算
    assert sc.is_big(market({"1111": r}).path("1111", 4, 5))
    assert not sc.is_big(market({"1111": r}, [None] + [0.12 if i == 5 else -0.11 if i == 6 else 0.0 for i in range(1, 30)]).path("1111", 4, 5))


def test_score_list_entry_is_next_day_close():
    r = [0.0] * 30
    r[1] = 0.3                                    # 名單 11-01，隔天（進場日）大漲：不算
    r[2] = 0.05
    o = sc.score_list(market({"1111": r}), {"2026-11-01": ["1111"]}, 1)
    assert o["d5"]["n"] == 1 and o["d5"]["excess"] == pytest.approx(0.05) and o["read"] == {"move": "樣本不足", "dir": "樣本不足"}


def _o(x, t, halves, n=40, days=20, ratio=1.0):
    return {"move": {"n": n, "days": days, "ratio": ratio}, "d5": {"n": n, "days": days, "excess": x, "t": t, "halves": halves}}


@pytest.mark.parametrize("o,side,want", [
    (_o(.02, 2.5, [.01, .03]), 1, "目前對"), (_o(.02, 2.5, [.01, .03]), -1, "目前相反"), (_o(-.02, -2.5, [-.01, -.03]), -1, "目前對"),
    (_o(.02, 2.5, [-.01, .05]), 1, "還看不出"), (_o(.02, 1.9, [.01, .03]), 1, "還看不出"), (_o(.02, None, [None, None]), 1, "還看不出"),
    (_o(.02, 9, [.01, .03], n=29), 1, "樣本不足"), (_o(.02, 9, [.01, .03], days=14), 1, "樣本不足"), (_o(.02, 9, [.01, .03]), 0, "沒有方向主張")])
def test_direction_reading(o, side, want):
    assert sc.read(o, side)["dir"] == want


def test_move_reading():
    assert [sc.read(_o(0, 0, [0, 0], ratio=x), 0)["move"] for x in (1.25, 1.24, 0.8)] == ["比一般股票會動", "和一般股票差不多", "比一般股票不會動"]


def test_tstat_shrinks_with_overlap():
    d = {i: 0.01 + (i % 2) * 0.01 for i in range(20)}
    assert sc.tstat(d, 5) < sc.tstat(d, 1) and sc.tstat({1: .1, 2: .1}, 5) is None


def _px(o, h, lo, c):
    return [o, h, lo, c]


def test_evening_registered_stop_before_target(monkeypatch):
    mk = market({"1111": [0.0] * 30, "2222": [0.0] * 30})
    monkeypatch.setattr(sc, "eve_tables", lambda cur: ([{"code": "1111", "stop": 95.0}], [{"code": "2222", "stop": None}]))
    flat = {d: _px(100, 100, 100, 100) for d in DAYS}
    a = dict(flat)
    a["2026-11-03"] = _px(100, 109, 94, 100)      # 同一天都碰到：算停損
    a["2026-11-06"] = _px(100, 100, 100, 110)     # 第 5 日（次日算第 1 日）
    a["2026-11-07"] = _px(100, 100, 100, 200)     # 第 6 日不能算
    px = {"TAIEX": flat, "1111": a, "2222": {**flat, "2026-11-06": _px(100, 100, 90, 90)}}
    r = sc.eve_registered(mk, {"2026-11-01": ""}, px.get)
    assert r["long"]["excess"] == pytest.approx(.1) and r["long"]["first"] == {"stop": 1, "up8": 0, "none": 0}
    assert r["out"]["excess"] == pytest.approx(-.1) and r["out"]["win"] == 1.0
    r = sc.eve_registered(mk, {"2026-11-01": ""}, lambda c: None)
    assert r["long"]["n"] == 0 and r["long"]["missing_px"] == 1


def test_history_and_tables_parse_current_reports():
    cur = open(os.path.join(ROOT, "daily-evening.html"), encoding="utf-8").read().partition('<section class="archive">')[0]
    lg, ot = sc.eve_tables(cur)
    assert lg and all(len(x["code"]) == 4 for x in lg + ot) and all(x["stop"] for x in lg)      # 流出側可以整張空（今日無命中）
    assert sc.bias_of(cur, "sec-view") in sc.LONG_BIAS + sc.SHORT_BIAS + ("觀望",)
    noon = open(os.path.join(ROOT, "daily-noon.html"), encoding="utf-8").read().partition('<section class="archive">')[0]
    assert sc.bias_of(noon, "sec-bias") in sc.LONG_BIAS + sc.SHORT_BIAS + ("觀望",)


def test_committed_score_matches_page_contract():
    o = json.load(open(os.path.join(ROOT, "data", "score", "latest.json"), encoding="utf-8"))
    assert o["rule"] == sc.RULE_VERSION and [x["id"] for x in o["lists"]] == [x[0] for x in sc.LISTS]
    page = open(os.path.join(ROOT, "score.html"), encoding="utf-8").read()
    assert "innerHTML" not in page and "目前對」不代表以後對" in page

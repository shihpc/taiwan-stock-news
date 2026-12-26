"""名單成績單（docs/scorecard.md）的算法守門：全用手算得出來的小資料。"""
import json
import os
import subprocess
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


def test_first_snapshot_is_baseline_unless_asked():
    s = {"2026-11-01": ["1"], "2026-11-02": ["1", "2"]}
    assert sc.entries(s, first=False) == [("2026-11-02", "2")]


def _git(d, *a, when=None):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    subprocess.run(["git", "-C", str(d), *a], check=True, env=env, capture_output=True)


def test_only_versions_visible_before_entry_close(tmp_path):
    """收盤後才重寫的版本不用；收盤後才首次出現的那天整天不計。"""
    _git(tmp_path, "init", "-q")
    (tmp_path / "d").mkdir()

    def put(day, codes, when):
        (tmp_path / "d" / f"{day}.json").write_text(json.dumps(codes))
        _git(tmp_path, "add", "-A")
        _git(tmp_path, "commit", "-qm", "x", when=when)
    put("2026-11-02", ["1"], "2026-11-02T21:00:00+08:00")
    put("2026-11-02", ["1", "2"], "2026-11-03T13:29:00+08:00")
    put("2026-11-02", ["9"], "2026-11-03T13:31:00+08:00")
    put("2026-11-04", ["3"], "2026-11-05T15:00:00+08:00")
    put("2026-11-30", ["4"], "2026-12-05T15:00:00+08:00")            # 下一個交易日還沒到：先用現有的
    assert sc.snaps_from(market({"1111": [0.0] * 30}), str(tmp_path), "d", lambda j: j) == ({"2026-11-02": ["1", "2"], "2026-11-30": ["4"]}, 1)


def test_branch_commit_counts_from_merge_time(tmp_path):
    """分支上先寫好、進場後才合進 main 的，當時看不到。"""
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "d").mkdir()
    (tmp_path / "x").write_text("x")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base", when="2026-11-01T09:00:00+08:00")
    _git(tmp_path, "checkout", "-qb", "b")
    (tmp_path / "d" / "2026-11-02.json").write_text('["1"]')
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "list", when="2026-11-02T21:00:00+08:00")
    _git(tmp_path, "checkout", "-q", "main")
    _git(tmp_path, "merge", "-q", "--no-ff", "-m", "m", "b", when="2026-11-04T10:00:00+08:00")
    assert sc.snaps_from(market({"1111": [0.0] * 30}), str(tmp_path), "d", lambda j: j) == ({}, 1)


def test_market_load_treats_exdiv_halt_and_gap_as_missing(tmp_path):
    days = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]
    (tmp_path / "taiwan-flow-live-v2/data/chain_daily").mkdir(parents=True)
    (tmp_path / "taiwan-flows/data/daily").mkdir(parents=True)
    (tmp_path / "taiwan-flow-live-v2/data/chain_daily/series.json").write_text(json.dumps({"dates": days, "market": {"taiex": [100, 101, 102, 103, 104]}}))
    px = {"1111": [(100, 0), (90, 0), (99, 10), None, (99, 1)], "2222": [(50, 0), (0, 0), (50, 0), None, (51, 2)], "3333": [(10, 0), (10, 0), (11, 10), None, (11, 0)]}
    for i, d in enumerate(days):
        if d == "2026-11-05":
            continue
        rows = [[c, v[i][0], v[i][1], 1] for c, v in px.items()]
        (tmp_path / f"taiwan-flows/data/daily/{d.replace('-', '')}.json").write_text(json.dumps({"date": d, "cols": ["code", "close", "chg_pct", "amt"], "rows": rows}))
    mk = sc.Market.load(str(tmp_path))
    assert mk.holes == ["2026-11-05"]
    assert mk.ret["1111"] == [0, None, 0.1, None]       # 收盤變了卻記 0%＝除權息；缺檔隔天不能比
    assert mk.ret["2222"] == [0, None, 0, None]         # 收盤 0＝沒成交
    assert mk.ret["3333"] == [0, 0, 0.1, None]


def test_radar_card_keeps_rule_versions_apart():
    """v1（沒篩當沖）的上卡名單不混進來；查不到當沖標的那天當作沒有名單。"""
    f = sc.radar_card
    assert f({"rule": "radar-v1", "card": ["1"]}) is None and f({"rule": "radar-v2", "card_ok": False, "card": []}) is None
    assert f({"rule": "radar-v2", "card_ok": True, "card": ["1"]}) == ["1"] and f({"rule": "radar-v2", "card_ok": True, "card": []}) == []


def test_weekend_list_enters_on_next_trading_day():
    mk = sc.Market(["2026-11-06", "2026-11-09"], {}, {}, [None, 0.0])
    assert mk.entry("2026-11-07") == 1 and mk.entry("2026-11-06") == 1 and mk.entry("2026-11-09") == 2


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
    o = sc.score_list(market({"1111": r}), {"2026-11-01": ["1111"]}, 1, first=True)
    assert o["d5"]["n"] == 1 and o["d5"]["excess"] == pytest.approx(0.05) and o["read"] == {"move": "樣本不足", "dir": "樣本不足"}


def _o(x, t, halves, n=40, days=20, ratio=1.0, mt=2.5):
    return {"move": {"n": n, "days": days, "ratio": ratio, "t": mt}, "d5": {"n": n, "days": days, "excess": x, "t": t, "halves": halves}}


@pytest.mark.parametrize("o,side,want", [
    (_o(.02, 2.5, [.01, .03]), 1, "目前對"), (_o(.02, 2.5, [.01, .03]), -1, "目前相反"), (_o(-.02, -2.5, [-.01, -.03]), -1, "目前對"),
    (_o(.02, 2.5, [-.01, .05]), 1, "還看不出"), (_o(.02, 1.9, [.01, .03]), 1, "還看不出"), (_o(.02, -2.5, [.01, .03]), 1, "還看不出"), (_o(.02, None, [None, None]), 1, "還看不出"),
    (_o(.02, 9, [.01, .03], n=29), 1, "樣本不足"), (_o(.02, 9, [.01, .03], days=14), 1, "樣本不足"), (_o(.02, 9, [.01, .03]), 0, "沒有方向主張")])
def test_direction_reading(o, side, want):
    assert sc.read(o, side)["dir"] == want


def test_move_reading():
    f = lambda x, t: sc.read(_o(0, 0, [0, 0], ratio=x, mt=t), 0)["move"]  # noqa: E731
    assert [f(1.25, 2), f(1.24, 9), f(1.5, 1.9), f(.8, -2), f(.8037, -9), f(.5, 2)] == [
        "比一般股票會動", "看不出差別", "看不出差別", "比一般股票不會動", "看不出差別", "看不出差別"]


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
    assert r["long"]["excess"] == pytest.approx(.1) and r["long"]["first"] == {"stop": 1, "up8": 0, "none": 0, "no_stop": 0}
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
    assert "innerHTML" not in page and "目前對」不代表以後對" in page and "還沒算" in page

"""短線波動雷達（docs/radar.md）：選股規則、理由與輸出契約。免網路、免 token，數字都手算得出來。"""
import json
import math
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import decision_card as dc  # noqa: E402
import radar as rd  # noqa: E402

N = rd.WINDOW + 1


def days(stocks):
    """stocks：{code: 每日 (收盤, 漲跌, 成交值, 有持股比率) 的函式 i→tuple 或 None}"""
    out = []
    for i in range(N):
        out.append((f"2026-{9 + i // 28:02d}-{i % 28 + 1:02d}", {c: v for c, f in stocks.items() for v in [f(i)] if v}))
    return out


def st(vol, last=None, amt=2e5, last_amt=None, listed=True):
    """每天收盤都不同（避免被當成除權息），漲跌絕對值固定 vol。"""
    def f(i):
        end = i == N - 1
        return (100 + i, last if end and last is not None else (vol if i % 2 else -vol), last_amt if end and last_amt else amt, listed)
    return f


def test_score_weights_recent_more_and_needs_enough_days():
    assert rd.score([0.03] * 40) == pytest.approx(0.03)
    assert rd.score([0.01] * 30 + [0.05] * 10) > rd.score([0.05] * 10 + [0.01] * 30)
    assert rd.score([None] * 25 + [0.03] * 15) is None and rd.score([None] * 24 + [0.03] * 16) == pytest.approx(0.03)
    a, b = 1.0, 0.5 ** 0.1
    assert rd.score([None] * 10 + [0.0] * 15 + [0.02, 0.04]) == pytest.approx(math.sqrt((a * .04 ** 2 + b * .02 ** 2) / sum(.5 ** (k / 10) for k in range(17))))


def test_universe_filters():
    r = rd.scan(days({"1101": st(.02), "1102": st(.09, listed=False), "1103": st(.09, amt=9e4), "1104": lambda i: None if i == N - 1 else st(.09)(i),
                      "1105": lambda i: (0, 0, 0, True) if i == N - 1 else st(.09)(i)}))
    assert [x["code"] for x in r["list"]] == ["1101"]      # 興櫃、成交太小、今天沒交易都不列
    assert r["cover"] == 2                                  # 1101、1103 今天有收盤價（1102 是興櫃）


def test_limit_and_exdiv_are_missing_not_moves():
    def ipo(i):
        return (100 + i, .5 if i < 5 else .02, 2e5, True)

    def exdiv(i):                                           # 每天收盤都變、上游卻記 0%：全部當缺值 → 不足 16 筆
        return (100 + i, 0, 2e5, True)
    r = rd.scan(days({"1101": ipo, "1102": exdiv}))
    assert [(x["code"], round(x["vol"], 6)) for x in r["list"]] == [("1101", .02)]


def test_flat_day_is_a_real_zero():
    r = rd.scan(days({"1101": lambda i: (100, 0, 2e5, True)}))
    assert r["list"][0]["vol"] == 0


def test_top20_and_card_prefers_names_moving_today():
    s = {str(2000 + i): st(.05 - i * .001) for i in range(25)}
    s["2005"] = st(.045, last=.061)                         # 今天漲 6.1%
    s["2010"] = st(.040, last=-.06)                         # 今天跌 6%
    s["2024"] = st(.026, last_amt=2e6)                      # 爆量但不在前 20 檔
    r = rd.scan(days(s))
    top = r["list"]
    codes = [x["code"] for x in top]
    assert len(top) == 20 and "2024" not in codes
    v = [x["vol"] for x in top]
    assert v == sorted(v, reverse=True)
    calm = [x["code"] for x in top if not x["trig"]]
    card = rd.pick_card(top, dict.fromkeys(codes, ""))
    assert set(card[:2]) == {"2005", "2010"} and card[2:] == calm[:1]          # 不足用分數最高的補
    assert rd.pick_card(top, None) == card


def test_card_only_takes_daytradable():
    top = [{"code": str(i), "trig": i in (2, 4)} for i in range(1, 8)]
    assert rd.pick_card(top, {"1": "", "3": "Y", "4": "＊", "5": ""}) == ["4", "1", "3"]   # 2 今天有動靜但不能當沖；只能先買後賣的照放
    assert rd.pick_card(top, {"5": "", "99": ""}) == ["5"]                       # 不足就少放，不從名單外找
    assert rd.pick_card(top, {}) == []


def test_volume_trigger_excludes_today_from_average():
    r = rd.scan(days({"1101": st(.03, last_amt=3e5), "1102": st(.03, last_amt=2.9e5)}))
    assert [(x["code"], x["trig"], round(x["x"], 3)) for x in r["list"]] == [("1101", True, 1.5), ("1102", False, 1.45)]


def test_never_uses_later_data():
    s = {str(2000 + i): st(.05 - i * .001) for i in range(25)}
    d = days(s)
    assert rd.scan(d) == rd.scan([("2026-01-01", {})] * 3 + d)      # 窗外的舊資料也不影響


def _res():
    row = {"code": "1101", "close": 100.0, "chg": -.0768, "vol": .0761, "x": 2.44, "trig": True}
    return {"date": "2026-12-24", "cover": 1900, "universe": 432, "median": .052, "list": [row, {**row, "code": "1102", "chg": None, "x": None, "trig": False}]}


def test_build_reason_and_tags():
    diag = {"date": "2026-12-24", "stocks": {"1101": {"dp": 1, "dpu": "2026-12-29"}, "1102": {"dp": 0, "dpu": None}}}
    o = rd.build(_res(), {"1101": "台泥"}, diag, {"1101": "＊"}, "now")
    a, b = o["list"]
    assert a["why"] == "近期每天波動約 7.6%，12/24 −7.7%，成交值 2.4 倍"
    assert a["tags"] == ["處置中（到 12/29）", "不能先賣後買"] and b["tags"] == ["不能當沖"] and b["name"] == "1102"
    assert o["card"] == ["1101"] and o["card_ok"] is True
    assert b["why"].count("，") == 0 and o["missing"] == []
    for bad in ({**diag, "date": "2026-12-23"}, None, {"date": "2026-12-24", "stocks": {"1101": {"dp": None}}}):
        o = rd.build(_res(), {}, bad, None, "now")
        assert o["missing"] == ["處置股", "當沖資格"] and o["card"] == [] and o["card_ok"] is False and o["list"][0]["tags"] == []      # 取不到就不加註，也不能說沒有


def test_card_says_so_when_daytrade_list_is_missing():
    r = dc.pick_radar(rd.build(_res(), {}, None, None, "now"), "2026-12-24")
    assert r["ok"] and r["card_ok"] is False and r["rows"] == []


def test_fetch_daytrade_retries(monkeypatch):
    got = iter([None, None, {"1": ""}])
    monkeypatch.setattr(rd, "_daytrade", lambda d: next(got))
    monkeypatch.setattr(rd.time, "sleep", lambda s: None)
    assert rd.fetch_daytrade("x", 3) == {"1": ""}
    monkeypatch.setattr(rd, "_daytrade", lambda d: None)
    assert rd.fetch_daytrade("x", 3) is None


def test_partly_missing_disposal_is_disclosed():
    """名單裡有一檔不在 diag：不能讓「沒標」看起來像「沒被處置」。"""
    o = rd.build(_res(), {}, {"date": "2026-12-24", "stocks": {"1101": {"dp": 0}}}, {"1101": "", "1102": "Y"}, "now")
    assert o["missing"] == ["處置股"] and [x["tags"] for x in o["list"]] == [[], []]


@pytest.mark.parametrize("bad", [{"median": None}, {"median": "x"}, {"missing": None}, {"list": None}, {"card": ["9999"]}, {"card": None}])
def test_malformed_radar_only_blanks_its_own_section(bad):
    o = {**rd.build(_res(), {}, None, {"1101": ""}, "now"), **bad}
    assert dc.safe(lambda: dc.pick_radar(o, "2026-12-24")) is None


def _write(tmp_path, n_stock=1750):
    (tmp_path / "taiwan-flows/data/daily").mkdir(parents=True)
    cols = ["code", "close", "chg_pct", "vol", "amt", "f_pct"]
    for i, (d, _) in enumerate(days({})):
        rows = [[str(1000 + k), 100 + i, (1 + k % 7) * (1 if i % 2 else -1), 1, 2e5, 10.0] for k in range(n_stock)]
        (tmp_path / f"taiwan-flows/data/daily/{d.replace('-', '')}.json").write_text(json.dumps({"date": d, "cols": cols, "rows": rows}))
    (tmp_path / "taiwan-flows/data/meta.json").write_text(json.dumps({"stocks": {"1006": {"name": "甲"}}}))
    return d


def _run(monkeypatch, tmp_path, date):
    monkeypatch.setattr("sys.argv", ["x", "--root", str(tmp_path), "--date", date, "--out", str(tmp_path / "out"), "--no-net"])
    return rd.main()


def test_main_writes_and_refuses_incomplete(tmp_path, monkeypatch):
    d = _write(tmp_path)
    assert _run(monkeypatch, tmp_path, d) == 0
    o = json.loads((tmp_path / "out/latest.json").read_text(encoding="utf-8"))
    assert o["date"] == d and len(o["list"]) == 20 and o["card"] == [] and o["card_ok"] is False and o["rule"] == rd.RULE_VERSION and o["list"][0]["name"] == "甲"
    with pytest.raises(rd.RadarError):
        _run(monkeypatch, tmp_path, "2026-12-31")           # 還沒有那天的資料：不得拿前一天冒充
    assert not (tmp_path / "out/2026-12-31.json").exists()


def test_main_refuses_when_a_market_is_missing(tmp_path, monkeypatch):
    d = _write(tmp_path, n_stock=1200)
    with pytest.raises(rd.RadarError):
        _run(monkeypatch, tmp_path, d)
    assert not (tmp_path / "out").exists()


def test_card_takes_same_day_radar_only():
    o = rd.build(_res(), {"1101": "台泥"}, None, {"1101": ""}, "now")
    r = dc.pick_radar(o, "2026-12-24")
    assert r["ok"] and r["card_ok"] and r["date"] == "2026-12-24" and r["total"] == 2 and r["median"] == 5.2 and r["missing"] == ["處置股"] and r["rows"] == [{k: o["list"][0][k] for k in ("code", "name", "why", "tags")}]
    assert dc.pick_radar(o, "2026-12-28") == dc.pick_radar(None, "2026-12-28") == {"ok": False}


def test_committed_radar_contract():
    """線上名單的形狀，以及兩個畫面都不得出現方向主張。"""
    o = json.load(open(os.path.join(ROOT, "data", "radar", "latest.json"), encoding="utf-8"))
    codes = [x["code"] for x in o["list"]]
    assert o["rule"] == rd.RULE_VERSION and len(set(codes)) == rd.N_LIST and len(o["card"]) <= rd.N_CARD and set(o["card"]) <= set(codes)
    assert not [x["name"] for x in o["list"] if x["code"] in o["card"] and "不能當沖" in x["tags"]]
    card = open(os.path.join(ROOT, "card.html"), encoding="utf-8").read()
    idx = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    assert "不分漲跌" in card and "不是進場名單" in card and "今天沒有更新" in card
    assert "loadEveningRadar()" in idx and "未經回測，非保證" in idx and "data/radar/latest.json" in idx

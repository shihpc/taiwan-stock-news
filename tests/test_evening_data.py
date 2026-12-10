#!/usr/bin/env python3
# tests/test_evening_data.py
# 每日晚報資料彙整工具 tools/evening_data.py 的單元測試（免網路；離線來源在 tests/fixtures/evening_src/）。
# 這支工具算的是會寫進晚報的數字與個股參考價位（影響投資判讀），改規則＝改 docs/evening-report.md §5 與這裡。
from __future__ import annotations

import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import evening_data as ed  # noqa: E402

SRC = os.path.join(ROOT, "tests", "fixtures", "evening_src")
D = "2026-01-06"


def test_tick_size_bands():
    assert [ed.tick_size(p) for p in (9.99, 10, 49.95, 50, 99.9, 100, 499.5, 500, 999, 1000, 2950)] == \
        [0.01, 0.05, 0.05, 0.1, 0.1, 0.5, 0.5, 1.0, 1.0, 5.0, 5.0]


def test_to_tick_modes():
    assert ed.to_tick(2861.5, "down") == 2860.0
    assert ed.to_tick(2861.5, "up") == 2865.0
    assert ed.to_tick(163.26) == 163.5
    assert ed.to_tick(49.97, "down") == 49.95
    assert ed.to_tick(None) is None and ed.to_tick(0) is None


def test_ma_price_roundtrip():
    assert abs(ed.ma_price(210.0, 5.0) - 200.0) < 1e-9      # 收盤高於均線 5%
    assert ed.ma_price(None, 1.0) is None and ed.ma_price(100, None) is None


def test_long_levels_ma20_stop():
    # 收盤 200、5 日線 196.08、20 日線 190.48（乖離 5%）→ 進場區 [196, 200]、停損 20 日線
    lv = ed.long_levels(200.0, 2.0, 5.0, 1.0)
    assert lv["entry_low"] == 196.0 and lv["entry_high"] == 200.0
    assert lv["stop"] == 190.0 and lv["stop_by"] == "20日線" and lv["no_chase"] is False
    assert lv["stop"] < lv["entry_low"] <= lv["entry_high"]


def test_long_levels_far_above_ma20_uses_pct_stop():
    # 20 日線乖離 20% → 停損改收盤−8%；當日 +8% → 不追價；5 日線在收盤之上 → 進場下緣收盤×0.97
    lv = ed.long_levels(50.0, -1.0, 20.0, 8.0)
    assert lv["stop_by"] == "收盤−8%" and lv["stop"] == 46.0
    assert lv["entry_low"] == 48.5 and lv["no_chase"] is True


def test_long_levels_exactly_12pct_uses_ma20():
    # 乖離正好 12.00% 仍用 20 日線（規則寫 ≤12%）；12.01% 才改用收盤−8%
    assert ed.long_levels(112.0, 1.0, 12.0)["stop_by"] == "20日線"
    assert ed.long_levels(112.0, 1.0, 12.01)["stop_by"] == "收盤−8%"


def test_mktbal_change_from_raw_values():
    mb = {"daily": [{"date": "2026-12-07", "margin_money": 427640528000, "short_shares": 201177, "sbl_short_value": 3118838520420},
                    {"date": "2026-12-08", "margin_money": 429094813000, "short_shares": 187338, "sbl_short_value": 3096376491580}]}
    out = ed.mktbal(mb, "2026-12-08")
    assert out["chg"] == {"margin_yi": 14.54, "short_lots": -13839, "sbl_short_yi": -224.62}


def test_long_levels_missing_ma():
    lv = ed.long_levels(100.0, None, None)
    assert lv["entry_low"] == 97.0 and lv["stop"] == 92.0 and lv["stop_by"] == "收盤−8%"
    assert ed.long_levels(None, 1, 1) is None


def test_out_levels_orders_resist_below_invalid():
    # 收盤 1000、5 日線 1041.67、20 日線 1111.11 → 壓力取近的 5 日線、失效取遠的 20 日線
    lv = ed.out_levels(1000.0, -4.0, -10.0)
    assert lv["resist_by"] == "5日線" and lv["invalid_by"] == "20日線"
    assert lv["resist"] == 1045.0 and lv["invalid"] == 1115.0 and lv["resist"] < lv["invalid"]
    # 20 日線較近（2026-12-08 台積電的情形）→ 壓力 20 日線、失效 5 日線
    lv2 = ed.out_levels(2130.0, -4.53, -3.61)
    assert lv2["resist_by"] == "20日線" and lv2["invalid_by"] == "5日線" and lv2["resist"] < lv2["invalid"]


def test_out_levels_one_or_no_ma_above():
    one = ed.out_levels(100.0, 2.0, -5.0)
    assert one["resist_by"] == "20日線" and one["invalid_by"] == "壓力+3%" and one["resist"] < one["invalid"]
    none = ed.out_levels(100.0, 2.0, 5.0)
    assert none["resist"] is None and none["invalid"] == 105.0 and none["invalid_by"] == "收盤+5%"


def test_build_offline_numbers():
    out = ed.build(D, SRC)
    assert out["ready"] == {"inst_spot": True, "futures": True, "mktbal": True, "aetf_today": True,
                            "picks_today": True, "noon_initial": False}
    assert out["inst_spot"]["tse"] == {"foreign": 20.0, "trust": -3.0, "dealer": 1.5, "total": 18.5}
    assert out["inst_spot"]["otc"]["total"] == 0.3 and out["inst_spot"]["prev_date"] == "2026-01-05"
    assert out["inst_spot"]["tse_prev"]["total"] == -7.5
    assert out["futures"]["cur"] == {"foreign_tx": -30000, "trust_tx": 20000, "dealer_tx": -500, "foreign_small": 7000}
    assert out["futures"]["chg"] == {"foreign_tx": -2000, "trust_tx": -1000, "dealer_tx": 200, "foreign_small": 300}
    assert out["mktbal"]["cur"]["margin_yi"] == 4015.0 and out["mktbal"]["chg"] == \
        {"margin_yi": 15.0, "short_lots": -10000, "sbl_short_yi": -100.0}
    a = out["aetf"]
    assert a["net_yi"] == -3.0 and a["null_val"] == 1 and a["top_buy"][0] == {"code": "1111", "name": "甲公司", "val_yi": 5.0}
    assert a["top_sell"][0]["code"] == "2222"


def test_build_offline_picks():
    p = ed.build(D, SRC)["picks"]
    assert [x["code"] for x in p["long"]] == ["1111", "5555"]          # 命中 1 個來源的 6666 不入列
    assert p["long"][0]["sources"] == ["來源甲", "來源乙", "來源丙"] and p["long_total"] == 3
    assert p["long"][1]["levels"]["no_chase"] is True
    assert [x["code"] for x in p["out"]] == ["2222"] and p["out"][0]["levels"]["resist_by"] == "5日線"
    assert p["rule"] == ed.RULE_VERSION


def test_stale_sources_are_flagged_not_hidden():
    out = ed.build("2026-01-07", SRC)       # 來源都停在 01-06
    assert out["inst_spot"] is None and out["mktbal"] is None
    assert out["ready"]["aetf_today"] is False and out["ready"]["picks_today"] is False
    assert out["pick2_new_today"] is None


def test_noon_initial_parse_and_revision():
    noon = ('<header class="masthead"><p><strong>2026 年 1 月 6 日（週二）</strong></p></header>'
            '<section class="block" id="sec-inst"><table class="pos inst"><tbody>'
            '<tr><td><b>外資</b>（上市）</td><td><b>+19.50</b></td><td>−10.00</td><td></td></tr>'
            '<tr><td><b>投信</b>（上市）</td><td><b>−3.10</b></td><td>+5.00</td><td></td></tr>'
            '<tr><td><b>自營商</b>（上市）</td><td><b>+1.50</b></td><td>−2.50</td><td></td></tr>'
            '<tr><td><b>上市合計</b></td><td><b>+17.90</b></td><td>−7.50</td><td></td></tr>'
            '</tbody></table></section>')
    assert ed.noon_initial(noon, D) == {"foreign": 19.5, "trust": -3.1, "dealer": 1.5, "total": 17.9}
    assert ed.noon_initial(noon, "2026-01-07") is None           # 午報不是當日 → 不採用
    out = ed.build(D, SRC, noon)
    assert out["inst_revision"] == {"foreign": 0.5, "trust": 0.1, "dealer": 0.0, "total": 0.6}

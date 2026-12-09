#!/usr/bin/env python3
"""每日晚報（籌碼版）資料彙整：把晚報要用的數字一次算好，輸出 JSON。

規格正本：docs/evening-report.md §4（資料口徑）、§5（個股參考價位規則，未經回測）。
產製 session 只准引用本工具的輸出寫數字，不得另行心算或估計；取不到的欄位為 null，頁面標「未取得」。

用法：
    python tools/evening_data.py --date 2026-12-09 [--noon daily-noon.html] > /tmp/evening.json
    python tools/evening_data.py --date 2026-12-09 --src-dir <離線目錄>   # 測試用，檔名見 SOURCES
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import urllib.request

RAW = "https://raw.githubusercontent.com/shihpc"
SOURCES = {
    "totals": "taiwan-flows/main/data/totals.json",
    "futures": "taiwan-flows/main/data/futures/{ymd}.json",
    "futures_prev": "taiwan-flows/main/data/futures/{ymd_prev}.json",
    "mktbal": "postmkt/main/data/market_balance_history.json",
    "overview": "postmkt/main/data/overview/latest.json",
    "diag": "postmkt/main/data/diag/diag.json",
    "pick2": "postmkt/main/data/pick2/track.json",
    "aetf": "taiwan-flow-live-v2/main/data/aetf/diff.json",
}
YI = 1e8                 # 元 → 億元
K_TO_YI = 1e5            # 千元 → 億元
MAX_LONG, MAX_OUT = 8, 5
LONG_MIN_HITS, OUT_MIN_HITS = 2, 2
RULE_VERSION = "evening-levels-v1"


def r2(x):
    return None if x is None else round(float(x) + 0.0, 2)


# ---------- 純函式：升降單位與參考價位（docs/evening-report.md §5） ----------

def tick_size(price: float) -> float:
    """台股股票升降單位。"""
    if price < 10:
        return 0.01
    if price < 50:
        return 0.05
    if price < 100:
        return 0.1
    if price < 500:
        return 0.5
    if price < 1000:
        return 1.0
    return 5.0


def to_tick(price, mode="nearest"):
    """把價位對齊升降單位；mode＝nearest／down／up。"""
    if price is None or price <= 0:
        return None
    t = tick_size(price)
    q = price / t
    if mode == "down":
        n = math.floor(q + 1e-9)
    elif mode == "up":
        n = math.ceil(q - 1e-9)
    else:
        n = math.floor(q + 0.5)
    return round(n * t, 2)


def ma_price(close, dist_pct):
    """diag 的 ma5／ma20 是「收盤距均線 %」；還原均線價位。"""
    if close is None or dist_pct is None or dist_pct <= -100:
        return None
    return close / (1 + dist_pct / 100.0)


def long_levels(close, ma5_pct, ma20_pct, chg_pct=None):
    """資金流入側：進場參考區與停損（規則 v1，未經回測）。

    進場區：5 日線在收盤之下 → [max(5日線, 收盤×0.97), 收盤]；否則 [收盤×0.97, 收盤]。
    停損：收盤在 20 日線之上且乖離 ≤12% → 20 日線；否則收盤×0.92。
    當日漲幅 ≥7% → 加註「不追價」（進場區仍照上式，供回測時參考）。
    """
    if not close:
        return None
    m5, m20 = ma_price(close, ma5_pct), ma_price(close, ma20_pct)
    lo = max(m5, close * 0.97) if (m5 is not None and m5 < close) else close * 0.97
    if m20 is not None and m20 < close and ma20_pct <= 12:      # 直接比來源的乖離%，避免浮點把 12.00% 判成超過
        stop, stop_by = m20, "20日線"
    else:
        stop, stop_by = close * 0.92, "收盤−8%"
    out = {
        "entry_low": to_tick(lo, "down"), "entry_high": to_tick(close),
        "stop": to_tick(stop, "down"), "stop_by": stop_by,
        "ma5": to_tick(m5) if m5 else None, "ma20": to_tick(m20) if m20 else None,
        "no_chase": bool(chg_pct is not None and chg_pct >= 7),
    }
    if out["stop"] is not None and out["entry_low"] is not None and out["stop"] >= out["entry_low"]:
        out["stop"], out["stop_by"] = to_tick(close * 0.92, "down"), "收盤−8%"
    return out


def out_levels(close, ma5_pct, ma20_pct):
    """資金流出側（減碼觀察）：反彈壓力與轉強失效價（規則 v1，未經回測）。

    壓力＝收盤上方最近的一條均線（5 日線、20 日線取較低者）；兩條都在收盤之下 → 無（只列觀察）。
    失效價（站上視為轉強、移出觀察）＝收盤上方較高的那條均線；上方只有一條 → 壓力×1.03；
    上方沒有均線 → 收盤×1.05。失效價一律高於壓力。
    """
    if not close:
        return None
    m5, m20 = ma_price(close, ma5_pct), ma_price(close, ma20_pct)
    above = sorted([(v, n) for v, n in ((m5, "5日線"), (m20, "20日線")) if v is not None and v > close])
    if not above:
        res, res_by, inv, inv_by = None, None, close * 1.05, "收盤+5%"
    elif len(above) == 1 or to_tick(above[0][0], "up") == to_tick(above[1][0], "up"):
        res, res_by = above[0]
        inv, inv_by = res * 1.03, "壓力+3%"
    else:
        (res, res_by), (inv, inv_by) = above[0], above[1]
    return {"resist": to_tick(res, "up") if res else None, "resist_by": res_by,
            "invalid": to_tick(inv, "up"), "invalid_by": inv_by,
            "ma5": to_tick(m5) if m5 else None, "ma20": to_tick(m20) if m20 else None}


# ---------- 各來源整理 ----------

def inst_spot(totals, date):
    rows, dates = totals.get("rows", {}), totals.get("dates", [])
    if date not in rows or date not in dates:
        return None
    i = dates.index(date)
    prev = dates[i - 1] if i > 0 else None

    def one(d, mkt):
        x = (rows.get(d) or {}).get(mkt)
        if not x:
            return None
        f, t, dl = x["f_net_k"] / K_TO_YI, x["t_net_k"] / K_TO_YI, x["d_net_k"] / K_TO_YI
        return {"foreign": r2(f), "trust": r2(t), "dealer": r2(dl), "total": r2(f + t + dl)}
    return {"date": date, "prev_date": prev, "unit": "億元",
            "tse": one(date, "tse"), "otc": one(date, "otc"),
            "tse_prev": one(prev, "tse") if prev else None, "otc_prev": one(prev, "otc") if prev else None}


def fut_net(fut):
    if not fut:
        return None
    c = fut["cols"]
    li, si = c.index("long_open_interest_balance_volume"), c.index("short_open_interest_balance_volume")
    net = {}
    for r in fut["rows"]:
        net[(r[0], r[2])] = r[li] - r[si]
    g = lambda prod, who: net.get((prod, who))
    small = [g("MTX", "外資"), g("TMF", "外資")]
    return {"foreign_tx": g("TX", "外資"), "trust_tx": g("TX", "投信"), "dealer_tx": g("TX", "自營商"),
            "foreign_small": sum(v for v in small if v is not None) if any(v is not None for v in small) else None}


def mktbal(mb, date):
    daily = mb.get("daily", [])
    idx = next((i for i, d in enumerate(daily) if d.get("date") == date), None)
    if idx is None:
        return None
    cur, prev = daily[idx], (daily[idx - 1] if idx > 0 else None)

    def conv(d):
        return {"date": d["date"], "margin_yi": r2(d["margin_money"] / YI), "short_lots": d["short_shares"],
                "sbl_short_yi": r2(d["sbl_short_value"] / YI)}
    out = {"cur": conv(cur), "prev": conv(prev) if prev else None}
    if prev:
        out["chg"] = {"margin_yi": r2((cur["margin_money"] - prev["margin_money"]) / YI),   # 用原值相減再四捨五入
                      "short_lots": cur["short_shares"] - prev["short_shares"],
                      "sbl_short_yi": r2((cur["sbl_short_value"] - prev["sbl_short_value"]) / YI)}
    return out


def aetf(diff, date):
    pd = (diff.get("primary_date") or "").replace("/", "-")
    stocks = [s for s in diff.get("stocks", []) if s.get("val") is not None]
    buys = sorted((s for s in stocks if s["val"] > 0), key=lambda s: -s["val"])[:3]
    sells = sorted((s for s in stocks if s["val"] < 0), key=lambda s: s["val"])[:3]
    f = lambda s: {"code": s["c"], "name": (s.get("n") or "").replace(" ", ""), "val_yi": r2(s["val"] / YI)}
    return {"date": pd, "is_today": pd == date, "n_etf": len(diff.get("etfs", {})),
            "net_yi": r2(sum(s["val"] for s in stocks) / YI), "top_buy": [f(s) for s in buys], "top_sell": [f(s) for s in sells],
            "null_val": sum(1 for s in diff.get("stocks", []) if s.get("val") is None)}


def picks(overview, diag, date):
    dstocks = (diag or {}).get("stocks", {})

    def side(blk, lim, min_hits, fn):
        names = {s["id"]: s["name"] for s in blk.get("sources", [])}
        rows = [r for r in blk.get("rows", []) if r.get("count", 0) >= min_hits]
        rows.sort(key=lambda r: (-r["count"], -(r.get("streak") or 0), r["key"]))
        out, skipped = [], []
        for r in rows:
            if len(out) >= lim:
                break
            d = dstocks.get(r["key"], {})
            close = (r.get("px") or {}).get("close") or d.get("c")
            chg = (r.get("px") or {}).get("chg_pct")
            lv = fn(close, d.get("ma5"), d.get("ma20"), chg) if fn is long_levels else fn(close, d.get("ma5"), d.get("ma20"))
            if lv is None:                      # 取不到收盤價（例如 ETF 入榜）→ 不列入，另計 skipped
                skipped.append(r["key"])
                continue
            out.append({"code": r["key"], "name": r.get("name"), "close": close, "chg_pct": chg,
                        "px_date": (r.get("px") or {}).get("date"), "hits": r["count"], "streak": r.get("streak"),
                        "sources": [names.get(h, h) for h in r.get("hits", [])], "levels": lv,
                        "ma_missing": d.get("ma5") is None or d.get("ma20") is None})
        return out, skipped
    lg, lg_skip = side(overview.get("stocks", {}), MAX_LONG, LONG_MIN_HITS, long_levels)
    ot, ot_skip = side((overview.get("out") or {}).get("stocks", {}), MAX_OUT, OUT_MIN_HITS, out_levels)
    return {"date": overview.get("date"), "is_today": overview.get("date") == date and (diag or {}).get("date") == date,
            "diag_date": (diag or {}).get("date"), "rule": RULE_VERSION,
            "long": lg, "out": ot, "skipped_no_price": lg_skip + ot_skip,
            "long_total": len(overview.get("stocks", {}).get("rows", [])),
            "out_total": len((overview.get("out") or {}).get("stocks", {}).get("rows", []))}


NUM = r"([+\-−＋]?[\d,]+(?:\.\d+)?)"


def _num(s):
    return float(s.replace(",", "").replace("−", "-").replace("＋", "+"))


def noon_initial(html, date):
    """從當日午報頁面讀三大法人上市初值（午報第一張 table.pos.inst 的第 2 欄）。午報非當日 → None。"""
    if not html:
        return None
    m = re.search(r"(\d{4}) 年 (\d{1,2}) 月 (\d{1,2}) 日", html.split("</header>", 1)[0])
    if not m or "%04d-%02d-%02d" % tuple(int(x) for x in m.groups()) != date:
        return None
    sec = re.search(r'<section[^>]*id="sec-inst"[^>]*>(.*?)</section>', html, re.S)
    tbl = re.search(r'<table class="pos inst">(.*?)</table>', sec.group(1), re.S) if sec else None
    if not tbl:
        return None
    out = {}
    for label, key in (("外資", "foreign"), ("投信", "trust"), ("自營", "dealer"), ("上市合計", "total")):
        mm = re.search(r"<tr><td><b>%s[^<]*</b>[^<]*</td>\s*<td>(?:<b>)?%s" % (label, NUM), tbl.group(1))
        out[key] = _num(mm.group(1)) if mm else None
    return out if all(v is not None for v in out.values()) else None


# ---------- I/O ----------

def fetch(name, date, prev, src_dir=None):
    rel = SOURCES[name].format(ymd=date.replace("-", ""), ymd_prev=(prev or "").replace("-", ""))
    try:
        if src_dir:
            with open(os.path.join(src_dir, name + ".json"), encoding="utf-8") as f:
                return json.load(f)
        with urllib.request.urlopen(f"{RAW}/{rel}", timeout=40) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:                      # 取不到就是 None；只印類型，不印網址或內容
        print(f"[evening_data] {name}: 取不到（{type(e).__name__}）", file=sys.stderr)
        return None


def build(date, src_dir=None, noon_html=None):
    totals = fetch("totals", date, None, src_dir) or {}
    spot = inst_spot(totals, date)
    prev = spot["prev_date"] if spot else None
    fut, fut_prev = fetch("futures", date, prev, src_dir), (fetch("futures_prev", date, prev, src_dir) if prev else None)
    fn, fp = fut_net(fut), fut_net(fut_prev)
    mb, ov, dg, ae = (fetch(k, date, prev, src_dir) for k in ("mktbal", "overview", "diag", "aetf"))
    p2 = fetch("pick2", date, prev, src_dir)
    init = noon_initial(noon_html, date)
    out = {
        "date": date, "rule": RULE_VERSION,
        "inst_spot": spot,
        "inst_initial_from_noon": init,
        "inst_revision": ({k: r2(spot["tse"][k] - init[k]) for k in init} if (spot and spot.get("tse") and init) else None),
        "futures": {"cur": fn, "prev": fp,
                    "chg": ({k: (fn[k] - fp[k]) if (fn.get(k) is not None and fp.get(k) is not None) else None for k in fn} if fn and fp else None)},
        "mktbal": mktbal(mb, date) if mb else None,
        "aetf": aetf(ae, date) if ae else None,
        "picks": picks(ov, dg, date) if ov else None,
        "pick2_new_today": ([{"code": x["code"], "name": x.get("name")} for x in (p2 or {}).get("new_today", [])]
                            if p2 and p2.get("date") == date else None),
    }
    out["ready"] = {
        "inst_spot": spot is not None, "futures": fn is not None, "mktbal": out["mktbal"] is not None,
        "aetf_today": bool(out["aetf"] and out["aetf"]["is_today"]),
        "picks_today": bool(out["picks"] and out["picks"]["is_today"]),
        "noon_initial": init is not None,
    }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="台北日期 YYYY-MM-DD")
    ap.add_argument("--noon", help="當日午報頁面路徑（讀三大法人初值）")
    ap.add_argument("--src-dir", help="離線來源目錄（測試用）")
    a = ap.parse_args()
    noon = None
    if a.noon and os.path.exists(a.noon):
        with open(a.noon, encoding="utf-8") as f:
            noon = f.read()
    json.dump(build(a.date, a.src_dir, noon), sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == "__main__":
    main()

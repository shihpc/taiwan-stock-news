#!/usr/bin/env python3
"""短線波動雷達：每晚從全市場挑出接下來 5 個交易日最可能大幅波動的 20 檔，其中能當沖的最多 3 檔上決策卡。輸出 data/radar/。

規格與凍結的規則：docs/radar.md（改規則要改 RULE_VERSION，舊名單不回頭重算）。
**只說「可能會大動」，不說往哪邊**；沒有呼叫任何 LLM。資料不齊就失敗、不寫檔。

用法：python tools/radar.py --root <放著 taiwan-flows 的目錄> [--date 2026-12-24] [--no-net]
      python tools/radar.py --root <另含 taiwan-flow-live-v2> --replay     # 用歷史資料重演同一套規則，只印結果（有 FINMIND_TOKEN 才能重演「只放能當沖的」）
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decision_card import get_json, need  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
RAW = "https://raw.githubusercontent.com/shihpc/"
RULE_VERSION = "radar-v2"                    # v2 只改上卡：只放能當沖的；完整 20 檔的規則和 v1 相同
N_LIST, N_CARD = 20, 3
WINDOW, HALF_LIFE, MIN_RET = 40, 10, 16      # 看最近 40 個交易日，越近權重越大（每 10 日減半），至少 16 筆有效漲跌
MIN_AMT = 1e5                                # 20 日均成交值 ≥1 億（千元）
LIMIT = 0.105                                # 超過漲跌幅上限＝新股上市頭幾天或資料異常，不計
TRIG_CHG, TRIG_VOL = 0.06, 1.5               # 今天有動靜：漲跌 ≥6%，或成交值 ≥前 5 日平均 1.5 倍
MIN_COVER = 1700                             # 當天有收盤價的上市櫃股票少於此數＝缺一整塊市場，不出名單
TPE = dt.timezone(dt.timedelta(hours=8))


class RadarError(RuntimeError):
    pass


def load_days(root: str, upto: str | None = None, n: int | None = WINDOW + 1) -> list:
    """taiwan-flows 每日檔 → [(日期, {code: (收盤, 漲跌小數, 成交值千元, 有沒有外資持股比率)})]，舊到新。"""
    ps = sorted(glob.glob(os.path.join(root, "taiwan-flows/data/daily/*.json")))
    if upto:
        ps = [p for p in ps if os.path.basename(p)[:8] <= upto.replace("-", "")]
    out = []
    for p in ps[-n:] if n else ps:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        c, x, r, a, fp = (d["cols"].index(k) for k in ("code", "close", "chg_pct", "amt", "f_pct"))
        out.append((d["date"], {row[c]: (row[x] or 0, None if row[r] is None else row[r] / 100, row[a] or 0, row[fp] is not None)
                                for row in d["rows"] if re.fullmatch(r"[1-9]\d{3}", row[c])}))
    return out


def score(rets: list) -> float | None:
    """rets 舊到新、缺值為 None；回傳近期加權的日波動（均方根）。"""
    s = w = n = 0.0
    for k, r in enumerate(reversed(rets)):
        if r is not None:
            q = 0.5 ** (k / HALF_LIFE)
            s, w, n = s + q * r * r, w + q, n + 1
    return math.sqrt(s / w) if n >= MIN_RET else None


def scan(days: list) -> dict:
    """days＝到名單日為止的每日資料（至少 WINDOW+1 天才有完整窗）。回傳完整名單；不看任何之後的資料。"""
    win = days[-(WINDOW + 1):]
    date, today = win[-1]
    listed = {c for _, d in win[-10:] for c, v in d.items() if v[3]}      # 興櫃沒有外資持股比率；興櫃沒有漲跌幅限制，不能混在一起比
    cover = sum(1 for c, v in today.items() if c in listed and v[0] > 0)
    rows = []
    for c in listed:
        t = today.get(c)
        if not t or t[0] <= 0:                                             # 今天沒成交
            continue
        amts = [d[c][2] if c in d else None for _, d in win]
        a20 = [x for x in amts[-20:] if x is not None]
        if len(a20) < 16 or sum(a20) / len(a20) < MIN_AMT:
            continue
        rets, last = [], None
        for _, d in win:
            px, r = d[c][:2] if c in d else (0, None)
            stale = r == 0 and last is not None and px != last             # 上游填 0% 但收盤變了：多為除權息，不當成 0
            rets.append(None if r is None or px <= 0 or stale or abs(r) > LIMIT else r)
            last = px or last
        rets = rets[-WINDOW:]
        s = score(rets)
        if s is None:
            continue
        a5 = [x for x in amts[-6:-1] if x is not None]
        base = sum(a5) / len(a5) if len(a5) >= 4 else 0
        rows.append({"code": c, "close": t[0], "chg": rets[-1], "vol": s, "x": amts[-1] / base if base else None})
    rows.sort(key=lambda r: (-r["vol"], r["code"]))
    top = rows[:N_LIST]
    for r in top:
        r["trig"] = abs(r["chg"] or 0) >= TRIG_CHG or (r["x"] or 0) >= TRIG_VOL
    return {"date": date, "cover": cover, "universe": len(rows), "median": statistics.median(r["vol"] for r in rows) if rows else None,
            "list": top}


def pick_card(top: list, ok) -> list:
    """上卡：完整名單裡能當沖的（ok 是當沖標的，None＝不篩），今天有動靜的先上，其餘依波動補，最多 3 檔；不從 20 檔以外找。"""
    return [r["code"] for r in sorted((r for r in top if ok is None or r["code"] in ok), key=lambda r: not r["trig"])[:N_CARD]]


# ---------- 補名稱與交易限制（只加註，不影響名單） ----------

def why(r: dict, date: str) -> str:
    """固定句型的理由。"""
    s = [f"近期每天波動約 {r['vol'] * 100:.1f}%"]
    if r["chg"] is not None:
        s.append(f"{int(date[5:7])}/{int(date[8:10])} {'+' if r['chg'] > 0 else '−' if r['chg'] < 0 else ''}{abs(r['chg']) * 100:.1f}%")
    if (r["x"] or 0) >= TRIG_VOL:
        s.append(f"成交值 {r['x']:.1f} 倍")
    return "，".join(s)


def tags(code: str, date: str, diag, dtr) -> list:
    out = []
    s = ((diag or {}).get("stocks") or {}).get(code) or {}
    if s.get("dp") == 1:
        u = s.get("dpu") or ""
        out.append("處置中" + (f"（到 {int(u[5:7])}/{int(u[8:10])}）" if re.fullmatch(r"\d{4}-\d\d-\d\d", u) else ""))
    if dtr is not None:
        m = dtr.get(code)
        if m is None:
            out.append("不能當沖")
        elif m in ("*", "＊"):
            out.append("不能先賣後買")
    return out


def fetch_daytrade(date: str, tries: int = 1):
    """當天可現股當沖的股票 {code: 先賣後買標記}；取不到或明顯不完整回 None。"""
    for i in range(tries):
        if i:
            time.sleep(5)
        out = _daytrade(date)
        if out:
            return out
    return None


def _daytrade(date: str):
    tok = os.environ.get("FINMIND_TOKEN", "")
    if not tok:
        return None
    q = urllib.parse.urlencode({"dataset": "TaiwanStockDayTrading", "start_date": date, "end_date": date})
    rows = (get_json("https://api.finmindtrade.com/api/v4/data?" + q, {"Authorization": "Bearer " + tok}) or {}).get("data") or []
    out = {str(r.get("stock_id")): str(r.get("BuyAfterSale") or "").strip() for r in rows if r.get("date") == date}
    return out if len(out) >= MIN_COVER else None        # 只回一個市場時也會少於這個數


def build(res: dict, names: dict, diag, dtr, now: str) -> dict:
    diag = diag if (diag or {}).get("date") == res["date"] else None
    lst = [{"code": r["code"], "name": names.get(r["code"]) or r["code"], "close": r["close"],
            "chg": None if r["chg"] is None else round(r["chg"] * 100, 2), "vol": round(r["vol"] * 100, 2),
            "x": None if r["x"] is None else round(r["x"], 2), "trig": r["trig"], "why": why(r, res["date"]),
            "tags": tags(r["code"], res["date"], diag, dtr)} for r in res["list"]]
    ds = (diag or {}).get("stocks") or {}             # 名單裡任何一檔查不到處置狀態就算沒取得：沒標不等於沒被處置
    miss = [n for n, ok in (("處置股", all((ds.get(r["code"]) or {}).get("dp") is not None for r in res["list"])), ("當沖資格", dtr is not None)) if not ok]
    return {"schema": 1, "rule": RULE_VERSION, "date": res["date"], "generated_at": now, "universe": res["universe"],
            "median": round(res["median"] * 100, 2), "card_ok": dtr is not None,      # False＝不知道誰能當沖，卡上不放個股
            "card": pick_card(res["list"], dtr) if dtr is not None else [], "list": lst, "missing": miss}


def evening_date() -> str:
    with open(os.path.join(ROOT, "daily-evening.html"), encoding="utf-8") as f:
        m = need(re.search(r"(\d{4}) 年 (\d{1,2}) 月 (\d{1,2}) 日", f.read().split("</header>", 1)[0]), "刊頭日期")
    return dt.date(*map(int, m.groups())).isoformat()


def replay(root: str) -> None:
    """把同一套規則逐日套回歷史，再用名單成績單的算法記分。規則就是看著這段資料定的，所以只能當參考，不是驗證。"""
    import scorecard as sc
    days = load_days(root, n=None)
    mk = sc.Market.load(root)
    full, card, card1 = {}, {}, {}
    tok = bool(os.environ.get("FINMIND_TOKEN"))
    dts = {}
    if tok:
        from concurrent.futures import ThreadPoolExecutor
        ds = [d for d, _ in days[WINDOW:]]
        with ThreadPoolExecutor(6) as ex:
            dts = dict(zip(ds, ex.map(lambda d: fetch_daytrade(d, 3), ds)))
        print(f"當沖標的：{len(ds)} 天，取不到 {[d for d in ds if not dts[d]]}")
    for i in range(WINDOW, len(days)):
        r = scan(days[:i + 1])
        if r["date"] in mk.pos:
            full[r["date"]], card1[r["date"]] = [x["code"] for x in r["list"]], pick_card(r["list"], None)
            if dts.get(r["date"]):
                card[r["date"]] = pick_card(r["list"], dts[r["date"]])
    if card:
        n = sorted(card)
        size = [len(card[d]) for d in n]
        keep = [c in dts[b] for a, b in zip(n, n[1:]) for c in card[a]]
        print(f"完整名單平均 {sc.mean([sum(c in dts[d] for c in full[d]) for d in n]):.1f} 檔能當沖；上卡檔數分布 { {k: size.count(k) for k in range(4)} }；"
              f"上卡股票隔天仍能當沖 {sc.mean([float(x) for x in keep]):.3f}；最近一天 {n[-1]} {card[n[-1]]}")
    for name, snaps in (("完整 20 檔", full), ("上卡 v1 不篩當沖", card1), ("上卡 v2 只放能當沖", card)):
        ds = sorted(snaps)
        if not ds:
            continue
        for lab, part in (("全期", ds), ("前半", ds[:len(ds) // 2]), ("後半", ds[len(ds) // 2:])):
            s = {d: snaps[d] for d in part}
            o = sc.score_list(mk, s, 0)
            ev = [(mk.entry(d), c) for d in part for c in s[d]]
            big = [(e, float(sc.is_big(p))) for e, c in ev for p in [mk.path(c, e, 5)] if p]
            base = [mk.base_big(e) for e, _ in big]
            print(f"{name} {lab} {part[0]}～{part[-1]}｜每日全部名單 大動 {sc.mean([x for _, x in big]):.3f} 對照 {sc.mean(base):.3f}"
                  f"｜只算新上榜 n={o['move']['n']} 大動 {o['move']['rate']} 對照 {o['move']['base']} t={o['move']['t']}"
                  f"｜5 日比大盤 {o['d5']['excess']} t={o['d5']['t']} 贏 {o['d5']['win']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--date", help="名單日；預設取現行晚報的刊頭日期")
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "radar"))
    ap.add_argument("--no-net", action="store_true")
    ap.add_argument("--replay", action="store_true")
    a = ap.parse_args()
    if a.replay:
        replay(a.root)
        return 0
    date = a.date or evening_date()
    days = load_days(a.root, date)
    if not days or days[-1][0] != date:
        raise RadarError(f"taiwan-flows 還沒有 {date} 的資料")
    if len(days) < WINDOW + 1:
        raise RadarError(f"只有 {len(days)} 天資料")
    res = scan(days)
    if res["cover"] < MIN_COVER or len(res["list"]) < N_LIST:
        raise RadarError(f"{date} 只有 {res['cover']} 檔上市櫃股票有收盤價，資料不齊")
    with open(os.path.join(a.root, "taiwan-flows/data/meta.json"), encoding="utf-8") as f:
        names = {k: v.get("name") for k, v in json.load(f)["stocks"].items()}
    diag = None if a.no_net else get_json(RAW + "postmkt/main/data/diag/diag.json")
    dtr = None if a.no_net else fetch_daytrade(date, 3)
    if dtr:
        print(f"當沖標的 {len(dtr)} 檔，先賣後買標記種類 {sorted(set(dtr.values()))}")
    o = build(res, names, diag, dtr, dt.datetime.now(TPE).isoformat(timespec="seconds"))
    os.makedirs(a.out, exist_ok=True)
    fs = [date + ".json"]
    try:                                             # 重跑舊日期不得把 latest 倒退
        with open(os.path.join(a.out, "latest.json"), encoding="utf-8") as f:
            newer = json.load(f)["date"] > date
    except (OSError, ValueError, KeyError, TypeError):
        newer = False
    for name in fs + ([] if newer else ["latest.json"]):
        with open(os.path.join(a.out, name), "w", encoding="utf-8") as f:
            f.write(json.dumps(o, ensure_ascii=False, indent=1) + "\n")
    nm = {x["code"]: x["name"] for x in o["list"]}
    print(f"雷達 {date}：{o['universe']} 檔中取 {len(o['list'])} 檔，上卡 {'、'.join(nm[c] for c in o['card']) or '無'}，缺 {o['missing'] or '無'}")
    if o["missing"] and not a.no_net:
        print("::warning::雷達缺註記：" + "、".join(o["missing"]))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RadarError as err:
        print(f"::error::波動雷達沒有更新：{err}")
        sys.exit(1)

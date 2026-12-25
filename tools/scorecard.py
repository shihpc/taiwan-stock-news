#!/usr/bin/env python3
"""名單成績單：每份名單分開記「有沒有大動」與「方向對不對」，輸出 data/score/latest.json。

規格與預先寫定的算法：docs/scorecard.md（改算法要改 RULE_VERSION，舊結果不回頭重寫）。只記分，不改任何名單、不下架任何功能。

用法：python tools/scorecard.py --root <放著 taiwan-flows、taiwan-flow-live-v2、postmkt、taiwan-stock-iching 的目錄> [--no-net]
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import math
import os
import re
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decision_card import get_json, section, text  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
RULE_VERSION = "scorecard-v1"
H = (5, 20)                       # 持有交易日數
BIG = 0.10                        # 「大動」：5 日內任一收盤，累計漲跌和大盤差到 10%
MIN_AMT = 1e5                     # 全體對照組：20 日均成交值 ≥1 億（資料單位千元）
MIN_N, MIN_DAYS = 30, 15          # 少於此數只列數字、不寫判讀
BAD = ("2026-12-16", "2026-12-24")   # postmkt 上櫃股缺漏的資料日（postmkt/docs/diag-completeness.md）
LONG_BIAS, SHORT_BIAS = ("偏多", "觀望偏多"), ("偏空", "觀望偏空")


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def mean(v):
    return sum(v) / len(v) if v else None


def rnd(x, n=4):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(x, n)


# ---------- 價格 ----------

class Market:
    """全市場日報酬（taiwan-flows chg_pct，已依參考價計算，除權息日不失真）與加權指數日報酬。"""

    def __init__(self, days, ret, amt, idx):
        self.days, self.ret, self.amt, self.idx = days, ret, amt, idx      # ret/amt：{code:[…對齊 days]}；idx：[指數日報酬]
        self.pos = {d: i for i, d in enumerate(days)}
        self._base = {}

    @classmethod
    def load(cls, root):
        ser = jload(os.path.join(root, "taiwan-flow-live-v2/data/chain_daily/series.json"))
        tx = dict(zip(ser["dates"], ser["market"]["taiex"]))
        rows = []
        for p in sorted(glob.glob(os.path.join(root, "taiwan-flows/data/daily/*.json"))):
            d = jload(p)
            if tx.get(d["date"]):
                rows.append(d)
        days = [d["date"] for d in rows]
        ret, amt = {}, {}
        for i, d in enumerate(rows):
            c, x, a = (d["cols"].index(k) for k in ("code", "chg_pct", "amt"))
            for r in d["rows"]:
                code = r[c]
                if len(code) != 4 or not code.isdigit() or code[0] == "0":
                    continue
                if code not in ret:
                    ret[code], amt[code] = [None] * len(days), [None] * len(days)
                ret[code][i] = None if r[x] is None else r[x] / 100
                amt[code][i] = r[a]
        idx = [None] + [tx[b] / tx[a] - 1 for a, b in zip(days, days[1:])]
        return cls(days, ret, amt, idx)

    def path(self, code, e, h):
        """e 日收盤進場後 h 個交易日的累計（個股, 大盤）；資料還沒到或中間缺值回 None。停牌日缺值即不計。"""
        r = self.ret.get(code)
        if r is None or e + h >= len(self.days):
            return None
        s = m = 1.0
        out = []
        for i in range(e + 1, e + h + 1):
            if r[i] is None:
                return None
            s *= 1 + r[i]
            m *= 1 + self.idx[i]
            out.append((s - 1, m - 1))
        return out

    def beta(self, code, e, w=60):
        xs = [(self.ret[code][i], self.idx[i]) for i in range(max(1, e - w + 1), e + 1) if self.ret[code][i] is not None]
        if len(xs) < 40:
            return None
        ma, mb = mean([a for a, _ in xs]), mean([b for _, b in xs])
        v = sum((b - mb) ** 2 for _, b in xs)
        return sum((a - ma) * (b - mb) for a, b in xs) / v if v else None

    def liquid(self, e):
        out = []
        for c, a in self.amt.items():
            w = [x for x in a[max(0, e - 19):e + 1] if x is not None]
            if len(w) >= 16 and sum(w) / len(w) >= MIN_AMT:
                out.append(c)
        return out

    def base_big(self, e):
        """同一進場日，全體成交夠大的股票 5 日內大動的比例。"""
        if e not in self._base:
            v = [is_big(p) for p in (self.path(c, e, 5) for c in self.liquid(e)) if p]
            self._base[e] = mean([float(x) for x in v])
        return self._base[e]


def is_big(path):
    return max(abs(s - m) for s, m in path[:5]) >= BIG


# ---------- 名單 ----------

def entries(snaps: dict) -> list:
    """每份名單的「新上榜」：這一期有、上一期快照沒有。連續上榜只算第一次。回傳 [(日期, 代號)]。"""
    out, prev = [], set()
    for d in sorted(snaps):
        cur = set(snaps[d])
        out += [(d, c) for c in sorted(cur - prev)]
        prev = cur
    return out


def snaps_from(root, pat, pick):
    out = {}
    for p in sorted(glob.glob(os.path.join(root, pat))):
        m = re.fullmatch(r"(\d{4}-\d\d-\d\d)\.json", os.path.basename(p))
        if m:
            v = pick(jload(p))
            if v is not None:
                out[m.group(1)] = v
    return out


def ov_side(blk):
    return [r["key"] for r in ((blk or {}).get("stocks") or {}).get("rows", []) if r.get("count", 0) >= 2]


def iching(field):
    def f(d):
        out = set()
        for b in (d.get("blocks") or {}).values():
            for k in field:
                out |= set((b.get("lists") or {}).get(k) or [])
        return sorted(out)
    return f


def report_history(repo=ROOT):
    """午報與晚報各期最後一版（git 歷史）。以內容分辨：有 sec-picks 是晚報、有 sec-cal 是午報（12-09 前兩者共用檔名）。"""
    noon, eve = {}, {}
    for f in ("daily-noon.html", "daily-evening.html"):
        hs = subprocess.run(["git", "-C", repo, "log", "--format=%H", "--", f], capture_output=True, text=True, check=True).stdout.split()
        for h in hs:                                                  # 新到舊：同一天只留第一次遇到的＝最後一版
            r = subprocess.run(["git", "-C", repo, "show", f"{h}:{f}"], capture_output=True, text=True)
            if r.returncode:
                continue
            s = r.stdout
            m = re.search(r"(\d{4}) 年 (\d{1,2}) 月 (\d{1,2}) 日", s.split("</header>", 1)[0])
            if not m:
                continue
            d = dt.date(*map(int, m.groups())).isoformat()
            cur = s.partition('<section class="archive">')[0]
            (eve if 'id="sec-picks"' in cur else noon).setdefault(d, cur)
    return noon, eve


def bias_of(cur, sid):
    m = re.search(r'<p class="bias">.*?<span class="tg[^"]*">(.*?)</span>', section(cur, sid), re.S)
    return text(m.group(1)) if m else None


def eve_tables(cur):
    """(流入側 [{code, stop}], 流出側 [代號])"""
    t = re.findall(r'<table class="pos picks">(.*?)</table>', section(cur, "sec-picks"), re.S)
    res = []
    for x in t[:2]:
        rows = []
        for tr in re.findall(r"<tr>(.*?)</tr>", x, re.S):
            m = re.search(r"（(\d{4})）", text(tr))
            if m:
                s = re.search(r"停損 ([\d,.]+)", text(tr))
                rows.append({"code": m.group(1), "stop": float(s.group(1).replace(",", "")) if s else None})
        res.append(rows)
    return (res + [[], []])[:2]


# ---------- 記分 ----------

def tstat(by_day: dict, h: int):
    """以進場日平均為單位；持有期重疊，有效天數以 天數÷h 計（保守）。"""
    v = list(by_day.values())
    if len(v) < 3:
        return None
    m = mean(v)
    sd = math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))
    eff = max(len(v) / h, 1)
    return m / (sd / math.sqrt(eff)) if sd else None


def score_list(mk: Market, snaps: dict, side: int, otc_gap: bool = True) -> dict:
    """side：+1 預期贏大盤、−1 預期輸大盤、0 沒有方向主張（只看會不會動）。進場＝名單日的下一個交易日收盤。"""
    ev = [(mk.pos[d] + 1, d, c) for d, c in entries(snaps) if d in mk.pos and c in mk.ret]
    out = {"snapshots": len(snaps), "from": min(snaps, default=None), "to": max(snaps, default=None), "entries": len(ev),
           "in_bad_window": sum(1 for _, d, _ in ev if BAD[0] <= d <= BAD[1]) if otc_gap else 0}
    big, base = [], []
    for e, _, c in ev:
        p = mk.path(c, e, 5)
        if p and mk.base_big(e) is not None:
            big.append(float(is_big(p)))
            base.append(mk.base_big(e))
    nd = len({e for e, _, c in ev if mk.path(c, e, 5)})
    b, a = mean(big), mean(base)
    out["move"] = {"n": len(big), "days": nd, "rate": rnd(b), "base": rnd(a), "ratio": rnd(b / a, 2) if b is not None and a else None}
    for h in H:
        rows = []
        for e, _, c in ev:
            p = mk.path(c, e, h)
            if p:
                s, m = p[-1]
                bt = mk.beta(c, e)
                rows.append((e, s - m, None if bt is None else s - bt * m))
        day = {}
        for e, x, _ in rows:
            day.setdefault(e, []).append(x)
        byd = {e: mean(v) for e, v in day.items()}
        ds = sorted(byd)
        half = [mean([x for e, x, _ in rows if (e < ds[len(ds) // 2]) == first]) for first in (True, False)] if len(ds) > 1 else [None, None]
        adj = [x for _, _, x in rows if x is not None]
        out[f"d{h}"] = {"n": len(rows), "days": len(ds), "excess": rnd(mean([x for _, x, _ in rows])), "adj": rnd(mean(adj)),
                        "win": rnd(mean([float(x * (side or 1) > 0) for _, x, _ in rows])), "halves": [rnd(x) for x in half],
                        "t": rnd(tstat(byd, h), 2)}
    out["read"] = read(out, side)
    return out


def read(o: dict, side: int) -> dict:
    """固定句型的判讀；門檻寫死在 docs/scorecard.md §3。"""
    mv, d5 = o["move"], o["d5"]
    if mv["n"] < MIN_N or mv["days"] < MIN_DAYS:
        a = "樣本不足"
    else:
        a = "比一般股票會動" if mv["ratio"] >= 1.25 else ("比一般股票不會動" if mv["ratio"] <= 0.8 else "和一般股票差不多")
    if side == 0:
        return {"move": a, "dir": "沒有方向主張"}
    if d5["n"] < MIN_N or d5["days"] < MIN_DAYS:
        b = "樣本不足"
    else:
        x, hv = d5["excess"] * side, [None if v is None else v * side for v in d5["halves"]]
        sig = abs(d5["t"] or 0) >= 2 and all(v is not None and v * x > 0 for v in hv)
        b = ("目前對" if x > 0 else "目前相反") if sig else "還看不出"
    return {"move": a, "dir": b}


def bias_score(mk: Market, hist: dict, sid: str) -> dict:
    hit = n = up = 0
    rows = []
    for d in sorted(hist):
        b = bias_of(hist[d], sid)
        if d not in mk.pos or mk.pos[d] + 1 >= len(mk.days):
            continue
        r = mk.idx[mk.pos[d] + 1]
        s = 1 if b in LONG_BIAS else -1 if b in SHORT_BIAS else 0
        rows.append({"date": d, "bias": b, "next": rnd(r), "hit": None if not s else r * s > 0})
        if s:
            n += 1
            hit += r * s > 0
        up += r > 0
    return {"n": n, "hit": hit, "issues": len(rows), "up_days": up, "rows": rows}


def rank(v):
    o = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(o):
        j = i
        while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
            j += 1
        for k in range(i, j + 1):
            r[o[k]] = (i + j) / 2
        i = j + 1
    return r


def corr(a, b):
    ma, mb = mean(a), mean(b)
    va, vb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb) if va and vb else None


def pick2_ic(mk: Market, root) -> dict:
    """選股二預先登錄的檢定（postmkt/docs/pick2-score.md §5）：分數與之後 N 日報酬的 rank IC，逐日算再平均。"""
    out = {}
    for h in (5, 20, 60):
        ics = []
        for d, rows in snaps_from(root, "postmkt/data/pick2/daily/*.json", lambda j: j.get("rows")).items():
            if d not in mk.pos:
                continue
            xs = [(v["score"], p[-1][0]) for c, v in rows.items() if v.get("score") is not None and c in mk.ret
                  for p in [mk.path(c, mk.pos[d] + 1, h)] if p]
            if len(xs) >= 30:
                ics.append(corr(rank([a for a, _ in xs]), rank([b for _, b in xs])))
        ics = [x for x in ics if x is not None]
        out[f"d{h}"] = {"days": len(ics), "ic": rnd(mean(ics)), "pos": rnd(mean([float(x > 0) for x in ics]))}
    return out


def pick2_track(root) -> dict:
    t = jload(os.path.join(root, "postmkt/data/pick2/track.json"))
    x = [r for r in t.get("tracking", []) if r.get("src") == "auto" and r.get("ret") is not None and r.get("pool_ret") is not None and r.get("days")]
    dif = [r["ret"] - r["pool_ret"] for r in x]
    return {"date": t.get("date"), "n": len(x), "excess": rnd(mean(dif)), "win": rnd(mean([float(v > 0) for v in dif])),
            "mdd": rnd(mean([r["mdd"] for r in x if r.get("mdd") is not None])),
            "deleted": len(t.get("deleted") or [])}


# ---------- 晚報個股：預先登錄的檢定（需要開高低價） ----------

def fetch_ohlc(code, start):
    tok = os.environ.get("FINMIND_TOKEN", "")
    if not tok:
        return None
    q = urllib.parse.urlencode({"dataset": "TaiwanStockPrice", "data_id": code, "start_date": start})
    j = get_json("https://api.finmindtrade.com/api/v4/data?" + q, {"Authorization": "Bearer " + tok})
    rows = (j or {}).get("data")
    return {r["date"]: [r["open"], r["max"], r["min"], r["close"]] for r in rows} if rows else None


def eve_registered(mk: Market, hist: dict, ohlc) -> dict:
    """docs/evening-report.md §2：以次一交易日開盤價為基準，比較其後 5 個交易日收盤報酬與同期加權指數；流入側另記先碰停損或先漲 8%。
    第 5 日＝把次一交易日算第 1 日。同一天兩者都碰到時算停損（日線分不出先後，取不利的一種）。"""
    sides = {"long": {}, "out": {}}
    stop = {}
    for d, cur in hist.items():
        lg, ot = eve_tables(cur)
        sides["long"][d], sides["out"][d] = [x["code"] for x in lg], [x["code"] for x in ot]
        stop.update({(d, x["code"]): x["stop"] for x in lg})
    tx = ohlc("TAIEX")
    out = {}
    for k, snaps in sides.items():
        rows, first = [], {"stop": 0, "up8": 0, "none": 0}
        ev = entries(snaps)
        miss = 0
        for d, c in ev:
            if d not in mk.pos or mk.pos[d] + 5 >= len(mk.days):
                continue
            ds = mk.days[mk.pos[d] + 1:mk.pos[d] + 6]
            px = ohlc(c)
            if not px or not tx or any(x not in px or not px[x][0] for x in ds) or any(x not in tx or not tx[x][0] for x in ds):
                miss += 1
                continue
            o = px[ds[0]][0]
            rows.append((px[ds[-1]][3] / o - 1) - (tx[ds[-1]][3] / tx[ds[0]][0] - 1))
            if k == "long" and stop.get((d, c)):
                res = "none"
                for x in ds:
                    if px[x][2] <= stop[(d, c)]:
                        res = "stop"
                        break
                    if px[x][1] >= o * 1.08:
                        res = "up8"
                        break
                first[res] += 1
        s = 1 if k == "long" else -1
        out[k] = {"entries": len(ev), "n": len(rows), "missing_px": miss, "excess": rnd(mean(rows)),
                  "win": rnd(mean([float(v * s > 0) for v in rows])), **({"first": first} if k == "long" else {})}
    return out


LISTS = [   # id, 名稱, 方向主張, 到期日, 說明
    ("eve_long", "晚報：資金流入側", 1, "2027-02-03", "晚報個股表第一張"),
    ("eve_out", "晚報：資金流出側", -1, "2027-02-03", "晚報個股表第二張（減碼觀察），預期輸大盤"),
    ("pick2", "選股二：80 分以上", 1, "2027-01-23", "多空總分 ≥80 且有值項 ≥9"),
    ("ov_in", "市場總覽：流入交集", 1, "2027-01-23", "命中 2 個以上來源"),
    ("ov_out", "市場總覽：流出交集", -1, "2027-01-23", "命中 2 個以上來源，預期輸大盤"),
    ("ich_long", "易經選多空：做多", 1, "2027-01-23", "各市場、各期間做多名單合併"),
    ("ich_short", "易經選多空：做空", -1, "2027-01-23", "做空名單（含研究用）合併，預期輸大盤"),
    ("social", "社群熱門：PTT 3 篇以上", 0, "2027-01-23", "情緒分類已停用，沒有多空主張，只看會不會動"),
]


OTC_GAP = {"eve_long", "eve_out", "pick2", "ov_in", "ov_out"}      # 名單取自 postmkt 素材的才受影響；易經與社群有自己的來源


def build(root, net=True) -> dict:
    mk = Market.load(root)
    noon, eve = report_history()
    tabs = {d: eve_tables(c) for d, c in eve.items()}
    snaps = {
        "eve_long": {d: [x["code"] for x in t[0]] for d, t in tabs.items()},
        "eve_out": {d: [x["code"] for x in t[1]] for d, t in tabs.items()},
        "pick2": snaps_from(root, "postmkt/data/pick2/daily/*.json",
                            lambda j: [c for c, v in j["rows"].items() if (v.get("score") or 0) >= 80 and (v.get("n") or 0) >= 9]),
        "ov_in": snaps_from(root, "postmkt/data/overview/daily/*.json", ov_side),
        "ov_out": snaps_from(root, "postmkt/data/overview/daily/*.json", lambda j: ov_side(j["out"]) if j.get("out") else None),
        "ich_long": snaps_from(root, "taiwan-stock-iching/data/pick/*.json", iching(["long"])),
        "ich_short": snaps_from(root, "taiwan-stock-iching/data/pick/*.json", iching(["short_confirmed", "short_research"])),
        "social": snaps_from(os.path.join(ROOT, "data"), "social/*.json",
                             lambda j: None if j.get("fixture") else [c for c, v in (j.get("stocks") or {}).items() if v.get("n", 0) >= 3]),
    }
    lists = [{"id": i, "name": n, "side": s, "due": due, "note": note, **score_list(mk, snaps[i], s, i in OTC_GAP)} for i, n, s, due, note in LISTS]
    cache = {}

    def ohlc(c):
        if c not in cache:
            cache[c] = fetch_ohlc(c, min(eve)) if net and eve else None
        return cache[c]
    return {
        "schema": 1, "rule": RULE_VERSION, "data_to": mk.days[-1],
        "generated_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
        "bad_window": list(BAD), "lists": lists,
        "bias": {"evening": bias_score(mk, eve, "sec-view"), "noon": bias_score(mk, noon, "sec-bias")},
        "registered": {"evening_picks": eve_registered(mk, eve, ohlc), "pick2_ic": pick2_ic(mk, root), "pick2_track": pick2_track(root)},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "score", "latest.json"))
    ap.add_argument("--no-net", action="store_true")
    a = ap.parse_args()
    o = build(a.root, not a.no_net)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(json.dumps(o, ensure_ascii=False, indent=1) + "\n")
    for x in o["lists"]:
        print(x["name"], x["entries"], x["move"], x["d5"], x["read"])
    r = o["registered"]["evening_picks"]
    if not a.no_net and r["long"]["missing_px"]:
        print(f"::warning::晚報個股有 {r['long']['missing_px']} 檔次取不到開高低價")
    return 0


if __name__ == "__main__":
    sys.exit(main())

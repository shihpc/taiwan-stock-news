#!/usr/bin/env python3
"""每日決策卡：把當期 daily-evening.html 濃縮成手機一屏（上半市場速覽、下半決策），輸出 data/card/。

規格正本：docs/decision-card.md。本工具**只摘錄、不研判**：期指與個股逐字取自晚報，速覽數字取自既有資料檔，
「一句話」由固定句型組成。任何必要欄位抽不到就失敗、不寫檔（寧可停在前一張，也不出半張）。

用法：python tools/decision_card.py [--out data/card] [--no-net]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evening_data as ev  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
LABEL = "AI 研判，未經回測，非保證"
BIAS = {"偏多": "long", "觀望偏多": "long", "觀望": None, "觀望偏空": "short", "偏空": "short"}
HEADLINE = {"偏多": "條件到了才做多", "觀望偏多": "條件到了才小量做多", "觀望": "先不做，等方向",
            "觀望偏空": "條件到了才小量做空", "偏空": "條件到了才做空"}
MAX_NEW = 3
WEEK = "一二三四五六日"
NUM_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")


class CardError(RuntimeError):
    pass


def text(html: str) -> str:
    import html as h
    return re.sub(r"\s+", " ", h.unescape(re.sub(r"<[^>]+>", "", html))).strip()


def need(m, what: str):
    if not m:
        raise CardError(f"晚報抽不到「{what}」")
    return m


def section(html: str, sid: str) -> str:
    return need(re.search(r'<section[^>]*id="%s"[^>]*>(.*?)</section>' % sid, html, re.S), sid).group(1)


def first_clause(s: str) -> str:
    """取第一個條件：遇全形分號、句號或「，或」就截。半形逗號是千分位，不受影響。"""
    return re.split(r"；|。|，或", s, maxsplit=1)[0].strip()


def parse_side(blk: str) -> dict:
    li = {}
    for x in re.findall(r"<li>(.*?)</li>", blk, re.S):
        m = re.match(r"(夜盤|日盤|部位|目標|停損|出場期限|失效情境)(（[^）]*）)?：(.+)", text(x))
        if m:
            li[m.group(1)] = (m.group(2) or "", m.group(3).strip())
    for k in ("日盤", "目標", "停損", "失效情境"):
        if k not in li:
            raise CardError(f"期指策略缺「{k}」")
    m = need(re.search(r"(\d{1,2})/(\d{1,2})", li["日盤"][0]), "日盤日期")
    return {"next_md": (int(m.group(1)), int(m.group(2))),
            "entry": first_clause(li["日盤"][1]),
            "more_entry": bool(re.search(r"(；|，)或", li["日盤"][1])),     # 晚報另有第二種進場條件，卡片只提示、不展開
            "stop": first_clause(li["停損"][1]),
            "target": re.split(r"，|；|。", li["目標"][1], maxsplit=1)[0].strip(),
            "risk": re.split(r"；|。", re.sub(r"（今日[^）]*）", "", li["失效情境"][1]), maxsplit=1)[0].strip()}


def parse_picks(sec: str) -> list:
    """資金流入側的表（第一張 table.pos.picks）。無命中列回空清單。"""
    tbl = re.search(r'<table class="pos picks">(.*?)</table>', sec, re.S)
    if not tbl:
        return []                                   # 整節「未取得」
    out = []
    for tr in re.findall(r"<tr>(.*?)</tr>", tbl.group(1), re.S):
        td = [text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(td) != 4:
            continue
        m = need(re.match(r"(.+?)（(\d{4}[0-9A-Z]{0,2})）$", td[0]), "個股代號")
        e = need(re.search(r"進場 ([\d,.]+)–([\d,.]+)", td[2]), "進場")
        s = need(re.search(r"停損 ([\d,.]+)", td[2]), "停損")
        out.append({"code": m.group(2), "name": m.group(1), "entry": f"{e.group(1)}–{e.group(2)}", "stop": s.group(1),
                    "no_chase": "不追價" in td[2]})
    return out


def prev_longs(arch: str) -> dict | None:
    """歷史存檔最新一期的流入側 {代號:名稱}；沒有存檔回 None。"""
    m = re.search(r"<details>(.*?)</details>", arch, re.S)
    if not m:
        return None
    return {c: n for c, n in re.findall(r"<li>\s*(\d{4}[0-9A-Z]{0,2}) ([^｜<]+)｜流入側", m.group(1))}


def parse_evening(html: str) -> dict:
    cur, _, arch = html.partition('<section class="archive">')
    m = need(re.search(r"(\d{4}) 年 (\d{1,2}) 月 (\d{1,2}) 日", cur.split("</header>", 1)[0]), "刊頭日期")
    date = dt.date(*map(int, m.groups()))
    bias = text(need(re.search(r'<p class="bias">.*?<span class="tg[^"]*">(.*?)</span>', section(cur, "sec-view"), re.S), "傾向").group(1))
    if bias not in BIAS:
        raise CardError(f"傾向「{bias}」不在五個固定詞內")
    sides = re.findall(r'<div class="side">(.*?)</ul>', section(cur, "sec-plan"), re.S)
    if len(sides) != 2:
        raise CardError(f"期指策略應有兩欄，實得 {len(sides)}")
    plan = {"long": parse_side(sides[0]), "short": parse_side(sides[1])}
    mo, d = plan["long"]["next_md"]
    nxt = dt.date(date.year + (mo < date.month), mo, d)
    if not 0 < (nxt - date).days <= 14:
        raise CardError(f"下一交易日 {nxt} 與刊頭日 {date} 不合理")
    return {"date": date.isoformat(), "next_date": nxt.isoformat(), "bias": bias, "plan": plan,
            "picks_ok": '<table class="pos picks">' in section(cur, "sec-picks"),
            "longs": parse_picks(section(cur, "sec-picks")), "prev_longs": prev_longs(arch)}


# ---------- 市場速覽 ----------

def glance_line(bias: str, spot, fut) -> str:
    """固定句型，不做研判：傾向照抄晚報，其餘只描述兩個數字的方向。"""
    parts = [bias]
    if spot is not None:
        parts.append("法人現貨買賣接近持平" if abs(spot) < 20 else ("法人買超" if spot > 0 else "法人賣超"))
    if fut and fut.get("net") is not None and fut.get("chg") is not None:
        side = "空單" if fut["net"] < 0 else "多單"
        up = fut["chg"] < 0 if fut["net"] < 0 else fut["chg"] > 0
        parts.append(f"外資期貨{side}{'持平' if fut['chg'] == 0 else ('增加' if up else '減少')}")
    return "，".join(parts)


def get_json(url: str):
    try:
        with urllib.request.urlopen(url, timeout=40) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001  只印類型，不印網址（FinMind 網址含 token）
        print(f"[decision_card] 取不到（{type(e).__name__}）", file=sys.stderr)
        return None


def pick_txf(rows, date: str):
    """台指期日盤近月（當日成交量最大的單一月份契約）收盤與漲跌。"""
    c = [r for r in rows or [] if r.get("date") == date and r.get("trading_session") == "position"
         and "/" not in str(r.get("contract_date", "")) and (r.get("close") or 0) > 0]
    if not c:
        return None
    r = max(c, key=lambda x: x.get("volume") or 0)
    return {"close": r["close"], "chg": r.get("spread"), "contract": str(r.get("contract_date"))}


def fetch_txf(date: str):
    tok = os.environ.get("FINMIND_TOKEN", "")
    if not tok:
        return None
    q = urllib.parse.urlencode({"dataset": "TaiwanFuturesDaily", "data_id": "TX", "start_date": date, "end_date": date, "token": tok})
    return pick_txf((get_json("https://api.finmindtrade.com/api/v4/data?" + q) or {}).get("data"), date)


def pick_us(us) -> dict:
    out = {}
    for g in (us or {}).get("groups", []):
        for r in g.get("rows", []):
            if r.get("s") in ("^SOX", "TSM"):
                out["sox" if r["s"] == "^SOX" else "tsm"] = {"chg": r.get("chg"), "date": r.get("d")}
    return out


def build_glance(date: str, bias: str, src: dict) -> dict:
    ds = src.get("daysummary") or {}
    tse = (ds.get("index") or {}).get("tse") if ds.get("date") == date else None
    txf = src.get("txf")
    sp = ((src.get("evening") or {}).get("inst_spot") or {}).get("tse")
    f = (src.get("evening") or {}).get("futures") or {}
    fut = {"net": (f.get("cur") or {}).get("foreign_tx"), "chg": (f.get("chg") or {}).get("foreign_tx")}
    return {
        "taiex": {"close": tse["val"], "chg": tse["chgP"], "pct": tse["chg"]} if tse else None,
        "txf": {**txf, "basis": round(txf["close"] - tse["val"], 1) if tse else None} if txf else None,
        "inst": {"total": sp["total"], "foreign": sp["foreign"]} if sp else None,
        "foreign_fut": fut if fut["net"] is not None else None,
        "us": pick_us(src.get("us")),
        "line": glance_line(bias, sp["total"] if sp else None, fut),
    }


# ---------- 組卡 ----------

def plan_key(side, p) -> list:
    """判斷「計畫有沒有變」：方向＋進場、停損、目標裡的價位。文字換句話說不算變。"""
    return [side] + [NUM_RE.findall(p[k]) for k in ("entry", "stop", "target")] if side else [None]


def build_card(e: dict, prev_card: dict | None, glance: dict, now: str) -> dict:
    side = BIAS[e["bias"]]
    p = e["plan"][side] if side else None
    codes = {x["code"]: x["name"] for x in e["longs"]}
    prev = e["prev_longs"]
    new = [x for x in e["longs"] if prev is not None and x["code"] not in prev]
    key = plan_key(side, p)
    # 前一張必須就是上一期：以個股存檔對得上來認，避免中間漏一期還說「和昨天相同」
    same_prev = bool(prev_card and prev_card["date"] < e["date"] and prev_card.get("next_date") == e["date"])
    plan_same = same_prev and prev_card.get("plan_key") == key
    return {
        "schema": 1, "date": e["date"], "next_date": e["next_date"], "generated_at": now, "label": LABEL, "bias": e["bias"],
        "glance": glance,
        "action": not (plan_same and e["picks_ok"] and prev is not None and not new),
        "plan_same": plan_same,
        "futures": {"side": side, "headline": HEADLINE[e["bias"]],
                    **({k: p[k] for k in ("entry", "more_entry", "stop", "target")} if p else {})},
        "plan_key": key,
        "stocks": {"ok": e["picks_ok"] and prev is not None, "new": new[:MAX_NEW], "new_total": len(new),
                   "same": sum(1 for c in codes if prev and c in prev),
                   "gone": [{"code": c, "name": n} for c, n in (prev or {}).items() if c not in codes] if e["picks_ok"] else []},
        # 觀望日沒有期指部位，改列多方的失效情境：個股名單全是做多，那才是會傷到部位的事
        "risk": e["plan"][side or "long"]["risk"],
    }


def weekday(iso: str) -> str:
    return WEEK[dt.date.fromisoformat(iso).weekday()]


def load_prev(out_dir: str, date: str):
    if not os.path.isdir(out_dir):
        return None
    ds = sorted(f[:-5] for f in os.listdir(out_dir) if re.fullmatch(r"\d{4}-\d\d-\d\d\.json", f) and f[:-5] < date)
    if not ds:
        return None
    with open(os.path.join(out_dir, ds[-1] + ".json"), encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", default=os.path.join(ROOT, "daily-evening.html"))
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "card"))
    ap.add_argument("--no-net", action="store_true", help="不抓速覽資料（只驗抽取）")
    a = ap.parse_args()
    with open(a.html, encoding="utf-8") as f:
        e = parse_evening(f.read())
    src = {}
    if not a.no_net:
        v2 = ev.RAW + "/taiwan-flow-live-v2/main/data/"
        src = {"evening": ev.build(e["date"]), "daysummary": get_json(v2 + "daysummary/latest.json"),
               "us": get_json(v2 + "us.json"), "txf": fetch_txf(e["date"])}
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
    card = build_card(e, load_prev(a.out, e["date"]), build_glance(e["date"], e["bias"], src), now)
    os.makedirs(a.out, exist_ok=True)
    s = json.dumps(card, ensure_ascii=False, indent=1) + "\n"
    for name in (e["date"] + ".json", "latest.json"):
        with open(os.path.join(a.out, name), "w", encoding="utf-8") as f:
            f.write(s)
    g = card["glance"]
    miss = [k for k in ("taiex", "txf", "inst", "foreign_fut") if not g[k]]
    print(f"決策卡 {card['date']} → {card['next_date']}（週{weekday(card['next_date'])}），{card['bias']}，"
          f"新進 {card['stocks']['new_total']}，動作 {card['action']}，速覽缺 {miss or '無'}")
    if miss and not a.no_net:
        print("::warning::決策卡速覽缺欄：" + "、".join(miss))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CardError as err:
        print(f"::error::決策卡沒有更新：{err}")
        sys.exit(1)

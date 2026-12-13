"""build-news.yml 決定本班要跑全量、增量還是跳過（2026-12-13）。

背景：備援 cron（台北 21:37）實測常延遲 8～16 小時，隔天中午才跑，還是 --full 全窗重抓
（~1050 次 FinMind 請求），剛好落在盤中、與 Worker 每分鐘的 frame 班搶同一份額度；
而那時 Worker 每小時的 dispatch 早就把 news.json 更新好了，這班純屬多餘。

規則：
  schedule（備援 cron）：
    news.json 的 generated_at 在 FRESH_HOURS 小時內 → skip（Worker 活著，用不到備援）
    台北 0～6 點（Worker 夜間停班）且 generated_at 在前一天 21:00 之後 → skip
      （Worker 當晚有跑；此時重抓會把 generated_at 滾成隔日、覆蓋當晚資料，即 CLAUDE.md 約定 1 的事故）
    否則（Worker 掛了、或讀不到檔）→ full（原本的備援行為）
  workflow_dispatch：
    手動給 full=true → full
    台北 22～23 點 → full（Worker 22:07 是當天最後一班，改由它做每日 --full 自我校正；
      原本這件事靠 21:37 備援 cron，但它延遲到隔天才跑、時間不定）
    其他 → incr
  任何讀檔／解析錯誤：schedule 走 full、dispatch 走 incr（和改版前的行為相同）。

已知缺口（2026-12-13 覆驗記下，暫不處理）：Worker 22:07 那班若失敗或被取消、而 21:07 有成功，
當天就沒有 --full（備援 cron 會因 news.json 新鮮而跳過），增量快取的沾黏錯誤會多留一天，隔晚 22:07 照常沖掉。

CLI：EVENT=<github.event_name> FULL=<inputs.full> python tools/news_mode.py [news.json]
  印 full／incr／skip 其中之一，rc 恆為 0。NOW（ISO，測試用）可覆寫現在時間。
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

TAIPEI = timezone(timedelta(hours=8))
FRESH_HOURS = 3
FULL_DISPATCH_HOURS = (22, 23)
NIGHT_END_HOUR = 7   # Worker 06:07 起才 dispatch


def decide(event, full_input, now, generated_at):
    now_tp = now.astimezone(TAIPEI)
    if event == "schedule":
        try:
            gen = datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
            if gen.tzinfo is None:
                gen = gen.replace(tzinfo=TAIPEI)
            age = now - gen
            if timedelta(0) <= age <= timedelta(hours=FRESH_HOURS):
                return "skip"
            if now_tp.hour < NIGHT_END_HOUR and age >= timedelta(0):
                evening = (now_tp - timedelta(days=1)).replace(hour=21, minute=0, second=0, microsecond=0)
                if gen >= evening:
                    return "skip"
        except Exception:
            pass
        return "full"
    if str(full_input).lower() == "true":
        return "full"
    if now_tp.hour in FULL_DISPATCH_HOURS:
        return "full"
    return "incr"


def main(argv):
    path = argv[1] if len(argv) > 1 else "news.json"
    event = os.environ.get("EVENT", "")
    full_input = os.environ.get("FULL", "")
    try:
        now = datetime.fromisoformat(os.environ["NOW"]) if os.environ.get("NOW") else datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=TAIPEI)
    except Exception:
        now = datetime.now(timezone.utc)
    gen = None
    try:
        with open(path, encoding="utf-8") as f:
            gen = json.load(f).get("generated_at")
    except Exception:
        gen = None
    print(decide(event, full_input, now, gen))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

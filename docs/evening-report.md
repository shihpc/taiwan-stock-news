# 每日晚報（daily-evening.html）規格、驗收條件與裁定

> 建立：2026-12-07。產製物 `daily-evening.html` 由雲端排程 session 於每個交易日台北 18:00 產製，
> 站內「每日晚報」tab 以 iframe 載入（`index.html` 的 `#eveningFrame`）。

## 1. 目的與讀者

提供期指（台指期）多空方向參考：滾動列出未來兩週會影響大盤指數的事件，逐一研判偏多／偏空／中性，
並給出隔日的多單與空單策略；同頁揭露當日三大法人進出。

## 2. 鐵律 8 裁定登錄

- **裁定**：使用者 2026-12-07 裁定「標示後先上線」。事件前押多空方向、進場價位與部位建議**無回測依據**。
- **畫面標示**：刊頭逐字顯示「AI 研判，未經回測，非保證」，驗證結論出來前（或使用者另行裁定前）不得拿掉。
- **事後驗證到期日**：**2027-02-01**（8 週）。到期未驗須提請使用者裁定延期或下架。
- **驗證方法（預先登錄）**：以各期存檔的「傾向」欄對照事件後第一個交易日加權指數漲跌，計算偏多／偏空標示的命中率，
  並與「一律不押方向」比較；樣本以到期日前所有已發生事件為準，事後不得更換判準。
- **標籤對應（2026-12-07 寫定，產製時只能用下列用語）**：
  - 事件傾向：**多方**＝「偏多」「小偏多」；**空方**＝「偏空」「小偏空」「中性偏空」；
    **不計入命中率**＝「中性」「波動大」。
  - 整體傾向：**多方**＝「偏多」「觀望偏多」；**空方**＝「偏空」「觀望偏空」；**不計入**＝「觀望」。
    整體傾向對照的是下一個交易日加權指數漲跌。
  - 同一事件在多期重複出現時，以事件發生前最後一期的標示為準，只計一次。

## 3. 版式（section id 不可改名）

| 順序 | id | 內容 | 硬規範 |
|---|---|---|---|
| 1 | （刊頭） | 日期、期數、截至時間、固定標示 | 標示逐字 |
| 2 | `sec-today` | 今日盤勢 `table.pos` | 數字附資料日與來源 |
| 3 | `sec-inst` | 三大法人現貨買賣超（億元）＋期貨淨未平倉（口） | 每表標資料日；與前一交易日並列 |
| 4 | `sec-bias` | 整體傾向：偏多／觀望偏多／觀望／觀望偏空／偏空五擇一（`p.bias` 內的 `.tg`）＋依據 | 一句依據 |
| 5 | `sec-plan` | 明日策略 `.plan`，**「多單」「空單」兩欄都要有** | 各列條件／部位／目標／停損／出場期限／失效情境 |
| 6 | `sec-cal` | 未來兩週事件：時間（台灣）｜事件｜傾向｜備註 | 滾動 14 天，過期刪除，附來源；傾向用語限 §2 |
| 7 | `sec-play` | 事件後劇本 | 每項寫明「結果 → 動作」 |
| 8 | `sec-risk` | 風險提醒＋免責 | 免責含驗證到期日 |
| 9 | `section.archive` | 歷史存檔 | 只留最近 7 期 |

- 當期正文（歷史存檔前）≤3,500 漢字。
- `</body>` 前的 postMessage 自動高度 script 必須原樣保留，訊息契約 `{t:"evening-h", h:<數字>}`。
- 多空研判兩邊都要評估，不得只列利空；傾向標籤用 `.tg.long`／`.tg.short`／`.tg.neu`。

## 4. 資料來源

| 項目 | 來源 | 口徑 |
|---|---|---|
| 三大法人現貨 | `taiwan-flows` `data/totals.json`（`rows[日期].tse｜otc` 的 `f_net_k`／`t_net_k`／`d_net_k`） | 千元 ÷ 100,000＝億元 |
| 期貨淨未平倉 | `taiwan-flows` `data/futures/<YYYYMMDD>.json` | `long_open_interest_balance_volume − short_open_interest_balance_volume`；TX 為台指期，MTX＋TMF 合併列「小台＋微台」 |
| 收盤與廣度 | `taiwan-flow-live-v2` `data/daysummary/latest.json` | 收盤定格檔 |
| 休市日 | `taiwan-flow-live-v2` `data/twse_holidays.json` | 讀不到時只排週末 |
| 事件與新聞 | WebSearch／WebFetch | 標一手／二手，時間換算台灣時間 |

**資料到位閘門**：`totals.json` 的最後一個日期必須等於台北今天，否則每 5 分鐘重查、最多等 40 分鐘；
仍未到位則法人節標「未取得（taiwan-flows 尚未更新）」並照常產製其餘內容，**不得以估計值或新聞數字冒充**
（新聞數字可列為「二手」並註明）。

## 5. 驗收條件（2026-12-07 動工前寫定）

目標專案：`shihpc/taiwan-stock-news`（本 repo）。風險分級：**高風險**（排程＋影響投資判讀），
由 fresh-context subagent 驗收，PR 由使用者合併。應達階段：⑤已實證（首次排程實跑核對）。

1. `daily-evening.html` 存在，含第 3 節所有 section id、固定標示、多單與空單兩欄、postMessage script。
2. 三大法人數字與 `totals.json`／`futures/<日期>.json` 逐格重算相符，資料日標示正確。
3. `index.html` 出現「每日晚報」tab；`#tab=evening` 可深連結；晚報 iframe 高度隨內容調整；
   晨報 tab 行為不變。
4. 手機寬度 375／390 與桌面 1280 下，站台頁面無頁面級水平捲軸，晚報主要資訊一眼可見。
5. `python -m pytest tests/ -q` 與 `python tests/test_incremental.py` 全綠；新增 `tests/test_daily_evening.py` 守門。
6. 既有 6 個 tab 逐一點擊 console 零 error。
7. 排程：每週一至五台北 18:00 觸發；休市日 no-op；失敗不覆蓋前一期。

## 6. 排程產製流程（摘要，正本在排程 prompt）

1. 閘門：台北今天是否為交易日（週末或 `twse_holidays.json` 的 `closed`）→ 否則 no-op。
2. `git fetch` ＋ rebase，讀現行 `daily-evening.html` 取得期數與上一期內容。
3. 資料到位閘門（第 4 節）→ 取法人與期貨資料。
4. 研究：當日盤勢、未來 14 天事件、各事件市場預期。
5. 組稿：沿用現行檔案的 HTML 與 CSS，只替換內容；上一期濃縮進歷史存檔。
6. 跑 `python -m pytest tests/test_daily_evening.py -q`，綠了才 commit、rebase、push main。
   **只准改 `daily-evening.html`**。
7. 打線上頁面確認含本期日期。

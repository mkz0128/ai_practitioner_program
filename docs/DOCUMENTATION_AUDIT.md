# 文件與程式一致性驗收紀錄

驗收日期：2026-08-24

## 1. 本次對照範圍

文件：

- 根目錄 `README.md`
- `docs/API_CONTRACT.md`
- `docs/FRONTEND_ACCEPTANCE_TESTS.md`
- `backend/README.md`
- `data/exports/data_generation_rules.md`
- `data/exports/data_dictionary.csv`
- `.env.example`

程式：

- FastAPI 路由、SSE 與 CORS：`backend/app/main.py`
- Agent、工具、回應與追問：`backend/app/agent.py`
- Pydantic schema：`backend/app/schemas.py`
- 格式政策：`backend/app/response_policy.py`
- AI 輸入與 SQL Guardrails：`backend/app/input_guardrail.py`、`backend/app/guardrails.py`
- 方案、身分、狀態：`backend/app/plans.py`、`backend/app/auth.py`、`backend/app/state.py`
- 首頁、清單、詳細頁：`backend/app/market_api.py`
- Skills：`backend/app/skills/registry.py`
- React API adapter 與 renderers：`frontend/src/api.js`、`ResearchPage.jsx`、`ResponseBlocks.jsx`
- 資料產生、參考表與文件產生腳本：`scripts/*.py`
- Docker、環境變數、後端與前端測試。

## 2. 發現並修正的差異

| 差異 | 原狀況 | 修正後 |
|---|---|---|
| 文字回覆位置 | 文件容易讓人以為文字也是 block | 明確定義文字只在 `answer`；block 只有 table、chart、image、kpi |
| 回傳形式數量 | 沒有完整列出五種內容與混合規則 | README、API 契約、驗收題都列出五種內容、預設選擇、兩種上限與非會員 fallback |
| `metadata.presentation.text` | chart/image 有 `answer` 時可能仍為 false | 程式改為依最終 `answer` 是否存在設定，並新增測試 |
| SSE 與非串流 JSON | SSE 會省略值為 null 的欄位 | SSE `result` 改成保留 null 欄，與非串流使用相同完整 schema |
| 圖表類型 | schema 允許前端沒有真正實作的 scatter/table | 公開與 Agent schema 都固定為前端實作的 bar、line |
| 明確文字組合 | Agent 可選 text+table，但後端仍把 answer 清空 | 明確包含 text 時允許一句結論；table/KPI 未要求文字時仍不重複 |
| API 範例 | 欄位不完整，且文字、表格範例互相矛盾 | 補上 request、top-level response、五種 renderer、metadata、error、SSE、LotItem 與所有公開端點 |
| 作者規則 | 文件列出實際程式沒有使用的「題、臨、寫、作、製」等標記 | 作者標記改由資料產生程式常數輸出，文件與解析 Regex 共用同一清單 |
| 資料生成細節 | 缺少實際抽樣條件、價格參數、公司、匯率與解析比例 | 補齊固定抽樣、類別參數、價格區間、15 家公司、900 場、匯率沿用、51 個別名與作者解析比例 |
| 模式差異 | 容易把 Mock 當成正式 Agent 證明 | 明確標示 Mock 只有確定性離線測試，OpenAI 才是語意 Agent 與 AI Guardrail |
| 會員與產品範圍 | 文件未完整說明 developer、靜態方案頁與鎖定區 | 補上三方案、判定順序、Demo token、未實作付款／管理員／related lots |
| 環境變數 | `.env.example` 少於程式實際常用設定 | 補上 SQL timeout、系統筆數、SQL 長度與 CORS origins |

## 3. 自動驗收結果

| 驗收 | 結果 |
|---|---|
| Python 語法編譯 | 通過 |
| 後端本機單元測試 | 30/30 通過 |
| 後端 Docker 單元測試 | 30/30 通過 |
| 前端 Node 單元測試 | 3/3 通過 |
| React production build | 通過 |
| Docker image build／服務重建 | 通過 |
| `git diff --check` | 通過，無空白錯誤 |
| Markdown 相對連結檢查 | 全部可解析 |
| Schema／renderer／plans／skills／文件數值一致性檢查 | 通過 |
| 主表 validation CSV | 17/17 通過 |
| 參考表 validation CSV | 13/13 通過 |

## 4. Docker 與實際 API 驗收

服務網址：<http://127.0.0.1:8000/ui/>

固定 API：

- `/health`：`status=ok`、`mode=openai`、5 張表。
- `/api/home`：15,000 拍品、12,000 成交、8 筆最近成交、8 筆高價成交、5 類摘要。
- `/api/me`：本機設定回 `developer`，每日額度為 null。

真實 OpenAI Agent 問答：

| 題目 | 實際結果 |
|---|---|
| `2020–2025 每年的成交率趨勢，哪一年最好？` | `answer` 存在、只有 chart block；presentation 的 text/chart 均 true |
| `2021 年的成交率是多少？` | `answer=null`、只有 KPI block、值 81.24%、presentation.kpi=true |

## 5. 資料庫事實複核

- `auction_lots` 15,000；`lot_id` 15,000 個唯一值。
- `event_id + lot_number` 重複數為 0。
- `auction_events` 900、`auction_houses` 15、`exchange_rates` 13,152、`name_aliases` 51。
- 拍賣日涵蓋 2020-03-01 至 2025-12-28，年份涵蓋 2020–2025。
- 作者歸屬：僅有年代 7,100（47.33%）、資料不詳 4,598（30.65%）、已解析作者 2,840（18.93%）、需要確認 462（3.08%）。

## 6. 已明確記錄、不是文件錯誤的現有限制

- 拍賣交易欄位是模擬資料。
- 方案頁沒有正式付款／登入，管理員尚未建立。
- 詳細頁 `related_lots` 目前為空，鎖定洞察區為 UI 原型。
- 首頁沒有行為資料，因此不宣稱「最受歡迎」。
- 前端表格與圖表目前最多顯示前 20 列／點；API 可依方案回更多資料。
- Docker 是正式交付與驗收環境；本機散裝依賴不是主要交付方式。

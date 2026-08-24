# AI 藝術品拍賣資料查詢 Agent

## 1. 專案定位

這是一個可對話、可追問的藝術品拍賣資料研究系統。使用者以繁體中文詢問成交率、年度趨勢、作者表現、拍品排名或圖片，後端 Agent 會讀取資料字典、載入需要的 Skills、產生一個唯讀 SQL、通過安全檢查後查詢 DuckDB，最後以固定 JSON 契約交給 React 前端顯示。

本專案不是固定題庫，也不是把模型產生的 Markdown 直接丟給前端。正式 `openai` 模式的核心流程是：

```text
自然語言與對話上下文 → AI 範圍 Guardrail → Agent 規劃與 Skill 工具呼叫
→ 單一唯讀 SQL → SQL Guardrail → DuckDB → 結構化 JSON → 前端 renderer
```

目前可直接交付的內容包括：

- React Chatbot、首頁、拍品瀏覽頁、拍品詳細頁與方案展示頁。
- FastAPI 問答、首頁、清單、詳細頁、身分與資料字典 API。
- OpenAI Agents SDK 正式模式，以及不需 API Key 的離線 Mock 模式。
- 五張 DuckDB 資料表、CSV 匯出、完整資料字典與可重現的資料產生腳本。
- 非會員、會員與本機開發者三種後端權限政策。
- AI 輸入 Guardrail、SQL AST／白名單 Guardrail、逾時與 SSE 中止機制。

> 重要揭露：故宮 Open Data 提供品名、類別、年代、尺寸與圖片等收藏品脈絡；拍賣公司、場次、日期、Lot 編號、估價、成交價、幣別與成交狀態是本專案為 Demo 建立的模擬欄位，不代表真實拍賣成交紀錄、行情或投資建議。

## 2. 真實資料與模擬資料的邊界

### 真實來源欄位

- [故宮 Open Data](https://digitalarchive.npm.gov.tw/opendata/)：中文品名、來源類別、年代、尺寸與圖片網址。
- [香港金融管理局公開資料](https://api.hkma.gov.hk/public/market-data-and-statistics/)：歷史匯率來源資料。

### 模擬拍賣欄位

- 拍賣公司、場次、日期、地區與 Lot 編號。
- 最低估價、最高估價、成交價、幣別與成交狀態。

### 固定資料規格

| 項目 | 實際規格 |
|---|---|
| 資料期間 | 2020–2025；實際拍賣日期為每年春季／秋季週末 |
| 總筆數 | 15,000 |
| 年度分布 | 每年 2,500 筆 |
| 類別分布 | 陶瓷器、銅器、玉器、繪畫、法書，各 3,000 筆 |
| 成交狀態 | 全資料集成交 12,000（80%）、流拍 2,550（17%）、撤拍 450（3%） |
| 幣別 | `RMB` |
| 日期 | 只使用星期六、星期日 |
| 拍賣公司 | 15 家 |
| 拍賣場次 | 900 場 |
| 亂數種子 | `20200812` |

完整細分類、作者解析、價格、場次與唯一值規則請見 [`data/exports/data_generation_rules.md`](data/exports/data_generation_rules.md)。

## 3. 系統架構與一次問答的實際流程

```mermaid
flowchart LR
    U[使用者] --> UI[React /ui/research]
    UI -->|SSE POST /api/chat| API[FastAPI]
    API --> AUTH[後端身分與方案]
    AUTH --> IG[AI 輸入 Guardrail]
    IG --> AG[OpenAI Agents SDK]
    AG --> SK[load_analysis_skill]
    AG --> DICT[get_dataset_catalog]
    AG --> SQL[execute_readonly_sql]
    SQL --> SG[SQLGlot + 唯讀白名單]
    SG --> DB[(DuckDB 5 tables)]
    DB --> RP[回傳政策與方案上限]
    RP --> JSON[answer + blocks + metadata]
    JSON --> UI
```

一次正式問答依序執行：

1. 後端依 `Authorization`、`X-Anonymous-Id` 與環境設定解析方案。
2. 讀取該 `conversation_id` 可用的最近對話。
3. 獨立 AI Guardrail 以結構化輸出判斷問題範圍；不以關鍵字或 Regex 對自然語言分流。
4. 通過範圍檢查後才扣除一次當日額度。
5. 主 Agent 讀取資料字典並依語意載入 Skills。
6. Agent 只可透過工具送出一個成功的 `SELECT`／`WITH` 查詢。
7. SQL 經長度、單一語句、唯讀、AST、資料表白名單、方案與筆數限制後才執行。
8. Agent 回傳結構化 `presentation`；後端再套用會員上限與 fallback。
9. 後端建立固定的 `answer`、`blocks`、`metadata`、來源與揭露文字。
10. 前端只依契約顯示，不需解析 Markdown 表格或模型自訂圖表格式。

AI Guardrail 與主 Agent 共用整體逾時，預設最多 30 秒。前端關閉 SSE 或按「停止」時，後端會取消同一個 Agent task。

## 4. Agent、Skills 與 Guardrails

### 主 Agent 可使用的工具

- `load_analysis_skill`：依當下任務載入一個 Skill 的完整指示。
- `get_dataset_catalog`：取得五張表的欄位、型別、合法值、NULL 與關聯規則。
- `execute_readonly_sql`：執行一個通過 Guardrail 的唯讀 DuckDB SQL。

### 六個 Skills

| Skill id | 公開名稱 | 用途 |
|---|---|---|
| `analysis-intake` | 分析問題接收 | 整理指標、維度、篩選、時間、名次、數量與輸出需求 |
| `dataset-scan` | 資料集檢查 | 檢查粒度、完整性、來源、期間與資料問題 |
| `query-crafting` | 查詢規劃 | 依資料字典產生一個安全唯讀 SQL |
| `analysis-qa` | 分析檢閱 | 檢查分母、NULL、狀態、排序、樣本與揭露 |
| `visual-storytelling` | 視覺敘事 | 選擇文字、KPI、表格、圖表或圖片 |
| `dashboard-prototype` | 儀表板回傳 | 整理為前端可直接渲染的固定 JSON |

`query-crafting` 是查詢前必要 Skill，`analysis-qa` 是回答前必要 Skill；未實際呼叫 `load_analysis_skill` 不算啟用。Skill 不是前端硬編的題型，也不是預先寫好的 SQL 答案。

### 兩層 Guardrail

自然語言安全層：

- 正式模式由獨立模型做 `ALLOWED`、`OUT_OF_SCOPE`、`NEED_CLARIFICATION`、`PROMPT_INJECTION`、`META_OUT_OF_SCOPE`、`READ_ONLY_REQUEST` 結構化分類。
- 會讀取最近對話，因此能理解「第二名圖片」等追問。
- 不使用關鍵字或 Regex 對使用者題目做題型路由。

SQL 安全層：

- 只允許單一 `SELECT`／`WITH`。
- 使用 SQLGlot AST、禁用操作清單與資料表白名單。
- 禁止資料修改、外部檔案、外部網路與 DuckDB 擴充載入。
- DuckDB 以 read-only 模式開啟，並限制 SQL 長度、查詢時間及回傳筆數。

SQL 層會使用確定性的字串檢查與 AST；這和「不以 Regex 理解自然語言問題」是兩件不同的事。

### OpenAI 模式與 Mock 模式

| 模式 | 用途 | 語意 Agent | AI 輸入 Guardrail | 是否需 API Key |
|---|---|---:|---:|---:|
| `openai` | 正式 Demo 與驗收 | 是 | 是 | 是 |
| `mock` | 離線介面、資料與 API 冒煙測試 | 否，採確定性測試路由 | 否 | 否 |

Mock 模式不能用來證明 Agent 的語意理解或 AI Guardrail，只能確認服務、資料庫、前端 renderer 與固定 API 結構能運作。

## 5. 資料庫

資料庫檔案為 `data/auction_demo.duckdb`。目前五張表及實際筆數如下：

| 資料表 | 筆數 | 用途 |
|---|---:|---|
| `auction_lots` | 15,000 | 年鑑式拍品與模擬交易主表 |
| `auction_events` | 900 | 場次、日期、地區、公司與類別 |
| `auction_houses` | 15 | 標準拍賣公司主檔 |
| `exchange_rates` | 13,152 | 2020–2025 每日 6 幣別兌 RMB |
| `name_aliases` | 51 | 拍賣公司中英文／不同寫法對應 |

### 唯一值

- `lot_number` 只保證在同一場次內唯一，不能單獨當全域鍵。
- 業務唯一鍵是 `event_id + lot_number`。
- `lot_id` 是由上述業務鍵計算出的穩定全域識別值，格式為 `LOT-` 加 12 碼十六進位字元。
- `lot_id` 用於聊天結果、圖片、首頁卡片、詳細頁與 API 路由；它不是 API Key。
- 年鑑式畫面可隱藏內部分析欄，但後端與前端路由仍保留 `lot_id`。

### 資料文件

- [`data/exports/data_dictionary.csv`](data/exports/data_dictionary.csv)：五張表的完整 schema、NULL、鍵、關聯與合法值。
- [`data/exports/data_generation_rules.md`](data/exports/data_generation_rules.md)：資料來源、細分類、作者／年代、價格與場次規則。
- `data/exports/validation_summary.csv`：主表機器可判讀檢查。
- `data/exports/reference_tables_validation.csv`：其他四張表及跨表關聯檢查。
- `data/exports/category_summary.csv`、`year_summary.csv`、`attribution_status_summary.csv`：獨立統計摘要。

## 6. 前端真正會收到的五種顯示內容

聊天回應的顯示內容共有五種，但只有四種是 `blocks[].type`：

| 顯示內容 | JSON 位置 | 前端處理 |
|---|---|---|
| 文字 | `answer` | 顯示一段精簡文字；不是 `text` block |
| 表格 | `blocks[].type = "table"` | 依 columns 與 rows 畫表格 |
| 圖表 | `blocks[].type = "chart"` | 目前支援長條圖與折線圖 |
| 圖片 | `blocks[].type = "image"` | 依 items 顯示拍品圖片與詳細頁連結 |
| KPI | `blocks[].type = "kpi"` | 顯示單一指標卡 |

預設規則：

- 一般說明：文字。
- 單一指標：KPI，`answer=null`。
- 排名／逐筆清單：表格，`answer=null`。
- 趨勢／類別比較：一句文字結論＋圖表。
- 圖片：一句文字結論＋圖片。
- 只有使用者明確要求兩種結構化格式時，才可同時回兩種 block；上限為兩種。
- 非會員不能收圖表；Agent 選到圖表時，後端會改成表格。
- `metadata.presentation` 會以布林值指出最終實際存在的文字、表格、圖表、圖片與 KPI。

因此前端不可把 `blocks` 當成全部內容：必須先處理 `error`，再處理 `answer`，接著依序渲染 `blocks`。完整 JSON 欄位與每種 block schema 請見 [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md)。

## 7. 公開頁面與 API

### UI 路由

| 頁面 | 路由 | 資料來源 |
|---|---|---|
| 首頁 | `/ui/` | `GET /api/home` |
| 拍品瀏覽 | `/ui/browse` | `GET /api/lots` |
| AI 研究對話 | `/ui/research` | SSE `POST /api/chat` |
| 拍品詳細 | `/ui/lots/{lot_id}` | `GET /api/lots/{lot_id}` |
| 方案展示 | `/ui/subscribe` | 目前為靜態 Demo UI |

### 穩定公開端點

| 方法 | 端點 | 用途 |
|---|---|---|
| `POST` | `/api/chat` | 自然語言問答；支援 JSON 與 SSE |
| `GET` | `/api/home` | 首頁市場摘要、最近成交、高價成交、分類摘要 |
| `GET` | `/api/lots` | 只列成交拍品，可依類別、排序與分頁 |
| `GET` | `/api/lots/{lot_id}` | 單件拍品完整資料與頁面路由 |
| `GET` | `/api/me` | 後端判定的方案、額度與權限 |
| `GET` | `/api/catalog` | 安全資料字典摘要 |
| `GET` | `/api/skills` | Skills 公開名稱、用途與輸出，不含內部全文 |
| `GET` | `/health` | 服務模式、資料庫與表數量 |

`GET /api/models` 與 `POST /api/model` 只供內部開發測試，不是前端穩定契約，也不是會員功能。未設定 `AUCTION_ALLOWED_MODELS` 時，只允許目前設定的模型。

### `/api/chat` 最小請求

```json
{
  "message": "2020–2025 每年的成交率趨勢，哪一年最好？",
  "conversation_id": null,
  "mode": "normal",
  "stream": true
}
```

前端目前固定使用 SSE。事件順序是 `message_start` → 多個 `trace` → `result` → `done`；`result` 的 JSON 與非串流回應使用同一份 schema。

## 8. 會員與非會員

方案由後端強制執行，前端不能自行升級權限。

| 權限 | 非會員 `guest` | 會員 `member` | 本機開發者 `developer` |
|---|---:|---:|---:|
| 每日問答 | 5 | 100 | 不限 |
| 單次最多資料列 | 10 | 100 | 500 |
| 圖表 | 否，改回表格 | 是 | 是 |
| 圖片 | 最多 1 張 | 最多 20 張 | 最多 20 張 |
| 跨表分析 | 否 | 是 | 是 |
| 對話上下文 | 4 則 | 20 則 | 50 則 |

身分判定順序：

1. `AUCTION_DEV_UNLIMITED=true`：所有請求視為本機開發者。
2. `Authorization: Bearer <DEMO_MEMBER_TOKEN>` 相符：會員。
3. 其他請求：非會員，使用 `X-Anonymous-Id` 維持同一裝置的額度。

目前只有 Demo token，尚未實作正式註冊、登入、付款或管理員。方案展示頁與詳細頁的鎖定洞察區也是產品原型，不代表已完成付款或真實會員資料服務。

## 9. Docker 啟動

### 需求

- Docker Desktop。
- Windows 需啟用 WSL 2 與硬體虛擬化。
- 不需在主機額外安裝 Python、DuckDB 或 Node.js。

### 下載與設定

```powershell
git clone https://github.com/mkz0128/ai_practitioner_program.git
cd ai_practitioner_program
Copy-Item .env.example .env
```

正式 Agent 模式的 `.env`：

```env
AUCTION_AGENT_MODE=openai
OPENAI_MODEL=gpt-5.5
OPENAI_GUARDRAIL_MODEL=gpt-5.5
OPENAI_API_KEY=your-api-key
DEMO_MEMBER_TOKEN=replace-with-a-random-member-token
AUCTION_DEV_UNLIMITED=true
AUCTION_AGENT_TIMEOUT=30
AUCTION_GUARDRAIL_TIMEOUT=8
```

`.env` 只放在本機，不可提交 GitHub。OpenAI API Key 只由後端讀取，前端程式與瀏覽器回應都不會取得它。程式仍保留舊的本機 `key.txt` fallback，但新環境一律建議使用 `.env`。

若只做離線介面與 API 冒煙測試：

```env
AUCTION_AGENT_MODE=mock
```

### 啟動、查看與停止

```powershell
docker compose up --build -d
docker compose ps
docker compose logs -f auction-agent
```

- 網站：<http://127.0.0.1:8000/ui/>
- Swagger：<http://127.0.0.1:8000/docs>
- 健康檢查：<http://127.0.0.1:8000/health>

```powershell
docker compose down
```

對話紀錄與每日使用量存在 Docker volume `auction-agent-state`，不會寫回 GitHub 專案。`docker compose down` 不會刪除該 volume；只有明確使用 `docker compose down -v` 才會刪除。

### 主要環境變數

| 變數 | 預設 | 用途 |
|---|---|---|
| `AUCTION_AGENT_MODE` | `openai` | `openai` 或 `mock` |
| `OPENAI_MODEL` | `gpt-5.5` | 主 Agent model id |
| `OPENAI_GUARDRAIL_MODEL` | 同主模型 | 輸入 Guardrail model id |
| `OPENAI_API_KEY` | 無 | 僅後端使用的 API Key |
| `DEMO_MEMBER_TOKEN` | 無 | Demo 會員 Bearer token |
| `AUCTION_DEV_UNLIMITED` | `false` | 本機無限額度與完整功能；正式部署須為 false |
| `AUCTION_AGENT_TIMEOUT` | `30` | AI Guardrail＋主 Agent 總秒數 |
| `AUCTION_GUARDRAIL_TIMEOUT` | `8` | 輸入 Guardrail 最多秒數 |
| `AUCTION_QUERY_TIMEOUT` | `5` | 單次 DuckDB 查詢秒數 |
| `AUCTION_MAX_ROWS` | `500` | 系統級結果上限，方案上限另行套用 |
| `AUCTION_MAX_SQL_LENGTH` | `20000` | SQL 最大字元數 |
| `AUCTION_ALLOWED_ORIGINS` | localhost 3000/5173 | 正式模式 CORS allowlist |
| `AUCTION_ALLOWED_MODELS` | 目前模型 | 內部模型切換 allowlist |

## 10. 驗證與測試

### 後端自動測試

服務啟動後可直接在容器內執行：

```powershell
docker compose exec -T auction-agent python -m unittest discover -s /app/backend/tests -p "test_*.py"
```

測試涵蓋資料字典、SQL Guardrail、方案政策、Mock Agent、五種呈現、中文欄位、拍品路由、首頁／清單／詳細頁、AI Guardrail、逾時、SSE 中止與固定 JSON 契約。

### 前端測試與建置

若主機有 Node.js：

```powershell
Set-Location frontend
npm ci
npm test
npm run build
```

沒有 Node.js 時，`docker compose build` 仍會在 Docker 的 Node build stage 執行正式前端建置。

### 手動驗收

- 格式、上下文、空資料與拒絕題：[`docs/FRONTEND_ACCEPTANCE_TESTS.md`](docs/FRONTEND_ACCEPTANCE_TESTS.md)。
- 精確 API schema 與 JSON 範例：[`docs/API_CONTRACT.md`](docs/API_CONTRACT.md)。
- 本次文件—程式逐項對照結果：[`docs/DOCUMENTATION_AUDIT.md`](docs/DOCUMENTATION_AUDIT.md)。
- `GET /health` 應回 `status=ok`、`read_only=true`、`table_count=5`。
- `GET /api/me` 可確認目前到底是非會員、會員或本機開發者。

## 11. 目錄結構

```text
auction-agent/
├── backend/
│   ├── app/
│   │   ├── agent.py              # Agent、工具、SSE 與回應整理
│   │   ├── analysis.py           # Mock 模式測試分析
│   │   ├── auth.py               # Demo 身分解析
│   │   ├── config.py             # 環境設定
│   │   ├── data_access.py        # DuckDB 唯讀查詢
│   │   ├── guardrails.py         # SQL 安全層
│   │   ├── input_guardrail.py    # AI 語意範圍 Guardrail
│   │   ├── main.py               # FastAPI 與路由
│   │   ├── market_api.py         # 首頁、清單、詳細頁固定 API
│   │   ├── plans.py              # 方案權限
│   │   ├── response_policy.py    # Agent 格式決策與方案 fallback
│   │   ├── schemas.py            # 公開與內部 Pydantic schema
│   │   ├── state.py              # SQLite 對話與額度
│   │   └── skills/registry.py    # 六個 Skills
│   ├── tests/test_smoke.py
│   ├── requirements.txt
│   └── requirements-openai.txt
├── data/
│   ├── auction_demo.duckdb
│   ├── exports/
│   └── raw/
├── docs/
│   ├── API_CONTRACT.md
│   ├── DOCUMENTATION_AUDIT.md
│   └── FRONTEND_ACCEPTANCE_TESTS.md
├── frontend/
│   ├── src/api.js
│   ├── src/components/
│   ├── src/pages/
│   └── src/context/
├── scripts/
├── Dockerfile
├── docker-compose.yml
├── .env.example
└── README.md
```

## 12. 前後端交接責任

後端負責：

- Agent、Skills、Guardrails、SQL、DuckDB、對話上下文與方案限制。
- `answer`、四種 block、error、metadata、詳細頁路由與 API schema。
- 後續會員／管理員能看到多少內容、能查幾筆、能否跨表等產品規則。

前端負責：

- 呼叫公開 API，保存 `conversation_id`，並在需要時傳會員 Bearer token。
- 先顯示 `error` 或 `answer`，再依四種 `blocks[].type` 使用既有 renderer。
- 使用 row/item 內的 `lot_id`、`detail_url`、`api_url` 導向詳細頁，但不把路由欄位畫成表格欄位。
- 不自行判斷權限、不自行產 SQL、不接觸 OpenAI API Key。

後端可在不改端點與 schema 的前提下持續更新 Agent 或會員規則。若新增／刪除欄位、block type 或改變既有語意，必須先更新 `schema_version` 與 [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md)，再通知前端。

## 13. 已知限制

- 拍賣交易欄位為模擬資料，不可作為真實行情或投資判斷。
- 故宮圖片是收藏品來源脈絡，不表示該藏品真的參與模擬拍賣。
- Demo token 不是正式登入；方案頁沒有付款流程。
- 詳細頁的會員鎖定洞察目前是前端原型，`related_lots` 目前固定為空陣列。
- 首頁沒有「最受歡迎」指標，因為資料庫沒有瀏覽、收藏或搜尋行為；目前只呈現可驗證的最近成交、高價成交與分類摘要。
- 目前 DuckDB／SQLite 適合單機 Demo。正式多人部署可替換資料庫與身分服務，但應維持公開 API 契約。
- 程式與 Demo 資料可上 GitHub；`.env`、API Key、會員 token、Docker state volume 與使用者對話不可提交。

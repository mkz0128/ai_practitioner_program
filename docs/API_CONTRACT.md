# API 契約（schema version 1.0）

## 1. 契約目的

這份文件是目前 React 前端與 FastAPI 後端的穩定交接依據。前端不需理解 SQL、資料表或模型提示，只需依本文件處理欄位；後端可更新 Agent、模型、Skill、資料庫或會員邏輯，但不可在 `schema_version=1.0` 下任意改變既有欄位語意。

所有拍賣公司、場次、日期、Lot、估價、成交價、幣別與成交狀態均為模擬資料；圖片、品名、來源類別、年代與尺寸保留故宮 Open Data 脈絡。

## 2. 共用請求標頭

| Header | 必要性 | 用途 |
|---|---|---|
| `Content-Type: application/json` | `POST /api/chat` 必要 | JSON request body |
| `Accept: text/event-stream` | SSE 建議 | 前端目前以 SSE 接收進度與結果 |
| `X-Anonymous-Id` | 非會員建議 | 瀏覽器產生並保存在 `localStorage`，用於每日額度 |
| `X-Client-Request-Id` | 選填 | 前端產生的 request id，方便錯誤與紀錄對應 |
| `Authorization: Bearer <token>` | 會員必要 | token 必須等於後端 `.env` 的 `DEMO_MEMBER_TOKEN` |

OpenAI API Key 不可由前端傳入，也不會出現在任何公開回應。

## 3. `POST /api/chat`

### 3.1 請求 schema

```json
{
  "message": "2020–2025 每年的成交率趨勢，哪一年最好？",
  "conversation_id": null,
  "mode": "normal",
  "stream": true,
  "response_options": {}
}
```

| 欄位 | 型別 | 預設 | 規則 |
|---|---|---|---|
| `message` | string | 無 | 必填，1–4,000 字元 |
| `conversation_id` | string 或 null | null | 最長 128；null 時後端建立 `conv_...` |
| `mode` | `normal` 或 `debug` | `normal` | debug 才把 Skills、trace、SQL 保留在最終回應 |
| `stream` | boolean | false | true 回 SSE；false 回單一 JSON |
| `response_options` | object | `{}` | 相容用 override，正常前端應省略 |

`response_options` 可包含：

```json
{
  "include_sql": null,
  "include_charts": null,
  "include_images": null,
  "include_tables": null,
  "include_trace": null
}
```

這些欄位是舊版或內部開發的明確 override，不是題意理解機制。正常產品請讓 Agent 依完整語意決定格式；會員上限仍由後端強制執行，override 不能繞過權限。

### 3.2 成功回應頂層

非串流回應與 SSE 的 `result` 事件共用下列結構，包含值為 `null` 的欄位：

```json
{
  "schema_version": "1.0",
  "conversation_id": "conv_123456789abc",
  "answer": null,
  "blocks": [],
  "debug": null,
  "sources": [],
  "warnings": [],
  "disclosure": "拍賣公司、場次、價格與成交狀態為模擬資料，不代表真實拍賣行情或投資建議。",
  "metadata": {},
  "error": null
}
```

| 欄位 | 型別 | 前端用途 |
|---|---|---|
| `schema_version` | string | 目前固定 `1.0` |
| `conversation_id` | string | 下一輪追問必須原樣傳回 |
| `answer` | string 或 null | 精簡文字；不是 block |
| `blocks` | array | 四種固定 renderer block |
| `debug` | object 或 null | 可審計 Skills、步驟、唯讀 SQL |
| `sources` | array | 資料來源說明 |
| `warnings` | string array | 截斷或其他非致命提醒 |
| `disclosure` | string 或 null | 模擬資料揭露 |
| `metadata` | object | 模式、模型、方案、用量、呈現結果 |
| `error` | object 或 null | 錯誤時使用；錯誤回應不渲染 blocks |

### 3.3 五種可顯示內容

五種內容中，文字不在 `blocks`：

| 內容 | 判斷方式 | 正常用途 |
|---|---|---|
| 文字 | `answer` 非 null | 一般說明；圖表／圖片的一句結論；明確要求的文字組合 |
| 表格 | `blocks[].type = "table"` | 排名、清單、逐筆資料、非會員圖表 fallback |
| 圖表 | `blocks[].type = "chart"` | 長條圖或折線圖 |
| 圖片 | `blocks[].type = "image"` | 一張或多張拍品圖片 |
| KPI | `blocks[].type = "kpi"` | 單一指標卡 |

不存在 `type="text"` 的 block。前端處理順序應為：

1. `error` 非 null：顯示錯誤並停止，不渲染 block。
2. `answer` 非 null：顯示文字。
3. 依陣列順序渲染 `blocks`。
4. 顯示 `warnings` 與 `disclosure`。
5. `debug` 非 null 時顯示可審計流程。

### 3.4 Agent 如何決定格式

主 Agent 以結構化 `presentation` 回傳 `formats`、`item_count`、圖表軸、KPI 欄位與繁中欄名。`formats` 可用 `text`、`table`、`chart`、`image`、`kpi`，最多兩種；後端不以自然語言 Regex 猜題型。

預設行為：

| 問題 | `answer` | blocks |
|---|---|---|
| 一般資料說明 | 一段精簡文字 | 無 |
| 單一指標 | null | KPI |
| 排名／清單 | null | table |
| 趨勢／類別比較 | 一句結論 | chart |
| 圖片 | 一句結論 | image |
| 明確要求「文字＋表格」 | 一句結論 | table |
| 明確要求「表格＋圖表」 | 最多一句結論 | table、chart |

只有使用者明確要求組合時才可選兩種格式。圖表或圖片本身可帶一句 `answer`，這句話不算額外 block。非會員不支援 chart，後端會把 chart 改成 table；筆數與圖片數也會依方案截斷。

最終結果可由以下欄位確認，不需前端重新猜測：

```json
{
  "metadata": {
    "presentation": {
      "text": true,
      "table": false,
      "chart": true,
      "images": false,
      "kpi": false
    }
  }
}
```

`text` 代表 `answer` 實際非 null；`images` 使用複數，但 block type 是單數 `image`。

正式成功回應的 `metadata` 另包含：

- `mode`：`openai` 或 `mock`
- `model`：本次主 Agent model id；Mock 為 `deterministic-mock`
- `request_id`
- `executed_query_count`：正式模式成功執行的 SQL 數，目前固定為 1
- `plan`、`plan_label`
- `usage_used_today`、`usage_remaining_today`；不限額方案的 remaining 為 null

Mock 模式另有 `sample_size`、`query_truncated`、`intent`。查無資料的正式回應另有 `data_coverage.first_year` 與 `last_year`。前端不應用 Mock 專屬欄位建立正式功能。

### 3.5 `table` block

```json
{
  "id": "table_1",
  "type": "table",
  "title": "查詢結果",
  "data": {
    "id": "table_1",
    "title": "查詢結果",
    "columns": [
      { "key": "rank", "label": "排名", "type": "number" },
      { "key": "title_zh", "label": "拍品", "type": "string" },
      { "key": "sold_price", "label": "成交價", "type": "currency" }
    ],
    "rows": [
      {
        "rank": 1,
        "title_zh": "毛詩品物圖考（三）　冊　羔羊之皮",
        "sold_price": 500000000,
        "lot_id": "LOT-3F06F67140A0",
        "detail_url": "/ui/lots/LOT-3F06F67140A0",
        "api_url": "/api/lots/LOT-3F06F67140A0"
      }
    ],
    "row_count": 1
  }
}
```

`columns` 決定畫面欄位；`rows` 可以另外帶路由資料。拍品排名／清單的可見欄位固定為：排名、拍品、類別、年代／作者、成交價、拍賣公司、拍賣日期。`lot_id`、`detail_url`、`api_url` 留在 row 供路由使用，但不列入 `columns`，拍品名稱本身可作詳細頁連結。

欄位 `type` 是顯示提示，目前會用到 `string`、`number`、`percent`、`currency`、`date`。前端目前最多畫前 20 列；`row_count` 保留完整回傳列數，超過時顯示「僅顯示前 20 筆」。

### 3.6 `chart` block

```json
{
  "id": "chart_1",
  "type": "chart",
  "title": "年度成交率趨勢",
  "data": {
    "id": "chart_1",
    "type": "line",
    "title": "年度成交率趨勢",
    "data_table_id": "table_1",
    "encoding": {
      "x": "year",
      "y": "sell_through_rate_pct",
      "y_format": "0.00%"
    },
    "data": [
      { "year": 2020, "sell_through_rate_pct": 78.56 },
      { "year": 2021, "sell_through_rate_pct": 81.24 }
    ]
  }
}
```

- `data.type` 只允許 `bar` 或 `line`。
- 圖表自帶 `data`，即使沒有 table block 也能顯示。
- `data_table_id` 是資料來源關聯資訊；對應 table block 不一定公開。
- `encoding.x`、`encoding.y` 是 row key；公開 `encoding.y_format` 為 `number`、`0.00%` 或 `RMB`。
- 前端目前最多畫前 20 個資料點。

### 3.7 `image` block

```json
{
  "id": "images_1",
  "type": "image",
  "title": "拍品圖片",
  "data": {
    "items": [
      {
        "lot_id": "LOT-3F06F67140A0",
        "url": "https://digitalarchive.npm.gov.tw/...",
        "detail_url": "/ui/lots/LOT-3F06F67140A0",
        "api_url": "/api/lots/LOT-3F06F67140A0",
        "source": "故宮 Open Data 圖片欄位",
        "source_url": "https://digitalarchive.npm.gov.tw/opendata/",
        "caption": "毛詩品物圖考（三）　冊　羔羊之皮（LOT-3F06F67140A0）",
        "disclosure": "圖片來自故宮開放資料；拍賣公司、價格與成交狀態為本專案模擬欄位。"
      }
    ]
  }
}
```

「最高的拍品圖片」與「第五名的圖片」語意都是 1 張；只有「前 10 名圖片」等明確多數才可回多張。最終仍受方案 `max_images` 限制。

### 3.8 `kpi` block

```json
{
  "id": "kpi_1",
  "type": "kpi",
  "title": "成交率",
  "data": {
    "id": "kpi_1",
    "title": "成交率",
    "value": 81.24,
    "unit": "%"
  }
}
```

單一指標預設只回 KPI，因此 `answer=null`。若使用者明確要求「用一句話和 KPI 告訴我」，Agent 可選 `text+kpi`，此時 `answer` 才可非 null。

### 3.9 block 順序與組合上限

後端使用固定順序建立 blocks：`table` → `chart` → `image` → `kpi`。Agent 最多選兩種格式；正常情況不會一次混出所有 block。前端仍應以 `type` 分派 renderer，不應依陣列位置猜類型。

### 3.10 查無資料

查無資料不是系統錯誤：

```json
{
  "answer": "目前資料涵蓋 2020–2025，查無 2030 年的拍賣資料。",
  "blocks": [],
  "error": null,
  "metadata": {
    "presentation": {
      "text": true,
      "table": false,
      "chart": false,
      "images": false,
      "kpi": false
    }
  }
}
```

前端不可渲染空表格；文字必須揭露目前資料期間 2020–2025。

### 3.11 錯誤回應

Agent、Guardrail、額度與模型錯誤仍使用 `ChatResponse`，通常 HTTP status 為 200，錯誤放在 `error`：

```json
{
  "schema_version": "1.0",
  "conversation_id": "conv_123456789abc",
  "answer": null,
  "blocks": [],
  "debug": null,
  "sources": [],
  "warnings": [],
  "disclosure": null,
  "metadata": {},
  "error": {
    "code": "OUT_OF_SCOPE",
    "message": "抱歉，我僅提供藝術品拍賣資料查詢與相關分析。",
    "retryable": false,
    "request_id": "req_123456789abc"
  }
}
```

錯誤時 `blocks` 必須為空。前端顯示 `error.message` 與可選的 `error.code`，不可再渲染圖、表、圖片或 KPI。Request body 不符合 Pydantic schema 時才會由 FastAPI 回 HTTP 422。

主要錯誤代碼：

| 類別 | code |
|---|---|
| AI 輸入分類 | `OUT_OF_SCOPE`、`NEED_CLARIFICATION`、`PROMPT_INJECTION`、`META_OUT_OF_SCOPE`、`READ_ONLY_REQUEST` |
| 方案 | `PLAN_LIMIT_REACHED` |
| Guardrail | `GUARDRAIL_TIMEOUT`、`GUARDRAIL_INVALID_RESPONSE`、`SQL_REJECTED`、`EMPTY_RESULT` |
| Agent | `AGENT_TIMEOUT`、`AGENT_OUTPUT_INVALID`、`AGENT_NO_QUERY`、`AGENT_SKILL_MISSING` |
| 模型設定 | `MODEL_NOT_CONFIGURED`、`MODEL_NOT_INSTALLED` |
| 模型供應商 | `MODEL_QUOTA_EXHAUSTED`、`MODEL_AUTHENTICATION_FAILED`、`MODEL_RATE_LIMITED`、`MODEL_UNAVAILABLE` |
| 其他 | `INTERNAL_ERROR` |

`retryable=true` 表示前端可建議稍後重試；不代表應自動無限重送。

### 3.12 AI 輸入 Guardrail

正式模式會先由獨立 AI Guardrail 依目前訊息與最近對話輸出下列其中一種分類：

- `ALLOWED`
- `OUT_OF_SCOPE`
- `NEED_CLARIFICATION`
- `PROMPT_INJECTION`
- `META_OUT_OF_SCOPE`
- `READ_ONLY_REQUEST`

全部資料集是預設範圍，因此「2021 年成交率」不需額外指定拍賣行。Guardrail 會理解「第二名圖片」等追問。自然語言分類不使用 Regex；SQL 層仍以確定性程式與 AST 保護資料庫。

Guardrail 通過後才消耗一次問答額度；被 Guardrail 擋下的問題不消耗額度。Guardrail 預設最多 8 秒，與主 Agent 合計最多 30 秒。

### 3.13 Debug 與可審計 trace

`trace` 是範圍判斷、Skill 載入、資料字典、SQL 驗證與結果筆數等可對外顯示事件，不是模型私密 chain-of-thought。

正常 SSE 執行中可以暫時顯示 trace；只有下列情況會把 trace、Skills 與 SQL 放進最終 `debug`：

- `mode="debug"`
- `response_options.include_trace=true`
- `response_options.include_sql=true`

```json
{
  "debug": {
    "skills": [
      { "id": "query-crafting", "name": "查詢規劃", "purpose": "..." }
    ],
    "trace": [
      { "stage": "query", "label": "SQL 通過唯讀驗證並完成查詢", "detail": "回傳 6 筆資料。", "status": "done" }
    ],
    "sql": ["SELECT ..."]
  }
}
```

### 3.14 SSE 契約

`stream=true` 時 `Content-Type` 為 `text/event-stream`，事件順序：

1. `message_start`
2. 零到多個 `trace`
3. 一個 `result`
4. 一個 `done`

```text
event: trace
data: {"stage":"catalog","label":"Agent 讀取資料字典","detail":"...","status":"done"}

event: result
data: {"schema_version":"1.0", ...}
```

前端必須以空白行分隔 SSE packet，合併多個 `data:` 行並解析 JSON。關閉連線或使用 `AbortController.abort()` 時，後端會取消同一個模型／查詢 task；前端目前保留已送出的問題與已完成 trace，顯示「已由使用者停止」。

## 4. 拍品共用物件 `LotItem`

`/api/home`、`/api/lots` 與 `/api/lots/{lot_id}` 共用：

```json
{
  "lot_id": "LOT-3F06F67140A0",
  "title_zh": "毛詩品物圖考（三）　冊　羔羊之皮",
  "category": "繪畫",
  "subcategory": "其他繪畫",
  "era_or_artist": "不詳",
  "artist_name": null,
  "era_name": null,
  "auction_house": "橫濱國拍",
  "auction_event": "春季 翰墨丹青－中國繪畫專場（模擬場次）",
  "auction_date": "2021-03-28",
  "auction_location": "橫濱",
  "lot_number": "0017",
  "size_text": "53.5x30.4",
  "estimate_low": 212500000,
  "estimate_high": 291400000,
  "sold_price": 500000000,
  "currency": "RMB",
  "sale_status": "成交",
  "image_url": "https://digitalarchive.npm.gov.tw/...",
  "detail_url": "/ui/lots/LOT-3F06F67140A0",
  "api_url": "/api/lots/LOT-3F06F67140A0"
}
```

這是資料庫中該拍品的實際 Demo 物件。`lot_id` 是公開路由識別值，不是機密。

## 5. `GET /api/home`

首頁資料由固定唯讀 SQL 產生，不呼叫模型，也不讓瀏覽器直接查 DuckDB。

```json
{
  "schema_version": "1.0",
  "market_summary": {
    "total_lots": 15000,
    "sold_lots": 12000,
    "sell_through_rate_pct": 80.0,
    "total_sold_price_rmb": 52958174000
  },
  "recent_sales": [],
  "top_sales": [],
  "top_categories": [],
  "disclosure": "..."
}
```

- `recent_sales`：依成交日期新到舊取 8 筆成交拍品。
- `top_sales`：依成交價高到低取 8 筆成交拍品。
- `top_categories`：五類摘要，依成交件數、成交總額與類別排序。

不使用「最受歡迎」名稱，因為目前沒有瀏覽、收藏、點擊或搜尋行為資料。

## 6. `GET /api/lots`

回傳成交拍品清單，供瀏覽與類別頁使用。

| 參數 | 規則 |
|---|---|
| `category` | 省略代表全部；可用 `法書`、`陶瓷器`、`玉器`、`繪畫`、`銅器` |
| `sort` | `recent` 或 `price_desc`；預設 `recent` |
| `limit` | 1–50；預設 12 |
| `offset` | 0–20,000；預設 0 |

```json
{
  "schema_version": "1.0",
  "items": [],
  "total": 12000,
  "limit": 12,
  "offset": 0,
  "filters": { "category": null, "sale_status": "成交" },
  "sort": "recent",
  "disclosure": "..."
}
```

這個端點永遠只列 `sale_status='成交'`。不合法類別回 HTTP 422 `INVALID_CATEGORY`；不合法排序回 HTTP 422 `INVALID_SORT`。

## 7. `GET /api/lots/{lot_id}`

`lot_id` 格式為 `LOT-[0-9A-F]{12}`。頁面與 API 對應：

```text
/ui/lots/LOT-XXXXXXXXXXXX
/api/lots/LOT-XXXXXXXXXXXX
```

```json
{
  "schema_version": "1.0",
  "lot": {},
  "related_lots": [],
  "links": {
    "self": "/api/lots/LOT-XXXXXXXXXXXX",
    "page": "/ui/lots/LOT-XXXXXXXXXXXX"
  },
  "disclosure": "..."
}
```

`related_lots` 目前固定為空陣列。格式不合法回 HTTP 422 `INVALID_LOT_ID`；格式合法但不存在回 HTTP 404 `LOT_NOT_FOUND`。

## 8. `GET /api/me`

回傳後端實際判定的身分、今日用量與權限：

```json
{
  "user_id": "guest:browser-id",
  "authenticated": false,
  "plan": {
    "id": "guest",
    "label": "非會員",
    "used_today": 1,
    "daily_limit": 5,
    "remaining_today": 4,
    "entitlements": {
      "max_rows": 10,
      "charts": false,
      "images": true,
      "max_images": 1,
      "cross_table": false,
      "history_messages": 4
    }
  }
}
```

開啟 `AUCTION_DEV_UNLIMITED=true` 時，`plan.id` 為 `developer`，`daily_limit` 與 `remaining_today` 為 null。

## 9. 其他公開輔助端點

- `GET /api/catalog`：資料庫名稱、read-only 狀態，以及五張安全資料表的欄位清單。
- `GET /api/skills`：六個 Skill 的 id、名稱、用途與 outputs，不回傳 instructions 全文。
- `GET /health`：服務、模式、資料庫存在狀態、read-only 與資料表數量。

`GET /api/models` 與 `POST /api/model` 為內部開發端點，不列入前端穩定契約。前端不應依賴，也不應把模型切換做成會員功能。

## 10. 前端實作必要條件

- 必須保存並回傳 `conversation_id`，否則「第二名圖片」等追問失去上下文。
- 必須處理 `answer`；文字不是 block。
- 必須處理四種 block：`table`、`chart`、`image`、`kpi`。
- 必須允許一個回應同時含 `answer` 與 block，也要允許最多兩種 block。
- 不可解析模型 Markdown 表格或接受自由 ECharts option；只接受本契約的 chart schema。
- 不可把 row 內的 `lot_id`、`detail_url`、`api_url` 當成可見表格欄位。
- 不可在前端自行升級權限、增加筆數或保存 OpenAI API Key。
- `error` 非 null 時不可渲染 blocks。
- 年份不得加千分位；percent 加 `%`；currency 依 RMB 格式化。
- 新增 block type 或破壞性欄位變更前，後端必須提升 `schema_version`。

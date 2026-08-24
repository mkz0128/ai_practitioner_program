# Backend

這個資料夾是 AI 藝術品拍賣資料查詢 Agent 的 FastAPI 後端。完整專案架構、資料邊界、Docker、會員方案與前後端責任請看根目錄 [`README.md`](../README.md)；精確 JSON schema 請看 [`docs/API_CONTRACT.md`](../docs/API_CONTRACT.md)。

## 元件分工

| 檔案 | 責任 |
|---|---|
| `app/main.py` | FastAPI、CORS、公開路由、SSE |
| `app/agent.py` | 問答流程、Agents SDK 工具、上下文、trace、回應整理 |
| `app/input_guardrail.py` | 獨立 AI 語意範圍分類 |
| `app/guardrails.py` | SQLGlot AST、唯讀、白名單與筆數限制 |
| `app/data_access.py` | DuckDB read-only 連線、查詢逾時、資料字典 |
| `app/market_api.py` | 不經模型的首頁、清單與詳細頁 API |
| `app/response_policy.py` | Agent 格式決策、方案 fallback、四種 blocks |
| `app/schemas.py` | Pydantic request／response schema |
| `app/plans.py` | guest、member、developer 權限 |
| `app/auth.py` | 本機開發者、Demo token 與匿名身分解析 |
| `app/state.py` | SQLite 對話歷史與每日用量 |
| `app/skills/registry.py` | 六個可由 Agent 載入的 Skills |

## 啟動

建議從專案根目錄使用 Docker，避免污染主機 Python：

```powershell
Set-Location ..
Copy-Item .env.example .env
docker compose up --build -d
```

正式 Agent 使用 `AUCTION_AGENT_MODE=openai` 並在根目錄 `.env` 設定 `OPENAI_API_KEY`。離線 UI／API 測試可改成 `AUCTION_AGENT_MODE=mock`。API Key 與 Demo 會員 token 不可提交 GitHub。

## 公開 API

- `POST /api/chat`
- `GET /api/home`
- `GET /api/lots`
- `GET /api/lots/{lot_id}`
- `GET /api/me`
- `GET /api/catalog`
- `GET /api/skills`
- `GET /health`

`GET /api/models` 與 `POST /api/model` 只供內部開發，不是穩定前端契約。

## 測試

```powershell
docker compose exec -T auction-agent python -m unittest discover -s /app/backend/tests -p "test_*.py"
```

測試涵蓋 SQL 安全、方案政策、回應格式、SSE、逾時、AI Guardrail、拍品 API 與固定資料值。手動題目與預期結果請看 [`docs/FRONTEND_ACCEPTANCE_TESTS.md`](../docs/FRONTEND_ACCEPTANCE_TESTS.md)。

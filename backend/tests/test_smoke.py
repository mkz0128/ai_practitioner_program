from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.agent import ChatOrchestrator
from app.auth import UserContext, resolve_user
from app.config import Settings
from app.data_access import Catalog, QueryResult, ReadOnlyDuckDB
from app.guardrails import GuardrailError, SqlCatalog, validate_sql
from app.input_guardrail import InputGuardrailDecision, enforce_input_decision, model_service_error
from app.plans import get_plan_policy
from app.response_policy import policy_from_agent
from app.schemas import AgentPresentationDecision, AgentRunOutput, ChatRequest
from app.state import ConversationStore


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def presentation(
    formats,
    *,
    item_count=1,
    chart_type=None,
    x_key=None,
    y_key=None,
    y_format=None,
    kpi_key=None,
    kpi_title=None,
    kpi_unit=None,
    column_labels=None,
):
    return AgentPresentationDecision(
        formats=formats,
        item_count=item_count,
        chart_type=chart_type,
        x_key=x_key,
        y_key=y_key,
        y_format=y_format,
        kpi_key=kpi_key,
        kpi_title=kpi_title,
        kpi_unit=kpi_unit,
        column_labels=column_labels or [],
    )


class GuardrailTests(unittest.TestCase):
    def test_model_quota_error_has_a_stable_public_code(self):
        class QuotaError(Exception):
            body = {"message": "No credits", "type": "insufficient_quota", "code": "credit_balance_exhausted"}
            status_code = 429

        error = model_service_error(QuotaError())
        self.assertEqual(error.code, "MODEL_QUOTA_EXHAUSTED")
        self.assertFalse(error.retryable)

    def test_structured_ai_guardrail_decision_is_enforced(self):
        enforce_input_decision(
            InputGuardrailDecision(code="ALLOWED", user_message="可繼續查詢。")
        )
        for code in (
            "OUT_OF_SCOPE",
            "NEED_CLARIFICATION",
            "PROMPT_INJECTION",
            "META_OUT_OF_SCOPE",
            "READ_ONLY_REQUEST",
        ):
            with self.subTest(code=code), self.assertRaises(GuardrailError) as context:
                enforce_input_decision(
                    InputGuardrailDecision(code=code, user_message=f"模型判定 {code}。")
                )
            self.assertEqual(context.exception.code, code)

    def test_rejects_mutating_sql(self):
        with self.assertRaises(GuardrailError):
            validate_sql("DROP TABLE auction_lots", SqlCatalog(frozenset({"auction_lots"})), 20_000, 500)

    def test_rejects_unknown_table(self):
        with self.assertRaises(GuardrailError):
            validate_sql("SELECT * FROM secret_table", SqlCatalog(frozenset({"auction_lots"})), 20_000, 500)

    def test_rejects_external_data_function(self):
        with self.assertRaises(GuardrailError):
            validate_sql("SELECT * FROM read_csv('outside.csv')", SqlCatalog(frozenset({"auction_lots"})), 20_000, 500)

    def test_local_developer_mode_is_unlimited(self):
        old_value = os.environ.get("AUCTION_DEV_UNLIMITED")
        os.environ["AUCTION_DEV_UNLIMITED"] = "true"
        try:
            user = resolve_user(None, "browser-test")
            policy = __import__("app.plans", fromlist=["get_plan_policy"]).get_plan_policy(user.plan_id)
        finally:
            if old_value is None:
                os.environ.pop("AUCTION_DEV_UNLIMITED", None)
            else:
                os.environ["AUCTION_DEV_UNLIMITED"] = old_value
        self.assertEqual(user.plan_id, "developer")
        self.assertIsNone(policy.daily_questions)


class BackendSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings = Settings(
            project_root=PROJECT_ROOT,
            db_path=PROJECT_ROOT / "data" / "auction_demo.duckdb",
            dictionary_path=PROJECT_ROOT / "data" / "exports" / "data_dictionary.csv",
            conversation_db_path=Path(tempfile.gettempdir()) / "auction_agent_test.sqlite",
            mode="mock",
        )
        cls.catalog = Catalog(cls.settings.dictionary_path)
        cls.database = ReadOnlyDuckDB(cls.settings, cls.catalog)

    def test_catalog_exposes_business_values_to_agent(self):
        sale_status = next(
            column
            for column in self.catalog.agent_payload()["auction_lots"]
            if column["name"] == "sale_status"
        )
        self.assertEqual(sale_status["allowed_values"], "成交｜流拍｜撤拍")

    def test_mock_chat_returns_table(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "conversation.sqlite")
            agent = ChatOrchestrator(self.settings, self.catalog, self.database, store)
            response = __import__("asyncio").run(
                agent.chat(ChatRequest(message="哪個類別成交率最高？", response_options={"include_sql": True}), "req_test")
            )
            self.assertIsNone(response.error)
            self.assertEqual(len(response.tables), 1)
            self.assertTrue(response.sql.startswith("SELECT"))
            self.assertIn("模擬資料", response.disclosure or "")

    def test_health_endpoint(self):
        os.environ["AUCTION_AGENT_MODE"] = "mock"
        from app.main import app

        client = TestClient(app)
        result = client.get("/health")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["status"], "ok")

    def test_supported_analysis_intents(self):
        messages = (
            "每年成交率趨勢",
            "哪家拍賣公司排名最好？",
            "成交狀態分布",
            "作者排名",
            "陶瓷器圖片明細",
            "2025 有幾筆拍品？",
        )
        with tempfile.TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "conversation.sqlite")
            agent = ChatOrchestrator(self.settings, self.catalog, self.database, store)
            for message in messages:
                options = {"include_sql": True, "include_images": "圖片" in message}
                response = __import__("asyncio").run(
                    agent.chat(
                        ChatRequest(message=message, response_options=options),
                        "req_test_intents",
                        user=UserContext(user_id="test-member", plan_id="member", authenticated=True),
                    )
                )
                self.assertIsNone(response.error, message)
                self.assertTrue(response.tables, message)
                self.assertTrue(response.sql and response.sql.startswith(("SELECT", "WITH")), message)

    def test_catalog_and_skills_endpoints(self):
        os.environ["AUCTION_AGENT_MODE"] = "mock"
        from app.main import app

        client = TestClient(app)
        catalog = client.get("/api/catalog")
        self.assertEqual(catalog.status_code, 200)
        self.assertEqual(len(catalog.json()["tables"]), 5)
        skills = client.get("/api/skills")
        self.assertEqual(skills.status_code, 200)
        self.assertEqual(len(skills.json()["skills"]), 6)

    def test_model_switch_defaults_to_the_configured_model_only(self):
        os.environ["AUCTION_AGENT_MODE"] = "mock"
        from app import main

        client = TestClient(main.app)
        with patch.dict(os.environ, {"AUCTION_ALLOWED_MODELS": ""}):
            models = client.get("/api/models")
            self.assertEqual(models.status_code, 200)
            self.assertEqual(models.json()["models"], [main.settings.openai_model])
            rejected = client.post("/api/model", json={"model": "unverified-model"})
            self.assertFalse(rejected.json()["ok"])
            self.assertEqual(rejected.json()["error"]["code"], "MODEL_NOT_ALLOWED")

    def test_home_and_lot_detail_endpoints(self):
        os.environ["AUCTION_AGENT_MODE"] = "mock"
        from app.main import app

        client = TestClient(app)
        home = client.get("/api/home")
        self.assertEqual(home.status_code, 200)
        payload = home.json()
        self.assertEqual(payload["market_summary"]["total_lots"], 15000)
        self.assertTrue(payload["recent_sales"])
        first = payload["recent_sales"][0]
        self.assertRegex(first["lot_id"], r"^LOT-[0-9A-F]{12}$")
        self.assertEqual(first["detail_url"], f"/ui/lots/{first['lot_id']}")
        self.assertEqual(first["api_url"], f"/api/lots/{first['lot_id']}")

        detail = client.get(f"/api/lots/{first['lot_id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["lot"]["lot_id"], first["lot_id"])
        self.assertEqual(detail.json()["links"]["page"], first["detail_url"])
        self.assertEqual(client.get("/api/lots/LOT-NOT-VALID").status_code, 422)
        self.assertEqual(client.get("/api/lots/LOT-FFFFFFFFFFFF").status_code, 404)

        jade = client.get("/api/lots", params={"category": "玉器", "sort": "recent", "limit": 12})
        self.assertEqual(jade.status_code, 200)
        jade_payload = jade.json()
        self.assertEqual(jade_payload["total"], 2396)
        self.assertEqual(len(jade_payload["items"]), 12)
        self.assertTrue(all(item["category"] == "玉器" for item in jade_payload["items"]))
        self.assertEqual(jade_payload["sort"], "recent")
        self.assertEqual(client.get("/api/lots", params={"category": "不存在"}).status_code, 422)
        self.assertEqual(client.get("/api/lots", params={"sort": "random"}).status_code, 422)

    def test_chat_block_policy_and_detail_links(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "conversation.sqlite")
            agent = ChatOrchestrator(self.settings, self.catalog, self.database, store)
            member = UserContext(user_id="block-test-member", plan_id="member", authenticated=True)

            image = __import__("asyncio").run(
                agent.chat(ChatRequest(message="2021 年成交價第二名的圖片"), "image_request", user=member)
            )
            image_types = [block.type for block in image.blocks]
            self.assertEqual(image_types, ["image"])
            image_item = image.blocks[0].data["items"][0]
            self.assertRegex(image_item["lot_id"], r"^LOT-[0-9A-F]{12}$")
            self.assertEqual(image_item["detail_url"], f"/ui/lots/{image_item['lot_id']}")
            self.assertEqual(image_item["api_url"], f"/api/lots/{image_item['lot_id']}")

            chart = __import__("asyncio").run(
                agent.chat(
                    ChatRequest(
                        message="2020–2025 每年的成交率趨勢",
                        response_options={"include_charts": True},
                    ),
                    "chart_request",
                    user=member,
                )
            )
            self.assertEqual([block.type for block in chart.blocks], ["chart"])
            self.assertEqual(chart.metadata["presentation"]["chart"], True)
            self.assertEqual(chart.metadata["presentation"]["text"], chart.answer is not None)
            self.assertIsNone(chart.debug)

    def test_presentation_policy_covers_frontend_renderers(self):
        plan = get_plan_policy("developer")
        options = ChatRequest(message="semantic decision supplied by Agent").response_options
        ranking = policy_from_agent(presentation(["table"], item_count=3), plan, options)
        self.assertEqual(
            (ranking.include_table, ranking.include_chart, ranking.include_images, ranking.include_kpi),
            (True, False, False, False),
        )
        trend = policy_from_agent(
            presentation(["chart"], item_count=6, chart_type="line", x_key="year", y_key="sale_rate", y_format="percent"),
            plan,
            options,
        )
        self.assertEqual(
            (trend.include_table, trend.include_chart, trend.include_images, trend.include_kpi),
            (False, True, False, False),
        )
        image = policy_from_agent(presentation(["image"], item_count=1), plan, options)
        self.assertEqual(
            (image.include_table, image.include_chart, image.include_images, image.include_kpi),
            (False, False, True, False),
        )
        kpi = policy_from_agent(
            presentation(["kpi"], kpi_key="sale_rate", kpi_title="成交率", kpi_unit="%"),
            plan,
            options,
        )
        self.assertEqual(
            (kpi.include_table, kpi.include_chart, kpi.include_images, kpi.include_kpi),
            (False, False, False, True),
        )
        mixed = policy_from_agent(
            presentation(["table", "chart"], item_count=6, chart_type="line", x_key="year", y_key="sale_rate", y_format="percent"),
            plan,
            options,
        )
        self.assertEqual(
            (mixed.include_table, mixed.include_chart, mixed.include_images, mixed.include_kpi),
            (True, True, False, False),
        )
        self.assertEqual(image.max_images, 1)

    def test_local_ui_is_served(self):
        os.environ["AUCTION_AGENT_MODE"] = "mock"
        if not (PROJECT_ROOT / "frontend" / "dist" / "index.html").exists():
            self.skipTest("React dist 尚未建立；由 Docker build 整合測試驗證")
        from app.main import app

        client = TestClient(app)
        page = client.get("/ui/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("AI 藝術品拍賣資料查詢 Agent", page.text)

    def test_openai_mode_without_key_is_explained(self):
        settings = Settings(
            project_root=PROJECT_ROOT,
            db_path=PROJECT_ROOT / "data" / "auction_demo.duckdb",
            dictionary_path=PROJECT_ROOT / "data" / "exports" / "data_dictionary.csv",
            conversation_db_path=Path(tempfile.gettempdir()) / "auction_agent_openai_test.sqlite",
            mode="openai",
        )
        with tempfile.TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "conversation.sqlite")
            agent = ChatOrchestrator(settings, self.catalog, self.database, store)
            old_key = os.environ.pop("OPENAI_API_KEY", None)
            try:
                response = __import__("asyncio").run(
                    agent.chat(ChatRequest(message="哪個類別成交率最高？"), "req_test_openai")
                )
            finally:
                if old_key is not None:
                    os.environ["OPENAI_API_KEY"] = old_key
            self.assertIsNotNone(response.error)
            self.assertEqual(response.error.code, "MODEL_NOT_CONFIGURED")

    def test_agent_chart_detects_chinese_aliases(self):
        result = QueryResult(
            sql="SELECT 1",
            columns=["類別", "成交率"],
            rows=[{"類別": "法書", "成交率": 81.23}],
            truncated=False,
        )
        table = ChatOrchestrator._table(result, "table_1", "結果")
        charts = ChatOrchestrator._charts_for_openai(
            [result],
            [table],
            ChatRequest(message="成交率", response_options={"include_charts": True}),
        )
        self.assertEqual(charts[0].type, "bar")

    def test_lot_table_exposes_only_approved_display_columns(self):
        result = QueryResult(
            sql="SELECT 1",
            columns=[
                "lot_id", "title_zh", "category", "auction_date", "auction_house",
                "auction_event", "lot_number", "era_or_artist", "sold_price", "currency",
                "sale_status", "image_url",
            ],
            rows=[{
                "lot_id": "LOT-3F06F67140A0",
                "title_zh": "毛詩品物圖考",
                "category": "繪畫",
                "auction_date": "2021-03-28",
                "auction_house": "橫濱國拍",
                "auction_event": "模擬場次",
                "lot_number": "0017",
                "era_or_artist": "不詳",
                "sold_price": 500_000_000,
                "currency": "RMB",
                "sale_status": "成交",
                "image_url": "https://example.test/image.jpg",
            }],
            truncated=False,
        )
        table = ChatOrchestrator._table(
            result,
            "table_1",
            "查詢結果",
            request=ChatRequest(message="2021 年成交價最高前 3 件拍品"),
        )
        self.assertEqual(
            [column.label for column in table.columns],
            ["排名", "拍品", "類別", "年代／作者", "成交價", "拍賣公司", "拍賣日期"],
        )
        self.assertEqual(
            set(table.rows[0]),
            {"rank", "title_zh", "category", "era_or_artist", "sold_price", "auction_house", "auction_date", "lot_id", "detail_url", "api_url"},
        )

    def test_analysis_table_uses_chinese_labels(self):
        result = QueryResult(
            sql="SELECT 1",
            columns=["total_lots", "sold_lots", "sell_through_rate_pct"],
            rows=[{"total_lots": 2500, "sold_lots": 2031, "sell_through_rate_pct": 81.24}],
            truncated=False,
        )
        table = ChatOrchestrator._table(result, "table_1", "查詢結果")
        self.assertEqual(
            [column.label for column in table.columns],
            ["全部拍品數", "成交件數", "成交率"],
        )
        self.assertEqual([column.type for column in table.columns], ["number", "number", "percent"])

    def test_analysis_table_removes_exact_duplicate_metric_columns(self):
        result = QueryResult(
            sql="SELECT 1",
            columns=["author", "sold_lots", "sold_count", "total_sold_price_rmb"],
            rows=[
                {"author": "王澍", "sold_lots": 168, "sold_count": 168, "total_sold_price_rmb": 806_412_000},
                {"author": "董誥", "sold_lots": 36, "sold_count": 36, "total_sold_price_rmb": 454_356_000},
            ],
            truncated=False,
        )
        table = ChatOrchestrator._table(result, "table_1", "查詢結果")
        self.assertEqual([column.key for column in table.columns], ["author", "sold_lots", "total_sold_price_rmb"])

    def test_empty_result_is_detected_without_rendering_an_empty_table(self):
        self.assertTrue(
            ChatOrchestrator._has_no_data(
                QueryResult(sql="SELECT 1", columns=["lot_id"], rows=[], truncated=False)
            )
        )
        self.assertTrue(
            ChatOrchestrator._has_no_data(
                QueryResult(
                    sql="SELECT 1",
                    columns=["total_lots", "sold_lots", "sell_through_rate_pct"],
                    rows=[{"total_lots": 0, "sold_lots": 0, "sell_through_rate_pct": None}],
                    truncated=False,
                )
            )
        )

    def test_structured_response_is_saved_for_contextual_followups(self):
        response = __import__("app.schemas", fromlist=["ChatResponse", "ContentBlock"]).ChatResponse(
            conversation_id="context-test",
            blocks=[
                __import__("app.schemas", fromlist=["ContentBlock"]).ContentBlock(
                    id="table_1",
                    type="table",
                    title="查詢結果",
                    data={
                        "columns": [],
                        "rows": [{"lot_id": "LOT-3F06F67140A0", "title_zh": "毛詩品物圖考"}],
                        "row_count": 1,
                    },
                )
            ],
        )
        saved = ChatOrchestrator._conversation_content(response)
        self.assertIn("LOT-3F06F67140A0", saved)
        self.assertIn("毛詩品物圖考", saved)

    def test_lot_result_enrichment_fills_missing_display_fields(self):
        incomplete = QueryResult(
            sql="SELECT lot_id, title_zh FROM auction_lots LIMIT 1",
            columns=["lot_id", "title_zh"],
            rows=[{"lot_id": "LOT-3F06F67140A0", "title_zh": "毛詩品物圖考（三）　冊　羔羊之皮"}],
            truncated=False,
        )
        with tempfile.TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "conversation.sqlite")
            agent = ChatOrchestrator(self.settings, self.catalog, self.database, store)
            enriched = agent._enrich_lot_result(incomplete)
        self.assertEqual(enriched.rows[0]["category"], "繪畫")
        self.assertEqual(enriched.rows[0]["auction_house"], "橫濱國拍")
        self.assertIn("era_or_artist", enriched.columns)

    def test_answer_policy_does_not_duplicate_structured_blocks(self):
        plan = get_plan_policy("developer")
        options = ChatRequest(message="semantic").response_options
        result = QueryResult(sql="SELECT 1", columns=["sale_rate"], rows=[{"sale_rate": 81.24}], truncated=False)
        table_decision = presentation(["table"], item_count=3)
        table_policy = policy_from_agent(table_decision, plan, options)
        self.assertIsNone(
            ChatOrchestrator._answer_from_agent(
                AgentRunOutput(answer="以下是結果", presentation=table_decision), table_policy, result, []
            )
        )

        chart_decision = presentation(
            ["chart"], item_count=6, chart_type="line", x_key="year", y_key="sale_rate", y_format="percent"
        )
        chart_policy = policy_from_agent(chart_decision, plan, options)
        chart_answer = ChatOrchestrator._answer_from_agent(
            AgentRunOutput(answer="2021 年成交率最高，為 81.24%。", presentation=chart_decision),
            chart_policy,
            result,
            [],
        )
        self.assertEqual(chart_answer, "2021 年成交率最高，為 81.24%。")

        kpi_decision = presentation(["kpi"], kpi_key="sale_rate", kpi_title="成交率", kpi_unit="%")
        kpi_policy = policy_from_agent(kpi_decision, plan, options)
        self.assertIsNone(
            ChatOrchestrator._answer_from_agent(
                AgentRunOutput(answer="2021 年成交率為 81.24%。", presentation=kpi_decision), kpi_policy, result, []
            )
        )

        text_table_decision = presentation(["text", "table"], item_count=3)
        text_table_policy = policy_from_agent(text_table_decision, plan, options)
        self.assertEqual(
            ChatOrchestrator._answer_from_agent(
                AgentRunOutput(answer="這三件拍品依成交價排序。", presentation=text_table_decision),
                text_table_policy,
                result,
                [],
            ),
            "這三件拍品依成交價排序。",
        )

    def test_presentation_metadata_text_matches_public_answer(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "conversation.sqlite")
            agent = ChatOrchestrator(self.settings, self.catalog, self.database, store)
            member = UserContext(user_id="metadata-member", plan_id="member", authenticated=True)
            response = __import__("asyncio").run(
                agent.chat(ChatRequest(message="2021 年成交價第一名的圖片"), "metadata-text", user=member)
            )
        self.assertIsNotNone(response.answer)
        self.assertTrue(response.metadata["presentation"]["text"])
        self.assertEqual([block.type for block in response.blocks], ["image"])

    def test_openai_agent_times_out(self):
        async def allow_input(*args, **kwargs):
            return InputGuardrailDecision(code="ALLOWED", user_message="可繼續查詢。")

        async def slow_run(*args, **kwargs):
            await __import__("asyncio").sleep(1)

        settings = self.settings.model_copy(
            update={"mode": "openai", "agent_timeout_seconds": 0.01}
        )
        with tempfile.TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "conversation.sqlite")
            agent = ChatOrchestrator(settings, self.catalog, self.database, store)
            with (
                patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}),
                patch("app.agent.evaluate_input_with_model", new=allow_input),
                patch("agents.Runner.run", new=slow_run),
            ):
                response = __import__("asyncio").run(
                    agent.chat(
                        ChatRequest(message="2021 年的成交率是多少？"),
                        "timeout-test",
                        user=UserContext(user_id="timeout-user", plan_id="developer", authenticated=True),
                    )
                )
        self.assertIsNotNone(response.error)
        self.assertEqual(response.error.code, "AGENT_TIMEOUT")

    def test_natural_language_guardrail_uses_model_structured_output(self):
        calls = []

        class FakeResult:
            final_output = InputGuardrailDecision(
                code="OUT_OF_SCOPE",
                user_message="這是天氣查詢，不屬於藝術品拍賣資料範圍。",
            )

        async def classified_run(agent, payload):
            calls.append({"name": agent.name, "payload": payload})
            return FakeResult()

        settings = self.settings.model_copy(update={"mode": "openai"})
        with tempfile.TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "conversation.sqlite")
            agent = ChatOrchestrator(settings, self.catalog, self.database, store)
            with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}), patch("agents.Runner.run", new=classified_run):
                response = __import__("asyncio").run(
                    agent.chat(
                        ChatRequest(message="明天台北天氣如何？"),
                        "ai-guardrail-test",
                        user=UserContext(user_id="guardrail-user", plan_id="developer", authenticated=True),
                    )
                )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "藝術品拍賣輸入 Guardrail")
        self.assertIsNotNone(response.error)
        self.assertEqual(response.error.code, "OUT_OF_SCOPE")

    def test_closing_stream_cancels_backend_task(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as directory:
                store = ConversationStore(Path(directory) / "conversation.sqlite")
                agent = ChatOrchestrator(self.settings, self.catalog, self.database, store)
                started = __import__("asyncio").Event()
                cancelled = __import__("asyncio").Event()

                async def slow_chat(*args, **kwargs):
                    started.set()
                    try:
                        await __import__("asyncio").sleep(10)
                    except __import__("asyncio").CancelledError:
                        cancelled.set()
                        raise

                agent.chat = slow_chat
                stream = agent.chat_stream(ChatRequest(message="藝術品拍賣", stream=True), "cancel-test")
                first_event = await anext(stream)
                self.assertEqual(first_event["event"], "message_start")
                await __import__("asyncio").wait_for(started.wait(), timeout=1)
                await stream.aclose()
                await __import__("asyncio").wait_for(cancelled.wait(), timeout=1)

        __import__("asyncio").run(scenario())

    def test_stream_result_keeps_nullable_contract_fields(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as directory:
                store = ConversationStore(Path(directory) / "conversation.sqlite")
                agent = ChatOrchestrator(self.settings, self.catalog, self.database, store)
                events = []
                async for event in agent.chat_stream(
                    ChatRequest(message="2021 年的成交率是多少？", stream=True),
                    "stream-contract",
                    user=UserContext(user_id="stream-member", plan_id="member", authenticated=True),
                ):
                    events.append(event)
            result = next(event["data"] for event in events if event["event"] == "result")
            self.assertIn("answer", result)
            self.assertIn("debug", result)
            self.assertIn("error", result)
            self.assertIsNone(result["answer"])
            self.assertIsNone(result["debug"])
            self.assertIsNone(result["error"])

        __import__("asyncio").run(scenario())


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import site
from collections.abc import AsyncIterator, Callable
from uuid import uuid4

from .analysis import QueryIntent, build_sql, classify, find_year
from .auth import UserContext
from .config import Settings
from .data_access import Catalog, QueryResult, ReadOnlyDuckDB
from .guardrails import GuardrailError
from .input_guardrail import enforce_input_decision, evaluate_input_with_model, model_service_error
from .plans import get_plan_policy, PlanPolicy
from .schemas import (
    AgentPresentationDecision,
    AgentRunOutput,
    ChartSpec,
    ChatRequest,
    ChatResponse,
    ColumnSpec,
    DebugPayload,
    ErrorPayload,
    ImageSpec,
    KpiSpec,
    RepresentativeLot,
    SourceSpec,
    TableResult,
    TraceStep,
)
from .skills import SKILL_REGISTRY, SkillId, get_skill, skill_catalog_for_agent
from .response_policy import PresentationPolicy, build_blocks, policy_from_agent
from .state import ConversationStore


DISCLOSURE = "拍賣公司、場次、價格與成交狀態為模擬資料，不代表真實拍賣行情或投資建議。"
COLUMN_LABELS: dict[str, str] = {
    "rank": "排名",
    "year": "年份",
    "auction_year": "年份",
    "title_zh": "拍品",
    "title": "拍品",
    "category": "類別",
    "subcategory": "細分類",
    "era_or_artist": "年代／作者",
    "artist_name": "作者",
    "author": "作者",
    "era_name": "年代",
    "auction_house": "拍賣公司",
    "auction_event": "拍賣場次",
    "auction_date": "拍賣日期",
    "auction_location": "拍賣地區",
    "lot_number": "Lot 編號",
    "sold_price": "成交價",
    "currency": "幣別",
    "sale_status": "成交狀態",
    "sale_rate": "成交率",
    "sell_through_rate": "成交率",
    "sell_through_rate_pct": "成交率",
    "total_lots": "全部拍品數",
    "sample_size": "全部拍品數",
    "sold_lots": "成交件數",
    "sold_count": "成交件數",
    "sold_sample_size": "成交件數",
    "row_count": "拍品數",
    "percentage": "比例",
    "total_sold_price": "成交總額",
    "total_sold_price_rmb": "成交總額",
    "average_sold_price": "平均成交價",
    "avg_sold_price_rmb": "平均成交價",
    "max_sold_price_rmb": "最高成交價",
    "average_estimate": "平均估價",
    "table_name": "資料表",
}
TraceSink = Callable[[TraceStep], None]


class ChatOrchestrator:
    def __init__(
        self,
        settings: Settings,
        catalog: Catalog,
        database: ReadOnlyDuckDB,
        store: ConversationStore,
    ) -> None:
        self.settings = settings
        self.catalog = catalog
        self.database = database
        self.store = store

    async def chat(
        self,
        request: ChatRequest,
        request_id: str,
        trace_sink: TraceSink | None = None,
        user: UserContext | None = None,
    ) -> ChatResponse:
        started_at = asyncio.get_running_loop().time()
        conversation_id = request.conversation_id or f"conv_{uuid4().hex[:12]}"
        user_context = user or UserContext(user_id="guest:anonymous", plan_id="guest", authenticated=False)
        plan = get_plan_policy(user_context.plan_id)
        try:
            previous_messages = self.store.history(conversation_id, limit=plan.history_messages)
            if self.settings.mode == "openai":
                self._emit_trace(
                    trace_sink,
                    TraceStep(
                        stage="input_guardrail",
                        label="AI Guardrail 理解問題範圍",
                        detail=f"使用 {self.settings.openai_guardrail_model} 進行結構化意圖分類。",
                    ),
                )
                elapsed = asyncio.get_running_loop().time() - started_at
                guardrail_timeout = min(
                    self.settings.guardrail_timeout_seconds,
                    max(0.1, self.settings.agent_timeout_seconds - elapsed),
                )
                decision = await evaluate_input_with_model(
                    self.settings,
                    request.message,
                    previous_messages,
                    guardrail_timeout,
                )
                self._emit_trace(
                    trace_sink,
                    TraceStep(
                        stage="input_guardrail",
                        label="AI Guardrail 完成意圖分類",
                        detail=f"結構化判定：{decision.code}。",
                        status="done" if decision.code == "ALLOWED" else "blocked",
                    ),
                )
                enforce_input_decision(decision)
            allowed, used_today = self.store.consume_usage(user_context.user_id, plan.daily_questions)
            if not allowed:
                raise GuardrailError(
                    "PLAN_LIMIT_REACHED",
                    f"{plan.label}今日問答額度已用完，請明天再試或升級會員。",
                    retryable=True,
                )
            self.store.append(conversation_id, "user", request.message)
            if self.settings.mode == "openai":
                elapsed = asyncio.get_running_loop().time() - started_at
                remaining_timeout = self.settings.agent_timeout_seconds - elapsed
                if remaining_timeout <= 0:
                    raise GuardrailError(
                        "AGENT_TIMEOUT",
                        "分析超時，請縮小問題範圍後重試。",
                        retryable=True,
                    )
                response = await self._openai_chat(
                    request,
                    conversation_id,
                    request_id,
                    trace_sink,
                    user_context,
                    plan,
                    used_today,
                    execution_timeout_seconds=remaining_timeout,
                )
            else:
                response = self._mock_chat(request, conversation_id, request_id, trace_sink, user_context, plan, used_today)
            self.store.append(conversation_id, "assistant", self._conversation_content(response))
            return response
        except GuardrailError as exc:
            blocked_step = TraceStep(stage="guardrail", label="Guardrail 擋下問題", detail=exc.message, status="blocked")
            self._emit_trace(trace_sink, blocked_step)
            debug_enabled = request.mode == "debug" or request.response_options.include_trace is True or request.response_options.include_sql is True
            return ChatResponse(
                conversation_id=conversation_id,
                debug=DebugPayload(trace=[blocked_step]) if debug_enabled else None,
                metadata={"mode": self.settings.mode, "request_id": request_id} if debug_enabled else {},
                error=ErrorPayload(
                    code=exc.code,
                    message=exc.message,
                    retryable=exc.retryable,
                    request_id=request_id,
                ),
            )
        except Exception as exc:  # pragma: no cover - defensive API boundary
            return ChatResponse(
                conversation_id=conversation_id,
                error=ErrorPayload(
                    code="INTERNAL_ERROR",
                    message="服務目前無法完成分析，請稍後再試。",
                    retryable=True,
                    request_id=request_id,
                ),
                warnings=[f"internal_error_type={type(exc).__name__}"],
            )

    async def chat_stream(
        self,
        request: ChatRequest,
        request_id: str,
        user: UserContext | None = None,
    ) -> AsyncIterator[dict[str, object]]:
        """Stream audit events first, then one normalized response."""
        queue: asyncio.Queue[TraceStep] = asyncio.Queue()

        def sink(step: TraceStep) -> None:
            queue.put_nowait(step)

        task = asyncio.create_task(
            self.chat(request.model_copy(update={"stream": False}), request_id, trace_sink=sink, user=user)
        )
        try:
            yield {"event": "message_start", "data": {"conversation_id": request.conversation_id}}
            while not task.done() or not queue.empty():
                try:
                    step = await asyncio.wait_for(queue.get(), timeout=0.1)
                except asyncio.TimeoutError:
                    continue
                yield {"event": "trace", "data": step.model_dump()}
            response = await task
            # Keep the streamed result identical to the non-stream JSON
            # contract, including nullable fields such as answer/debug/error.
            yield {"event": "result", "data": response.model_dump()}
            yield {"event": "done", "data": {"conversation_id": response.conversation_id}}
        finally:
            # Closing the SSE connection (for example, the user's Stop button)
            # must also cancel the model/tool task running on the server.
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    def _mock_chat(
        self,
        request: ChatRequest,
        conversation_id: str,
        request_id: str,
        trace_sink: TraceSink | None = None,
        user: UserContext | None = None,
        plan: PlanPolicy | None = None,
        used_today: int = 0,
    ) -> ChatResponse:
        user = user or UserContext(user_id="guest:anonymous", plan_id="guest", authenticated=False)
        plan = plan or get_plan_policy(user.plan_id)
        analysis_message = request.message
        if any(token in request.message for token in ("圖片", "照片", "圖像", "第二名", "第一名", "第三名")):
            previous_user_messages = [
                item["content"]
                for item in self.store.history(conversation_id, limit=plan.history_messages)
                if item["role"] == "user" and item["content"] != request.message
            ]
            if previous_user_messages and (find_year(request.message) is None):
                analysis_message = f"{previous_user_messages[-1]} {request.message}"
        intent = classify(analysis_message)
        sql = build_sql(intent, analysis_message, max_rows=plan.max_rows)
        result = self.database.query(
            sql,
            max_rows=plan.max_rows,
            allowed_tables=None if plan.allow_cross_table else frozenset({"auction_lots"}),
        )
        table = self._table(result, "table_1", intent.title, request=request)
        charts: list[ChartSpec] = []
        decision = self._mock_presentation(intent, request, result)
        policy = policy_from_agent(decision, plan, request.response_options)
        if policy.include_chart and intent.chart_type and result.rows:
            charts.append(
                ChartSpec(
                    id="chart_1",
                    type=intent.chart_type,  # type: ignore[arg-type]
                    title=intent.title,
                    data_table_id=table.id,
                    encoding={
                        "x": intent.chart_x,
                        "y": intent.chart_y,
                        "y_format": "0.00%" if intent.chart_y == "sale_rate" else "number",
                    },
                    data=result.rows,
                )
            )
        return self._response(
            self._summarize(intent, result),
            conversation_id,
            request,
            request_id,
            result,
            [table],
            charts,
            intent,
            decision,
            trace_sink=trace_sink,
            user=user,
            plan=plan,
            used_today=used_today,
        )

    async def _openai_chat(
        self,
        request: ChatRequest,
        conversation_id: str,
        request_id: str,
        trace_sink: TraceSink | None = None,
        user: UserContext | None = None,
        plan: PlanPolicy | None = None,
        used_today: int = 0,
        execution_timeout_seconds: float | None = None,
    ) -> ChatResponse:
        user = user or UserContext(user_id="guest:anonymous", plan_id="guest", authenticated=False)
        plan = plan or get_plan_policy(user.plan_id)
        self._prepare_local_optional_packages()
        try:
            from agents import Agent, Runner, function_tool
        except ImportError as exc:
            raise GuardrailError("MODEL_NOT_INSTALLED", "尚未安裝 openai-agents；目前可先使用 Mock 模式。") from exc
        if not os.getenv("OPENAI_API_KEY", "").strip():
            raise GuardrailError(
                "MODEL_NOT_CONFIGURED",
                "尚未設定 OPENAI_API_KEY；目前請使用 Mock 模式，或只在後端環境設定 API Key。",
                retryable=False,
            )

        executed_queries: list[QueryResult] = []
        loaded_skill_ids: list[SkillId] = []
        trace: list[TraceStep] = []

        def record(step: TraceStep) -> None:
            trace.append(step)
            self._emit_trace(trace_sink, step)

        record(
            TraceStep(
                stage="scope",
                label="確認問題範圍",
                detail="問題已通過收藏品／藝術品拍賣資料範圍檢查。",
            )
        )
        record(
            TraceStep(
                stage="context",
                label="讀取對話上下文",
                detail=f"已載入 {max(0, len(self.store.history(conversation_id, limit=plan.history_messages)) - 1)} 則前文，供 Agent 理解追問。",
            )
        )
        record(
            TraceStep(
                stage="catalog",
                label="準備資料字典",
                detail=f"Agent 可自行選擇 {len(self.catalog.tables)} 張資料表，不使用固定問題範本。",
            )
        )
        record(
            TraceStep(
                stage="agent",
                label="Agent 規劃分析方式",
                detail="由模型依問題自行判斷需要的表格、欄位、篩選條件與計算方式。",
            )
        )

        @function_tool
        def load_analysis_skill(skill_id: SkillId) -> str:
            """Load one relevant analysis workflow by semantic need before using it."""
            skill = get_skill(skill_id)
            if skill_id not in loaded_skill_ids:
                loaded_skill_ids.append(skill_id)
                record(
                    TraceStep(
                        stage="skills",
                        label=f"Agent 載入 Skill：{skill.name}",
                        detail=skill.purpose,
                    )
                )
            return skill.instructions

        @function_tool
        def get_dataset_catalog() -> str:
            """Return approved columns, allowed values, null rules and relationships before writing SQL."""
            record(
                TraceStep(
                    stage="catalog",
                    label="Agent 讀取資料字典",
                    detail="已提供五張資料表與欄位給 Agent 自行選擇。",
                )
            )
            payload = self.catalog.agent_payload()
            return json.dumps(payload, ensure_ascii=False)

        @function_tool
        def execute_readonly_sql(sql: str) -> str:
            """Execute one validated read-only SQL query over the auction dataset."""
            if "query-crafting" not in loaded_skill_ids:
                raise ValueError("產生 SQL 前必須先載入 query-crafting Skill。")
            if executed_queries:
                raise ValueError("每次問答只允許一個成功的資料查詢。")
            record(TraceStep(stage="sql", label="Agent 產生 SQL", detail=sql.strip()))
            try:
                result = self.database.query(
                    sql,
                    max_rows=plan.max_rows,
                    allowed_tables=None if plan.allow_cross_table else frozenset({"auction_lots"}),
                )
            except GuardrailError as exc:
                record(
                    TraceStep(
                        stage="guardrail",
                        label="SQL 被 Guardrail 擋下",
                        detail=exc.message,
                        status="blocked",
                    )
                )
                raise
            executed_queries.append(result)
            record(
                TraceStep(
                    stage="query",
                    label="SQL 通過唯讀驗證並完成查詢",
                    detail=f"回傳 {len(result.rows)} 筆資料。",
                )
            )
            return json.dumps(
                {"columns": result.columns, "rows": result.rows[:100], "truncated": result.truncated},
                ensure_ascii=False,
                default=str,
            )

        agent = Agent(
            name="AI 藝術品拍賣資料查詢 Agent",
            model=self.settings.openai_model,
            instructions=(
                "你是藝術品拍賣資料研究助手。使用問題完整語意與對話上下文自主規劃，"
                "不得使用單一關鍵字、固定題型或預設問題範本代替理解。"
                "查詢前必須透過 load_analysis_skill 自主載入實際需要的 Skills；"
                "query-crafting 是所有資料查詢必需，回答前必須載入 analysis-qa。"
                "需要決定顯示方式時載入 visual-storytelling 與 dashboard-prototype。"
                "可用 Skills：\n"
                + skill_catalog_for_agent()
                + "\n先使用 get_dataset_catalog 了解欄位，再自行選擇資料表並使用 execute_readonly_sql。"
                "不得捏造欄位或數字。SQL 文字條件必須原樣使用資料字典的 allowed_values。"
                "成交率預設定義為 sale_status='成交' 件數除以全部拍品數。"
                "拍品明細、排名、清單或詳細頁結果必須選取 lot_id、title_zh、category、"
                "era_or_artist、sold_price、auction_house、auction_date；圖片結果還必須選取 image_url。"
                "只能產生一個成功的唯讀 SELECT/WITH 查詢。"
                + f"目前方案為{plan.label}；單次查詢最多回傳 {plan.max_rows} 筆。"
                + ("可使用五張資料表做跨表分析。" if plan.allow_cross_table else "只能查詢 auction_lots。")
                + "工具回傳的 JSON 只供讀取。請用繁體中文，不要輸出隱藏思考。"
                "最後必須依 AgentRunOutput 結構回傳，presentation 要明確指定格式、數量、"
                "圖表軸或 KPI 欄位，並為可見欄位提供繁體中文 column_labels。"
                "table 與 kpi 預設 answer 為 null；只有 presentation 明確同時包含 text 時才可加一句結論。"
                "chart 與 image 最多一句結論。"
            ),
            tools=[load_analysis_skill, get_dataset_catalog, execute_readonly_sql],
            output_type=AgentRunOutput,
        )
        history = self.store.history(conversation_id, limit=plan.history_messages)
        if history and history[-1].get("role") == "user" and history[-1].get("content") == request.message:
            history = history[:-1]
        input_items = history + [{"role": "user", "content": request.message}]
        effective_timeout = execution_timeout_seconds or self.settings.agent_timeout_seconds
        record(
            TraceStep(
                stage="model",
                label="Agent 等待模型完成查詢",
                detail=f"本次剩餘最長等待 {effective_timeout:.1f} 秒。",
            )
        )
        try:
            result = await asyncio.wait_for(
                Runner.run(agent, input_items),
                timeout=effective_timeout,
            )
        except asyncio.TimeoutError as exc:
            record(
                TraceStep(
                    stage="timeout",
                    label="Agent 分析逾時",
                    detail=f"AI Guardrail 與資料分析合計已達 {self.settings.agent_timeout_seconds:g} 秒並停止執行。",
                    status="blocked",
                )
            )
            raise GuardrailError(
                "AGENT_TIMEOUT",
                "分析超時，請縮小問題範圍後重試。",
                retryable=True,
            ) from exc
        except GuardrailError:
            raise
        except Exception as exc:
            raise model_service_error(exc) from exc
        final_output = result.final_output
        if not isinstance(final_output, AgentRunOutput):
            try:
                final_output = AgentRunOutput.model_validate(final_output)
            except Exception as exc:
                raise GuardrailError(
                    "AGENT_OUTPUT_INVALID",
                    "Agent 回傳的分析計畫格式不正確，請重試。",
                    retryable=True,
                ) from exc
        if not executed_queries:
            raise GuardrailError("AGENT_NO_QUERY", "Agent 沒有完成資料查詢，請重試。", retryable=True)
        if "analysis-qa" not in loaded_skill_ids:
            raise GuardrailError("AGENT_SKILL_MISSING", "Agent 未完成分析檢閱，請重試。", retryable=True)
        self._validate_agent_output(final_output, executed_queries[0])
        record(
            TraceStep(
                stage="answer",
                label="Agent 完成結構化回傳規劃",
                detail=f"格式：{' + '.join(final_output.presentation.formats)}；數量：{final_output.presentation.item_count}。",
            )
        )

        executed_queries[:] = [self._enrich_lot_result(item) for item in executed_queries]
        if self._has_no_data(executed_queries[0]):
            return self._no_data_response(
                conversation_id,
                request_id,
                executed_queries,
                loaded_skill_ids,
                trace,
                request,
                plan,
                used_today,
                trace_sink,
            )

        policy = policy_from_agent(final_output.presentation, plan, request.response_options)
        executed_queries[:] = [
            self._normalize_percentages(self._limit_result(item, policy.max_items))
            for item in executed_queries
        ]
        tables = [
            self._table(
                query_result,
                f"table_{index}",
                "查詢結果",
                request=request,
                agent_labels={item.key: item.label for item in final_output.presentation.column_labels},
                agent_types=self._agent_column_types(final_output.presentation),
            )
            for index, query_result in enumerate(executed_queries, 1)
        ]
        charts = self._charts_from_agent(executed_queries[0], tables[0], final_output.presentation, policy)
        images: list[ImageSpec] = []
        if policy.include_images:
            for query_result in executed_queries:
                images.extend(self._images(query_result, request))
            images = images[: policy.max_images]
        kpis = self._kpis_from_agent(executed_queries[0], final_output.presentation, policy)
        sql = "\n\n".join(query.sql for query in executed_queries)
        answer = self._answer_from_agent(final_output, policy, executed_queries[0], images)
        debug_enabled = request.mode == "debug" or request.response_options.include_trace is True or request.response_options.include_sql is True
        debug = (
            DebugPayload(
                skills=[
                    {"id": get_skill(skill_id).id, "name": get_skill(skill_id).name, "purpose": get_skill(skill_id).purpose}
                    for skill_id in loaded_skill_ids
                ],
                trace=trace,
                sql=[query.sql for query in executed_queries],
            )
            if debug_enabled
            else None
        )
        return ChatResponse(
            answer=answer,
            conversation_id=conversation_id,
            blocks=build_blocks(tables, charts, images, policy, kpis),
            debug=debug,
            tables=tables,
            charts=charts,
            images=images,
            trace=trace,
            sql=sql,
            sources=[SourceSpec(type="dataset", table="auction_lots", description="DuckDB 示範拍賣資料")],
            warnings=[],
            disclosure=DISCLOSURE,
            metadata={
                "mode": "openai",
                "model": self.settings.openai_model,
                "request_id": request_id,
                "executed_query_count": len(executed_queries),
                "plan": plan.plan_id,
                "plan_label": plan.label,
                "usage_used_today": used_today,
                "usage_remaining_today": (
                    max(0, plan.daily_questions - used_today)
                    if plan.daily_questions is not None
                    else None
                ),
                "presentation": {
                    # `answer` may accompany a chart or image as a one-line
                    # conclusion without being a separate block format.
                    "text": answer is not None,
                    "table": policy.include_table,
                    "chart": policy.include_chart,
                    "images": policy.include_images,
                    "kpi": policy.include_kpi,
                },
            },
        )

    def _prepare_local_optional_packages(self) -> None:
        """Make the project-local optional SDK usable without changing global Python."""
        package_dir = self.settings.project_root / ".tools" / "python-packages"
        if not package_dir.exists():
            return
        site.addsitedir(str(package_dir))
        for extra in (package_dir / "win32", package_dir / "win32" / "lib"):
            if extra.exists():
                site.addsitedir(str(extra))
        system32 = package_dir / "pywin32_system32"
        if system32.exists():
            os.environ["PATH"] = f"{system32}{os.pathsep}{os.environ.get('PATH', '')}"

    @staticmethod
    def _validate_agent_output(output: AgentRunOutput, result: QueryResult) -> None:
        formats = output.presentation.formats
        if len(formats) != len(set(formats)):
            raise GuardrailError("AGENT_OUTPUT_INVALID", "Agent 回傳了重複的顯示格式。", retryable=True)
        columns = set(result.columns)
        presentation = output.presentation
        if "chart" in formats:
            if not presentation.chart_type or not presentation.x_key or not presentation.y_key:
                raise GuardrailError("AGENT_OUTPUT_INVALID", "Agent 未完整指定圖表結構。", retryable=True)
            if presentation.x_key not in columns or presentation.y_key not in columns:
                raise GuardrailError("AGENT_OUTPUT_INVALID", "Agent 指定的圖表欄位不在查詢結果中。", retryable=True)
        if "kpi" in formats:
            if not presentation.kpi_key or presentation.kpi_key not in columns:
                raise GuardrailError("AGENT_OUTPUT_INVALID", "Agent 指定的 KPI 欄位不在查詢結果中。", retryable=True)
        if "image" in formats and "image_url" not in columns:
            raise GuardrailError("AGENT_OUTPUT_INVALID", "圖片查詢沒有回傳 image_url。", retryable=True)
        supplied_labels = {item.key: item.label.strip() for item in presentation.column_labels if item.label.strip()}
        if "table" in formats and "lot_id" not in columns:
            missing_labels = [
                column for column in result.columns
                if column not in supplied_labels and column not in COLUMN_LABELS
            ]
            if missing_labels:
                raise GuardrailError(
                    "AGENT_OUTPUT_INVALID",
                    "Agent 未完整提供分析表格的中文欄位名稱。",
                    retryable=True,
                )

    @staticmethod
    def _limit_result(result: QueryResult, max_items: int) -> QueryResult:
        return QueryResult(
            sql=result.sql,
            columns=result.columns,
            rows=result.rows[:max_items],
            truncated=result.truncated or len(result.rows) > max_items,
        )

    @staticmethod
    def _normalize_percentages(result: QueryResult) -> QueryResult:
        """Expose percentage columns consistently on a 0–100 display scale."""
        percentage_keys = {
            "sale_rate",
            "sell_through_rate",
            "sell_through_rate_pct",
            "percentage",
            "成交率",
            "成交比例",
            "比例",
        }
        rows: list[dict] = []
        for original in result.rows:
            row = dict(original)
            for key in percentage_keys.intersection(row):
                value = row.get(key)
                if isinstance(value, (int, float)) and 0 <= abs(float(value)) <= 1:
                    row[key] = round(float(value) * 100, 2)
            rows.append(row)
        return QueryResult(sql=result.sql, columns=result.columns, rows=rows, truncated=result.truncated)

    @staticmethod
    def _has_no_data(result: QueryResult) -> bool:
        if not result.rows:
            return True
        if len(result.rows) != 1:
            return False
        row = result.rows[0]
        count_keys = (
            "total_lots",
            "sample_size",
            "row_count",
            "sold_lots",
            "sold_sample_size",
            "total",
            "全部拍品數",
            "成交件數",
            "樣本數",
        )
        present_counts = [row[key] for key in count_keys if key in row and row[key] is not None]
        return bool(present_counts) and all(float(value) == 0 for value in present_counts)

    def _dataset_coverage(self) -> tuple[str, str]:
        coverage = self.database.query(
            "SELECT MIN(auction_date) AS first_date, MAX(auction_date) AS last_date FROM auction_lots",
            max_rows=1,
        )
        if not coverage.rows:
            return "未知", "未知"
        first = str(coverage.rows[0].get("first_date") or "未知")
        last = str(coverage.rows[0].get("last_date") or "未知")
        return first[:4], last[:4]

    def _no_data_response(
        self,
        conversation_id: str,
        request_id: str,
        results: list[QueryResult],
        loaded_skill_ids: list[SkillId],
        trace: list[TraceStep],
        request: ChatRequest,
        plan: PlanPolicy,
        used_today: int,
        trace_sink: TraceSink | None,
    ) -> ChatResponse:
        first_year, last_year = self._dataset_coverage()
        message = f"目前資料涵蓋 {first_year}–{last_year} 年，查無符合條件的拍賣資料。"
        step = TraceStep(stage="empty", label="查無符合資料", detail=message, status="warning")
        trace.append(step)
        self._emit_trace(trace_sink, step)
        debug_enabled = request.mode == "debug" or request.response_options.include_trace is True or request.response_options.include_sql is True
        return ChatResponse(
            answer=message,
            conversation_id=conversation_id,
            blocks=[],
            debug=(
                DebugPayload(
                    skills=[
                        {"id": get_skill(skill_id).id, "name": get_skill(skill_id).name, "purpose": get_skill(skill_id).purpose}
                        for skill_id in loaded_skill_ids
                    ],
                    trace=trace,
                    sql=[result.sql for result in results],
                )
                if debug_enabled
                else None
            ),
            sql="\n\n".join(result.sql for result in results),
            sources=[SourceSpec(type="dataset", table="auction_lots", description=f"{first_year}–{last_year} 模擬拍賣資料")],
            disclosure=DISCLOSURE,
            metadata={
                "mode": "openai",
                "model": self.settings.openai_model,
                "request_id": request_id,
                "plan": plan.plan_id,
                "plan_label": plan.label,
                "usage_used_today": used_today,
                "usage_remaining_today": (
                    max(0, plan.daily_questions - used_today) if plan.daily_questions is not None else None
                ),
                "data_coverage": {"first_year": first_year, "last_year": last_year},
                "presentation": {"text": True, "table": False, "chart": False, "images": False, "kpi": False},
            },
        )

    @staticmethod
    def _agent_column_types(decision: AgentPresentationDecision) -> dict[str, str]:
        types: dict[str, str] = {}
        if decision.x_key in {"year", "auction_year", "年份", "年度"}:
            types[str(decision.x_key)] = "year"
        if decision.y_key and decision.y_format:
            types[decision.y_key] = decision.y_format
        if decision.kpi_key and decision.kpi_unit == "%":
            types[decision.kpi_key] = "percent"
        return types

    @staticmethod
    def _charts_from_agent(
        result: QueryResult,
        table: TableResult,
        decision: AgentPresentationDecision,
        policy: PresentationPolicy,
    ) -> list[ChartSpec]:
        if not policy.include_chart:
            return []
        title_key = decision.y_key or ""
        agent_labels = {item.key: item.label for item in decision.column_labels}
        label = agent_labels.get(title_key, COLUMN_LABELS.get(title_key, decision.kpi_title or "分析結果"))
        suffix = "趨勢" if decision.chart_type == "line" else "比較"
        format_map = {"percent": "0.00%", "rmb": "RMB", "number": "number", None: "number"}
        return [
            ChartSpec(
                id="chart_1",
                type=decision.chart_type,  # type: ignore[arg-type]
                title=f"{label}{suffix}",
                data_table_id=table.id,
                encoding={
                    "x": decision.x_key,
                    "y": decision.y_key,
                    "y_format": format_map[decision.y_format],
                },
                data=result.rows,
            )
        ]

    @staticmethod
    def _kpis_from_agent(
        result: QueryResult,
        decision: AgentPresentationDecision,
        policy: PresentationPolicy,
    ) -> list[KpiSpec]:
        if not policy.include_kpi or not result.rows or not decision.kpi_key:
            return []
        value = result.rows[0].get(decision.kpi_key)
        if value is None:
            return []
        return [
            KpiSpec(
                id="kpi_1",
                title=decision.kpi_title or COLUMN_LABELS.get(decision.kpi_key, decision.kpi_key),
                value=value,
                unit=decision.kpi_unit,
            )
        ]

    @staticmethod
    def _answer_from_agent(
        output: AgentRunOutput,
        policy: PresentationPolicy,
        result: QueryResult,
        images: list[ImageSpec],
    ) -> str | None:
        structured_only = policy.include_kpi or (
            policy.include_table and not policy.include_chart and not policy.include_images
        )
        if structured_only and not policy.include_text:
            return None
        if policy.include_images:
            if not images:
                return "查詢到拍品，但目前沒有可顯示的圖片。"
            if len(images) == 1:
                row = result.rows[0]
                title = str(row.get("title_zh") or "拍品")
                price = row.get("sold_price")
                if isinstance(price, (int, float)):
                    return f"「{title}」圖片如下，成交價 RMB {price:,.0f}。"
                return f"「{title}」圖片如下。"
            return f"以下顯示 {len(images)} 件符合條件的拍品圖片。"
        if not output.answer:
            return None
        first_line = " ".join(part.strip() for part in output.answer.splitlines() if part.strip())
        return first_line[:240] if first_line else None

    @staticmethod
    def _conversation_content(response: ChatResponse) -> str:
        """Persist compact structured evidence so pronouns and short follow-ups work."""
        blocks: list[dict[str, object]] = []
        for block in response.blocks:
            data = dict(block.data)
            if block.type == "table":
                data["rows"] = list(data.get("rows") or [])[:20]
            if block.type == "chart":
                data["data"] = list(data.get("data") or [])[:20]
            blocks.append({"type": block.type, "title": block.title, "data": data})
        payload = {"answer": response.answer, "blocks": blocks, "error": response.error.model_dump() if response.error else None}
        return "上一輪結構化回答：" + json.dumps(payload, ensure_ascii=False, default=str)

    def _response(
        self,
        answer: str,
        conversation_id: str,
        request: ChatRequest,
        request_id: str,
        result: QueryResult,
        tables: list[TableResult],
        charts: list[ChartSpec],
        intent: QueryIntent,
        decision: AgentPresentationDecision,
        trace_sink: TraceSink | None = None,
        user: UserContext | None = None,
        plan: PlanPolicy | None = None,
        used_today: int = 0,
    ) -> ChatResponse:
        user = user or UserContext(user_id="guest:anonymous", plan_id="guest", authenticated=False)
        plan = plan or get_plan_policy(user.plan_id)
        policy = policy_from_agent(decision, plan, request.response_options)
        result = self._normalize_percentages(self._limit_result(result, policy.max_items))
        tables = [self._table(result, "table_1", intent.title, request=request)]
        representative_lots = self._representative_lots(result) if intent.key == "lot_detail" else []
        images = (self._images(result, request) if intent.key == "lot_detail" else [])[:policy.max_images]
        charts = [chart.model_copy(update={"data": result.rows}) for chart in charts] if policy.include_chart else []
        kpis = self._kpis_from_agent(result, decision, policy)
        mock_output = AgentRunOutput(answer=answer, presentation=decision)
        rendered_answer = self._answer_from_agent(mock_output, policy, result, images)
        warnings: list[str] = []
        if result.truncated:
            warnings.append("結果已達到回傳筆數上限。")
        trace = [
            TraceStep(stage="scope", label="確認問題範圍", detail="問題已通過收藏品／藝術品拍賣資料範圍檢查。"),
            TraceStep(stage="skills", label="Mock 分析工作流", detail="離線測試模式，不代表真實 Agent Skill 呼叫。"),
            TraceStep(stage="sql", label="產生唯讀查詢", detail=result.sql),
            TraceStep(stage="query", label="查詢完成", detail=f"回傳 {len(result.rows)} 筆資料。"),
            TraceStep(stage="answer", label="整理答案", detail="已依回傳策略整理必要內容。"),
        ]
        for step in trace:
            self._emit_trace(trace_sink, step)
        debug_enabled = request.mode == "debug" or request.response_options.include_trace is True or request.response_options.include_sql is True
        return ChatResponse(
            answer=rendered_answer,
            conversation_id=conversation_id,
            blocks=build_blocks(tables, charts, images, policy, kpis),
            debug=(
                DebugPayload(
                    skills=[],
                    trace=trace,
                    sql=[result.sql],
                )
                if debug_enabled
                else None
            ),
            tables=tables,
            charts=charts if request.response_options.include_charts else [],
            representative_lots=representative_lots,
            images=images,
            sql=result.sql,
            sources=[SourceSpec(type="dataset", table="auction_lots", description="2020–2025 模擬拍賣資料")],
            warnings=warnings,
            disclosure=DISCLOSURE,
            metadata={
                "mode": "mock",
                "model": "deterministic-mock",
                "sample_size": len(result.rows),
                "request_id": request_id,
                "query_truncated": result.truncated,
                "intent": intent.key,
                "plan": plan.plan_id,
                "plan_label": plan.label,
                "usage_used_today": used_today,
                "usage_remaining_today": (
                    max(0, plan.daily_questions - used_today)
                    if plan.daily_questions is not None
                    else None
                ),
                "presentation": {
                    "text": rendered_answer is not None,
                    "table": policy.include_table,
                    "chart": policy.include_chart,
                    "images": policy.include_images,
                    "kpi": policy.include_kpi,
                },
            },
        )

    @staticmethod
    def _mock_presentation(
        intent: QueryIntent,
        request: ChatRequest,
        result: QueryResult,
    ) -> AgentPresentationDecision:
        """Offline-only renderer plan used by deterministic smoke tests."""
        options = request.response_options
        formats: list[str]
        wants_image = options.include_images is True or any(
            token in request.message for token in ("圖片", "照片", "圖像")
        )
        wants_chart = options.include_charts is True or intent.chart_type is not None and intent.year_grouped
        wants_kpi = intent.key == "sale_rate" and len(result.rows) == 1
        if wants_image:
            formats = ["image"]
        elif wants_kpi:
            formats = ["kpi"]
        elif wants_chart:
            formats = ["chart"]
        else:
            formats = ["table"]
        if options.include_tables is True and "table" not in formats:
            formats.insert(0, "table")
        return AgentPresentationDecision(
            formats=formats[:2],  # type: ignore[arg-type]
            item_count=max(1, len(result.rows)),
            chart_type=intent.chart_type if "chart" in formats else None,  # type: ignore[arg-type]
            x_key=intent.chart_x if "chart" in formats else None,
            y_key=intent.chart_y if "chart" in formats else None,
            y_format=("percent" if intent.chart_y == "sale_rate" else "number") if "chart" in formats else None,
            kpi_key="sale_rate" if "kpi" in formats else None,
            kpi_title="成交率" if "kpi" in formats else None,
            kpi_unit="%" if "kpi" in formats else None,
            column_labels=[],
        )

    @staticmethod
    def _summarize(intent: QueryIntent, result: QueryResult) -> str:
        rows = result.rows
        if not rows:
            return "目前查不到符合條件的資料。"
        if intent.key in {"sale_rate", "annual_sale_rate", "house_ranking", "artist_ranking"}:
            top = max(rows, key=lambda row: float(row.get("sale_rate") or 0))
            label = top.get("category") or top.get("auction_house") or top.get("artist_name") or top.get("year")
            return f"目前資料中，{label}的成交率最高，為 {top.get('sale_rate')}%。樣本數為 {top.get('sample_size', '各列不同')}。"
        if intent.key in {"sales", "annual_sales"}:
            total = sum(float(row.get("total_sold_price") or 0) for row in rows)
            top = max(rows, key=lambda row: float(row.get("total_sold_price") or 0))
            label = top.get("category") or top.get("year")
            return f"只計入成交品後，合計成交總額約 RMB {total:,.0f}；其中 {label}最高，約 RMB {float(top.get('total_sold_price') or 0):,.0f}。"
        if intent.key == "status":
            summary = "、".join(f"{row['sale_status']} {row['percentage']}%" for row in rows)
            return f"成交狀態分布為：{summary}。"
        if intent.key == "counts":
            total = sum(int(row.get("row_count") or 0) for row in rows)
            return f"目前符合條件的拍品共有 {total:,} 筆。"
        if intent.key == "estimate":
            top = rows[0]
            return f"成交平均價最高的是「{top.get('category')}」，約 RMB {float(top.get('average_sold_price') or 0):,.0f}。"
        if intent.key == "lot_detail":
            return f"找到 {len(rows)} 件符合條件的拍品；圖片與詳細頁連結已放在結構化結果中。"
        total = sum(int(row.get("row_count") or 0) for row in rows)
        return f"目前資料庫包含 {len(rows)} 個資料表，列數合計 {total:,}。"

    @staticmethod
    def _table(
        result: QueryResult,
        table_id: str,
        title: str,
        request: ChatRequest | None = None,
        agent_labels: dict[str, str] | None = None,
        agent_types: dict[str, str] | None = None,
    ) -> TableResult:
        rows = [dict(row) for row in result.rows]
        has_lot_ids = any(row.get("lot_id") for row in rows)
        if has_lot_ids:
            for index, row in enumerate(rows, 1):
                lot_id = row.get("lot_id")
                if lot_id:
                    row.setdefault("detail_url", f"/ui/lots/{lot_id}")
                    row.setdefault("api_url", f"/api/lots/{lot_id}")
                    row.setdefault("rank", index)

        visible_columns = list(result.columns)
        if has_lot_ids:
            # Technical identifiers remain available in every row for routing,
            # but only this product-approved subset is rendered as table columns.
            aliases = (
                (("rank", "排名"),),
                (("title_zh", "拍品"), ("拍品", "拍品"), ("title", "拍品")),
                (("category", "類別"), ("類別", "類別")),
                (
                    ("era_or_artist", "年代／作者"),
                    ("作者_年代", "年代／作者"),
                    ("artist_name", "年代／作者"),
                    ("author", "年代／作者"),
                ),
                (
                    ("sold_price", "成交價"),
                    ("成交價_RMB", "成交價"),
                    ("成交價", "成交價"),
                ),
                (("auction_house", "拍賣公司"), ("公司", "拍賣公司"), ("拍賣公司", "拍賣公司")),
                (("auction_date", "拍賣日期"), ("拍賣日期", "拍賣日期")),
            )
            visible_columns = []
            column_labels: dict[str, str] = {}
            available = set(result.columns) | {"rank"}
            for alternatives in aliases:
                match = next(((key, label) for key, label in alternatives if key in available), None)
                if match:
                    visible_columns.append(match[0])
                    column_labels[match[0]] = match[1]
        else:
            unique_columns: list[str] = []
            seen_value_vectors: set[tuple[str, ...]] = set()
            for column in visible_columns:
                vector = tuple(
                    json.dumps(row.get(column), ensure_ascii=False, sort_keys=True, default=str)
                    for row in rows
                )
                if vector in seen_value_vectors:
                    continue
                seen_value_vectors.add(vector)
                unique_columns.append(column)
            visible_columns = unique_columns
            supplied_labels = agent_labels or {}
            column_labels = {
                column: supplied_labels.get(column, COLUMN_LABELS.get(column, column))
                for column in visible_columns
            }

        columns = [
            ColumnSpec(
                key=column,
                label=column_labels.get(column, column),
                type=(agent_types or {}).get(column, "number" if column == "rank" else _infer_type(rows, column)),
            )
            for column in visible_columns
        ]
        if has_lot_ids:
            public_keys = [*visible_columns, "lot_id", "detail_url", "api_url"]
            rows = [
                {key: row.get(key) for key in public_keys if key in row}
                for row in rows
            ]
        return TableResult(id=table_id, title=title, columns=columns, rows=rows, row_count=len(rows))

    def _enrich_lot_result(self, result: QueryResult) -> QueryResult:
        """Deterministically fill the approved public lot fields by lot_id."""
        lot_ids = [
            str(row.get("lot_id"))
            for row in result.rows
            if row.get("lot_id") and re.fullmatch(r"LOT-[0-9A-F]{12}", str(row.get("lot_id")))
        ]
        required = (
            "title_zh",
            "category",
            "era_or_artist",
            "sold_price",
            "auction_house",
            "auction_date",
        )
        if not lot_ids or all(all(key in row for key in required) for row in result.rows):
            return result

        unique_ids = list(dict.fromkeys(lot_ids))
        quoted_ids = ", ".join(f"'{lot_id}'" for lot_id in unique_ids)
        lookup = self.database.query(
            f"""
            SELECT lot_id, title_zh, category, era_or_artist, sold_price, auction_house, auction_date
            FROM auction_lots
            WHERE lot_id IN ({quoted_ids})
            LIMIT {len(unique_ids)}
            """,
            max_rows=max(1, len(unique_ids)),
            allowed_tables=frozenset({"auction_lots"}),
        )
        by_id = {str(row["lot_id"]): row for row in lookup.rows}
        enriched_rows: list[dict] = []
        for original in result.rows:
            row = dict(original)
            reference = by_id.get(str(row.get("lot_id")), {})
            for key in required:
                if row.get(key) is None and reference.get(key) is not None:
                    row[key] = reference[key]
            enriched_rows.append(row)
        columns = list(result.columns)
        for key in required:
            if key not in columns and any(key in row for row in enriched_rows):
                columns.append(key)
        return QueryResult(
            sql=result.sql,
            columns=columns,
            rows=enriched_rows,
            truncated=result.truncated,
        )

    @staticmethod
    def _kpis_for_result(result: QueryResult) -> list[KpiSpec]:
        """Build a KPI only for an explicit single-metric presentation request."""
        if len(result.rows) != 1:
            return []
        row = result.rows[0]
        candidates = (
            (("sale_rate", "sell_through_rate_pct", "成交率", "成交比例"), "成交率", "%"),
            (("total_sold_price", "total_sold_price_rmb", "成交總額", "總成交額"), "成交總額", "RMB"),
        )
        for keys, title, unit in candidates:
            for key in keys:
                value = row.get(key)
                if value is not None:
                    return [KpiSpec(id="kpi_1", title=title, value=value, unit=unit)]
        return []

    @staticmethod
    def _representative_lots(result: QueryResult) -> list[RepresentativeLot]:
        lots: list[RepresentativeLot] = []
        for row in result.rows:
            if not row.get("lot_id") or not row.get("title_zh") or not row.get("category"):
                continue
            lots.append(
                RepresentativeLot(
                    lot_id=str(row["lot_id"]),
                    title_zh=str(row["title_zh"]),
                    category=str(row["category"]),
                    auction_date=str(row.get("auction_date") or ""),
                    image_url=str(row["image_url"]) if row.get("image_url") else None,
                )
            )
        return lots

    @staticmethod
    def _images(result: QueryResult, request: ChatRequest) -> list[ImageSpec]:
        if request.response_options.include_images is False:
            return []
        images: list[ImageSpec] = []
        for row in result.rows:
            url = row.get("image_url")
            if not url:
                continue
            images.append(
                ImageSpec(
                    lot_id=str(row["lot_id"]) if row.get("lot_id") else None,
                    url=str(url),
                    detail_url=(f"/ui/lots/{row['lot_id']}" if row.get("lot_id") else None),
                    api_url=(f"/api/lots/{row['lot_id']}" if row.get("lot_id") else None),
                    source="故宮 Open Data 圖片欄位",
                    source_url="https://digitalarchive.npm.gov.tw/opendata/",
                    caption=f"{row.get('title_zh', '拍品')}（{row.get('lot_id', '')}）",
                    disclosure="圖片來自故宮開放資料；拍賣公司、價格與成交狀態為本專案模擬欄位。",
                )
            )
        return images

    @staticmethod
    def _charts_for_openai(
        results: list[QueryResult],
        tables: list[TableResult],
        request: ChatRequest,
        enabled: bool | None = None,
    ) -> list[ChartSpec]:
        if enabled is None:
            enabled = request.response_options.include_charts is True
        if not enabled or not results:
            return []
        result = results[0]
        columns = set(result.columns)
        year_column = _first_column(columns, ("year", "年度", "年份", "auction_year"), contains=("year", "年度", "年份"))
        category_column = _first_column(columns, ("category", "類別", "分類"))
        rate_column = _first_column(columns, ("sale_rate", "成交率", "成交比例"), contains=("rate", "成交率"))
        total_column = _first_column(columns, ("total_sold_price", "成交總額", "總成交額"), contains=("sold_price", "成交額"))
        if year_column and rate_column:
            return [ChartSpec(id="chart_1", type="line", title="年度成交率", data_table_id=tables[0].id, encoding={"x": year_column, "y": rate_column, "y_format": "0.00%"}, data=result.rows)]
        if category_column and rate_column:
            return [ChartSpec(id="chart_1", type="bar", title="成交率比較", data_table_id=tables[0].id, encoding={"x": category_column, "y": rate_column, "y_format": "0.00%"}, data=result.rows)]
        if category_column and total_column:
            return [ChartSpec(id="chart_1", type="bar", title="成交總額比較", data_table_id=tables[0].id, encoding={"x": category_column, "y": total_column, "y_format": "RMB"}, data=result.rows)]
        return []

    @staticmethod
    def _emit_trace(trace_sink: TraceSink | None, step: TraceStep) -> None:
        if trace_sink is not None:
            trace_sink(step)


def _infer_type(rows: list[dict], column: str) -> str:
    if column in {"year", "auction_year", "年份", "年度"}:
        return "year"
    if column in {
        "sale_rate",
        "sell_through_rate",
        "sell_through_rate_pct",
        "sale_rate_percent",
        "percentage",
        "成交率",
        "成交比例",
        "比例",
    }:
        return "percent"
    for row in rows:
        value = row.get(column)
        if isinstance(value, bool):
            return "boolean"
        if isinstance(value, (int, float)):
            return "number"
        if isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}", value):
            return "date"
        if value is not None:
            return "string"
    return "string"


def _first_column(columns: set[str], exact: tuple[str, ...], contains: tuple[str, ...] = ()) -> str | None:
    for candidate in exact:
        if candidate in columns:
            return candidate
    for column in columns:
        if any(token.lower() in column.lower() for token in contains):
            return column
    return None

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ResponseOptions(BaseModel):
    """Backward-compatible per-request overrides; normal callers can omit this."""

    include_sql: bool | None = None
    include_charts: bool | None = None
    include_images: bool | None = None
    include_tables: bool | None = None
    include_trace: bool | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4_000)
    conversation_id: str | None = Field(default=None, max_length=128)
    mode: Literal["normal", "debug"] = "normal"
    stream: bool = False
    response_options: ResponseOptions = Field(default_factory=ResponseOptions)


class ErrorPayload(BaseModel):
    code: str
    message: str
    retryable: bool = False
    request_id: str | None = None


class ColumnSpec(BaseModel):
    key: str
    label: str
    type: str


class TableResult(BaseModel):
    id: str
    title: str
    columns: list[ColumnSpec]
    rows: list[dict[str, Any]]
    row_count: int


class ChartSpec(BaseModel):
    id: str
    type: Literal["bar", "line"]
    title: str
    data_table_id: str
    encoding: dict[str, Any]
    # Self-contained rows let a chart render even when the table block is
    # intentionally hidden by the response policy.
    data: list[dict[str, Any]] = Field(default_factory=list)


class SourceSpec(BaseModel):
    type: str
    table: str | None = None
    description: str
    url: str | None = None


class RepresentativeLot(BaseModel):
    lot_id: str
    title_zh: str
    category: str
    auction_date: str
    image_url: str | None = None


class ImageSpec(BaseModel):
    lot_id: str | None = None
    url: str
    detail_url: str | None = None
    api_url: str | None = None
    source: str
    source_url: str
    caption: str
    disclosure: str


class LotItem(BaseModel):
    """Stable public representation used by home cards and detail links."""

    lot_id: str
    title_zh: str
    category: str
    subcategory: str | None = None
    era_or_artist: str
    artist_name: str | None = None
    era_name: str | None = None
    auction_house: str
    auction_event: str
    auction_date: str
    auction_location: str
    lot_number: str
    size_text: str
    estimate_low: int | float | None = None
    estimate_high: int | float | None = None
    sold_price: int | float | None = None
    currency: str
    sale_status: str
    image_url: str | None = None
    detail_url: str
    api_url: str


class CategorySummary(BaseModel):
    category: str
    total_lots: int
    sold_lots: int
    sell_through_rate_pct: float
    total_sold_price_rmb: int | float


class HomeResponse(BaseModel):
    schema_version: str = "1.0"
    market_summary: dict[str, int | float]
    recent_sales: list[LotItem]
    top_sales: list[LotItem]
    top_categories: list[CategorySummary]
    disclosure: str


class LotListResponse(BaseModel):
    """Stable list contract for category and sorted browsing pages."""

    schema_version: str = "1.0"
    items: list[LotItem]
    total: int
    limit: int
    offset: int
    filters: dict[str, str | None]
    sort: Literal["recent", "price_desc"]
    disclosure: str


class LotDetailResponse(BaseModel):
    schema_version: str = "1.0"
    lot: LotItem
    related_lots: list[LotItem] = Field(default_factory=list)
    links: dict[str, str]
    disclosure: str


class TraceStep(BaseModel):
    """User-visible audit event, never hidden chain-of-thought."""

    stage: str
    label: str
    detail: str | None = None
    status: Literal["done", "warning", "blocked"] = "done"


class ContentBlock(BaseModel):
    """Stable renderer contract for the frontend."""

    id: str
    type: Literal["table", "chart", "image", "kpi"]
    title: str
    data: dict[str, Any]


class KpiSpec(BaseModel):
    id: str
    title: str
    value: int | float | str
    unit: str | None = None


class AgentColumnLabel(BaseModel):
    key: str = Field(description="Exact SQL result column key.")
    label: str = Field(description="Clear Traditional Chinese label shown to end users.")


class AgentPresentationDecision(BaseModel):
    """Semantic presentation plan produced by the main Agent.

    The backend validates and enforces this object; it never infers presentation
    intent from keywords in the user's message.
    """

    formats: list[Literal["text", "table", "chart", "image", "kpi"]] = Field(
        min_length=1,
        max_length=2,
        description="Visible response formats. Use two only when the user explicitly asks for both.",
    )
    item_count: int = Field(
        ge=1,
        le=500,
        description="Number of rows, images, or chart points the user semantically requested.",
    )
    chart_type: Literal["bar", "line"] | None
    x_key: str | None = Field(description="Exact SQL result column used for the chart x axis.")
    y_key: str | None = Field(description="Exact SQL result column used for the chart y axis.")
    y_format: Literal["number", "percent", "rmb"] | None
    kpi_key: str | None = Field(description="Exact SQL result column containing the KPI value.")
    kpi_title: str | None
    kpi_unit: str | None
    column_labels: list[AgentColumnLabel] = Field(
        description="Traditional Chinese display labels for every SQL result column used by a visible table or chart."
    )


class AgentRunOutput(BaseModel):
    """Strict final output from the main Agent after it has used its tools."""

    answer: str | None = Field(
        description=(
            "One concise Traditional Chinese conclusion for text/chart/image. "
            "Table or KPI defaults to null unless formats explicitly also contains text."
        ),
    )
    presentation: AgentPresentationDecision


class DebugPayload(BaseModel):
    skills: list[dict[str, Any]] = Field(default_factory=list)
    trace: list[TraceStep] = Field(default_factory=list)
    sql: list[str] = Field(default_factory=list)


class ChatResponse(BaseModel):
    schema_version: str = "1.0"
    conversation_id: str
    answer: str | None = None
    blocks: list[ContentBlock] = Field(default_factory=list)
    debug: DebugPayload | None = None
    sources: list[SourceSpec] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    disclosure: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    error: ErrorPayload | None = None

    # Internal compatibility properties are excluded from the public JSON.
    # Existing backend tests can still inspect the normalized values directly.
    tables: list[TableResult] = Field(default_factory=list, exclude=True)
    charts: list[ChartSpec] = Field(default_factory=list, exclude=True)
    representative_lots: list[RepresentativeLot] = Field(default_factory=list, exclude=True)
    images: list[ImageSpec] = Field(default_factory=list, exclude=True)
    trace: list[TraceStep] = Field(default_factory=list, exclude=True)
    sql: str | None = Field(default=None, exclude=True)

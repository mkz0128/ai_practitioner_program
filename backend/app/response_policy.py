from __future__ import annotations

from dataclasses import dataclass

from .plans import PlanPolicy
from .schemas import (
    AgentPresentationDecision,
    ChartSpec,
    ContentBlock,
    ImageSpec,
    KpiSpec,
    ResponseOptions,
    TableResult,
)


@dataclass(frozen=True)
class PresentationPolicy:
    """Validated renderer policy derived from the Agent's semantic decision."""

    include_text: bool
    include_table: bool
    include_chart: bool
    include_images: bool
    include_kpi: bool
    max_items: int
    max_images: int


def policy_from_agent(
    decision: AgentPresentationDecision,
    plan: PlanPolicy,
    options: ResponseOptions,
) -> PresentationPolicy:
    """Apply server entitlements and explicit API overrides to an Agent plan.

    No natural-language parsing happens here. The model owns semantic routing;
    this layer only validates product capabilities and account limits.
    """

    formats = set(decision.formats)
    if options.include_tables is not None:
        _set_format(formats, "table", options.include_tables)
    if options.include_charts is not None:
        _set_format(formats, "chart", options.include_charts)
    if options.include_images is not None:
        _set_format(formats, "image", options.include_images)

    if "chart" in formats and not plan.allow_charts:
        formats.remove("chart")
        formats.add("table")
    if "image" in formats and not plan.allow_images:
        formats.remove("image")
        formats.add("table")

    max_items = min(decision.item_count, plan.max_rows)
    return PresentationPolicy(
        include_text="text" in formats,
        include_table="table" in formats,
        include_chart="chart" in formats,
        include_images="image" in formats,
        include_kpi="kpi" in formats,
        max_items=max_items,
        max_images=min(max_items, plan.max_images),
    )


def _set_format(formats: set[str], name: str, enabled: bool) -> None:
    if enabled:
        formats.add(name)
    else:
        formats.discard(name)


def build_blocks(
    tables: list[TableResult],
    charts: list[ChartSpec],
    images: list[ImageSpec],
    policy: PresentationPolicy,
    kpis: list[KpiSpec] | None = None,
) -> list[ContentBlock]:
    blocks: list[ContentBlock] = []
    if policy.include_table:
        for table in tables:
            blocks.append(ContentBlock(id=table.id, type="table", title=table.title, data=table.model_dump()))
    if policy.include_chart:
        for chart in charts:
            blocks.append(ContentBlock(id=chart.id, type="chart", title=chart.title, data=chart.model_dump()))
    if policy.include_images and images:
        blocks.append(
            ContentBlock(
                id="images_1",
                type="image",
                title="拍品圖片",
                data={"items": [image.model_dump() for image in images]},
            )
        )
    if policy.include_kpi and kpis:
        for kpi in kpis:
            blocks.append(ContentBlock(id=kpi.id, type="kpi", title=kpi.title, data=kpi.model_dump()))
    return blocks

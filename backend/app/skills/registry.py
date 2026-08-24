from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal


SkillId = Literal[
    "analysis-intake",
    "dataset-scan",
    "query-crafting",
    "analysis-qa",
    "visual-storytelling",
    "dashboard-prototype",
]


@dataclass(frozen=True)
class SkillDefinition:
    """A workflow the main Agent can load semantically through a tool call."""

    id: SkillId
    name: str
    purpose: str
    instructions: str
    outputs: tuple[str, ...]

    def as_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload.pop("instructions", None)
        return payload


SKILL_REGISTRY: tuple[SkillDefinition, ...] = (
    SkillDefinition(
        id="analysis-intake",
        name="分析問題接收",
        purpose="把自然語言問題整理成可執行的指標、維度、篩選、時間範圍與輸出需求。",
        instructions=(
            "先用完整語意與對話上下文重述問題。確認指標、資料粒度、時間範圍、"
            "篩選條件、排序或名次、使用者要求的筆數，以及期望的展示形式。短追問必須"
            "繼承上一輪仍有效的指標與對象；不得用單一字詞或固定題目模板判斷。若問題已"
            "足以查詢，不要要求非必要條件。"
        ),
        outputs=("question_scope", "metric", "dimensions", "filters", "presentation"),
    ),
    SkillDefinition(
        id="dataset-scan",
        name="資料集檢查",
        purpose="確認資料粒度、完整性、來源、涵蓋期間與可能影響結論的資料問題。",
        instructions=(
            "先確認一列代表什麼，再檢查查詢需要的欄位、NULL 規則、合法值、主外鍵與"
            "資料涵蓋期間。區分故宮開放資料欄位與本專案模擬拍賣欄位。查無資料時不得"
            "捏造，也不得把空表當成答案。"
        ),
        outputs=("catalog", "coverage", "provenance", "warnings"),
    ),
    SkillDefinition(
        id="query-crafting",
        name="查詢規劃",
        purpose="根據資料字典與問題語意產生單一、安全、唯讀且可驗證的 DuckDB SQL。",
        instructions=(
            "讀取資料字典後才寫 SQL。只能使用存在的資料表與欄位，且只能產生一個"
            "SELECT 或 WITH 查詢。文字條件必須使用 allowed_values 原值。成交率預設為"
            "成交件數除以全部拍品數，並以 0–100 的百分比數值回傳，四捨五入至小數點後兩位。"
            "排名拍品必須回傳 lot_id、title_zh、category、"
            "era_or_artist、sold_price、auction_house、auction_date；圖片結果另須回傳"
            "image_url。派生指標優先使用 year、total_lots、sold_lots、sell_through_rate_pct、"
            "total_sold_price_rmb、avg_sold_price_rmb、max_sold_price_rmb 等穩定別名。"
            "SQL 的 LIMIT/OFFSET 必須符合問題的語意、名次與數量。"
        ),
        outputs=("sql", "filters", "grain", "bounded_query"),
    ),
    SkillDefinition(
        id="analysis-qa",
        name="分析檢閱",
        purpose="檢查分母、狀態、樣本數、NULL、排序與模擬資料揭露。",
        instructions=(
            "在回答前檢查指標定義、分母、篩選、日期範圍、排序方向、名次、筆數與 NULL。"
            "確認結論只能來自工具回傳結果；不得把故宮圖片來源誤說成真實拍賣成交資料。"
            "不得重複選取相同計算結果再只換欄位別名。查無結果時應明確揭露資料涵蓋期間。"
        ),
        outputs=("quality_notes", "sample_size", "disclosure"),
    ),
    SkillDefinition(
        id="visual-storytelling",
        name="視覺敘事",
        purpose="依問題語意選擇文字、KPI、表格、圖表、圖片或使用者明確要求的組合。",
        instructions=(
            "單一指標適合 KPI；排名與逐筆清單適合表格；時間變化適合折線圖；類別比較"
            "適合長條圖；拍品照片要求適合圖片。只有使用者明確要求兩種格式時才混合。"
            "圖片的 item_count 必須反映單數、多數、明確數量或上一輪所指涉的拍品集合。"
            "不要在文字答案重複結構化 block 已完整呈現的資料。"
        ),
        outputs=("formats", "item_count", "chart_encoding", "narrative"),
    ),
    SkillDefinition(
        id="dashboard-prototype",
        name="儀表板回傳",
        purpose="把分析結果整理為前端可直接渲染的穩定 JSON 契約。",
        instructions=(
            "只能選擇 text、table、chart、image、kpi 五種既有格式。格式與數量透過"
            "結構化輸出傳給後端，不得輸出 Markdown 表格、SQL、lot_id、image_url 或"
            "自訂 ECharts JSON 到文字答案。所有可見查詢欄位都必須在 column_labels 提供清楚的"
            "繁體中文名稱。table 與 kpi 預設 answer 應為 null；只有 formats 明確也包含"
            "text 時才可加一句結論。chart 與 image 最多保留一句結論。"
        ),
        outputs=("answer", "formats", "item_count", "frontend_contract"),
    ),
)


_SKILLS_BY_ID: dict[str, SkillDefinition] = {skill.id: skill for skill in SKILL_REGISTRY}


def get_skill(skill_id: SkillId) -> SkillDefinition:
    return _SKILLS_BY_ID[skill_id]


def skill_catalog_for_agent() -> str:
    return "\n".join(f"- {skill.id}: {skill.name} — {skill.purpose}" for skill in SKILL_REGISTRY)

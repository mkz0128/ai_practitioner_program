from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException

from .data_access import ReadOnlyDuckDB
from .schemas import CategorySummary, HomeResponse, LotDetailResponse, LotItem, LotListResponse


LOT_ID_PATTERN = re.compile(r"^LOT-[0-9A-F]{12}$")
HOME_LIMIT = 8
DISCLOSURE = "拍品、成交價格與成交狀態為本專案模擬資料；圖片欄位來自故宮開放資料。"
VALID_CATEGORIES = frozenset({"法書", "陶瓷器", "玉器", "繪畫", "銅器"})
VALID_SORTS = frozenset({"recent", "price_desc"})


LOT_COLUMNS = """
    lot_id, category, subcategory, title_zh, era_or_artist, artist_name, era_name,
    auction_house, auction_event, auction_date, auction_location, lot_number,
    size_text, estimate_low, estimate_high, sold_price, currency, sale_status,
    image_url
"""


def _detail_url(lot_id: str) -> str:
    return f"/ui/lots/{lot_id}"


def _api_url(lot_id: str) -> str:
    return f"/api/lots/{lot_id}"


def _lot_item(row: dict[str, Any]) -> LotItem:
    lot_id = str(row["lot_id"])
    return LotItem(
        lot_id=lot_id,
        title_zh=str(row.get("title_zh") or ""),
        category=str(row.get("category") or ""),
        subcategory=row.get("subcategory"),
        era_or_artist=str(row.get("era_or_artist") or ""),
        artist_name=row.get("artist_name"),
        era_name=row.get("era_name"),
        auction_house=str(row.get("auction_house") or ""),
        auction_event=str(row.get("auction_event") or ""),
        auction_date=str(row.get("auction_date") or ""),
        auction_location=str(row.get("auction_location") or ""),
        lot_number=str(row.get("lot_number") or ""),
        size_text=str(row.get("size_text") or ""),
        estimate_low=row.get("estimate_low"),
        estimate_high=row.get("estimate_high"),
        sold_price=row.get("sold_price"),
        currency=str(row.get("currency") or "RMB"),
        sale_status=str(row.get("sale_status") or ""),
        image_url=str(row["image_url"]) if row.get("image_url") else None,
        detail_url=_detail_url(lot_id),
        api_url=_api_url(lot_id),
    )


def _query_lots(database: ReadOnlyDuckDB, sql: str, max_rows: int = HOME_LIMIT) -> list[LotItem]:
    result = database.query(
        sql,
        max_rows=max_rows,
        allowed_tables=frozenset({"auction_lots"}),
    )
    return [_lot_item(row) for row in result.rows]


def home_response(database: ReadOnlyDuckDB) -> HomeResponse:
    recent_sales = _query_lots(
        database,
        f"""
        SELECT {LOT_COLUMNS}
        FROM auction_lots
        WHERE sale_status = '成交'
        ORDER BY auction_date DESC, lot_id
        LIMIT {HOME_LIMIT}
        """,
    )
    top_sales = _query_lots(
        database,
        f"""
        SELECT {LOT_COLUMNS}
        FROM auction_lots
        WHERE sale_status = '成交' AND sold_price IS NOT NULL
        ORDER BY sold_price DESC, auction_date DESC, lot_id
        LIMIT {HOME_LIMIT}
        """,
    )
    summary_result = database.query(
        """
        SELECT
            COUNT(*) AS total_lots,
            COUNT(*) FILTER (WHERE sale_status = '成交') AS sold_lots,
            ROUND(COUNT(*) FILTER (WHERE sale_status = '成交') * 100.0 / NULLIF(COUNT(*), 0), 2)
                AS sell_through_rate_pct,
            COALESCE(SUM(sold_price) FILTER (WHERE sale_status = '成交'), 0)
                AS total_sold_price_rmb
        FROM auction_lots
        """,
        max_rows=1,
        allowed_tables=frozenset({"auction_lots"}),
    )
    category_result = database.query(
        """
        SELECT
            category,
            COUNT(*) AS total_lots,
            COUNT(*) FILTER (WHERE sale_status = '成交') AS sold_lots,
            ROUND(COUNT(*) FILTER (WHERE sale_status = '成交') * 100.0 / NULLIF(COUNT(*), 0), 2)
                AS sell_through_rate_pct,
            COALESCE(SUM(sold_price) FILTER (WHERE sale_status = '成交'), 0)
                AS total_sold_price_rmb
        FROM auction_lots
        GROUP BY category
        ORDER BY sold_lots DESC, total_sold_price_rmb DESC, category
        LIMIT 5
        """,
        max_rows=5,
        allowed_tables=frozenset({"auction_lots"}),
    )
    summary = summary_result.rows[0] if summary_result.rows else {}
    return HomeResponse(
        market_summary={
            "total_lots": int(summary.get("total_lots") or 0),
            "sold_lots": int(summary.get("sold_lots") or 0),
            "sell_through_rate_pct": float(summary.get("sell_through_rate_pct") or 0),
            "total_sold_price_rmb": float(summary.get("total_sold_price_rmb") or 0),
        },
        recent_sales=recent_sales,
        top_sales=top_sales,
        top_categories=[CategorySummary(**row) for row in category_result.rows],
        disclosure=DISCLOSURE,
    )


def lot_list_response(
    database: ReadOnlyDuckDB,
    *,
    category: str | None,
    sort: str,
    limit: int,
    offset: int,
) -> LotListResponse:
    if category is not None and category not in VALID_CATEGORIES:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_CATEGORY", "message": "不支援的拍品類別。"},
        )
    if sort not in VALID_SORTS:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_SORT", "message": "sort 只支援 recent 或 price_desc。"},
        )

    category_filter = ""
    if category is not None:
        escaped_category = category.replace("'", "''")
        category_filter = f" AND category = '{escaped_category}'"
    order_by = (
        "sold_price DESC NULLS LAST, auction_date DESC, lot_id"
        if sort == "price_desc"
        else "auction_date DESC, lot_id"
    )
    count_result = database.query(
        f"""
        SELECT COUNT(*) AS total
        FROM auction_lots
        WHERE sale_status = '成交'{category_filter}
        """,
        max_rows=1,
        allowed_tables=frozenset({"auction_lots"}),
    )
    items = _query_lots(
        database,
        f"""
        SELECT {LOT_COLUMNS}
        FROM auction_lots
        WHERE sale_status = '成交'{category_filter}
        ORDER BY {order_by}
        LIMIT {limit} OFFSET {offset}
        """,
        max_rows=limit,
    )
    return LotListResponse(
        items=items,
        total=int(count_result.rows[0]["total"] if count_result.rows else 0),
        limit=limit,
        offset=offset,
        filters={"category": category, "sale_status": "成交"},
        sort=sort,
        disclosure=DISCLOSURE,
    )


def lot_detail_response(database: ReadOnlyDuckDB, lot_id: str) -> LotDetailResponse:
    if not LOT_ID_PATTERN.fullmatch(lot_id):
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_LOT_ID", "message": "lot_id 格式不正確。"},
        )
    escaped_lot_id = lot_id.replace("'", "''")
    result = database.query(
        f"""
        SELECT {LOT_COLUMNS}
        FROM auction_lots
        WHERE lot_id = '{escaped_lot_id}'
        LIMIT 1
        """,
        max_rows=1,
        allowed_tables=frozenset({"auction_lots"}),
    )
    if not result.rows:
        raise HTTPException(
            status_code=404,
            detail={"code": "LOT_NOT_FOUND", "message": "找不到指定拍品。"},
        )
    lot = _lot_item(result.rows[0])
    return LotDetailResponse(
        lot=lot,
        related_lots=[],
        links={
            "self": lot.api_url,
            "page": lot.detail_url,
        },
        disclosure=DISCLOSURE,
    )

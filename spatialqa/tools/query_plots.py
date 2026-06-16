"""MCP Tool: query_plots — 地块查询."""

from __future__ import annotations

from typing import Any

from spatialqa.datasource import pg_query

TOOL_DEF = {
    "type": "function",
    "function": {
        "name": "query_plots",
        "description": (
            "Query land plots from udm_plot table. "
            "Filter by development status, land use, zone, etc. "
            "Supports aggregation: set group_by to get SUM/COUNT statistics instead of individual rows."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["Constructed", "Not Constructed", "Under Construction", "Only Boundary Wall"],
                    "description": "Construction status filter",
                },
                "land_use": {
                    "type": "string",
                    "description": "Land use type filter (e.g. 'Residential'). Omit to query all land uses.",
                },
                "zone_id": {
                    "type": "string",
                    "description": "District name filter (case-insensitive, e.g. 'Yas Island', 'KHALIFA CITY'). Omit to query all districts.",
                },
                "construction_status": {
                    "type": "string",
                    "description": "Construction status (alternative field)",
                },
                "min_area": {
                    "type": "number",
                    "description": "Minimum plot area in sqm",
                },
                "group_by": {
                    "type": "string",
                    "enum": ["status", "land_use", "zone_id"],
                    "description": "Group results and return SUM(area), COUNT. Use this for percentage/total/distribution questions instead of calling this tool multiple times.",
                },
                "order_by": {
                    "type": "string",
                    "enum": ["area_sqm", "max_height", "far"],
                    "description": "Sort field (default: area_sqm DESC)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max rows (default: 50)",
                },
            },
        },
    },
}


def execute(
    status: str | None = None,
    land_use: str | None = None,
    zone_id: str | None = None,
    construction_status: str | None = None,
    min_area: float | None = None,
    group_by: str | None = None,
    order_by: str = "area_sqm",
    limit: int = 50,
    **_: Any,
) -> dict[str, Any]:
    conditions: list[str] = []
    params: list[Any] = []
    limit = min(limit, 200)  # Cap to prevent token overflow

    if status:
        conditions.append("status = %s")
        params.append(status)
    if land_use:
        conditions.append("primaryuseengdesc = %s")
        params.append(land_use)
    if zone_id:
        conditions.append("UPPER(districteng) = UPPER(%s)")
        params.append(zone_id)
    if construction_status:
        conditions.append("construction_status = %s")
        params.append(construction_status)
    if min_area is not None:
        conditions.append("calculatedarea >= %s")
        params.append(min_area)

    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""

    # Aggregation mode: GROUP BY with SUM/COUNT
    if group_by:
        group_col_map = {
            "status": "status",
            "land_use": "primaryuseengdesc",
            "zone_id": "districteng",
        }
        col = group_col_map.get(group_by)
        if not col:
            return {"tool": "query_plots", "error": f"Invalid group_by: {group_by}"}

        sql = (
            f"SELECT {col} AS {group_by}, COUNT(*) AS count, "
            f"SUM(calculatedarea) AS total_area_sqm "
            f"FROM udm_plot{where} "
            f"GROUP BY {col} "
            f"ORDER BY total_area_sqm DESC "
            f"LIMIT %s"
        )
        params.append(limit)
        rows = pg_query(sql, tuple(params))
        return {
            "tool": "query_plots",
            "mode": "aggregate",
            "group_by": group_by,
            "count": len(rows),
            "data": rows,
        }

    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""

    order_map = {"area_sqm": "calculatedarea", "max_height": "calculatedarea", "far": "calculatedarea"}
    order_col = order_map.get(order_by, "calculatedarea")

    sql = (
        f"SELECT id AS plot_id, status, primaryuseengdesc AS land_use, "
        f"calculatedarea AS area_sqm, districteng AS zone_id, "
        f"construction_status, plotnumber "
        f"FROM udm_plot{where} "
        f"ORDER BY {order_col} DESC NULLS LAST "
        f"LIMIT %s"
    )
    params.append(limit)

    rows = pg_query(sql, tuple(params))
    return {
        "tool": "query_plots",
        "count": len(rows),
        "data": rows,
    }

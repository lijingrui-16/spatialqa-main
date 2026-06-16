"""MCP Tool: rank_areas — 区域排名 (开发完成度等)."""

from __future__ import annotations

from typing import Any

from spatialqa.datasource import pg_query

TOOL_DEF = {
    "type": "function",
    "function": {
        "name": "rank_areas",
        "description": (
            "Rank investment/development areas by various metrics. "
            "Calculates development completion rate, building count, average height, etc. "
            "Uses masterplan_boundary joined with udm_plot and udm_building."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "metric": {
                    "type": "string",
                    "enum": ["completion_rate", "building_count", "avg_height", "total_area"],
                    "description": "Ranking metric (default: completion_rate)",
                },
                "top_n": {
                    "type": "integer",
                    "description": "Number of top areas to return (default: 5)",
                },
                "zone_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Filter to specific investment area names (case-insensitive). Omit for all areas.",
                },
            },
        },
    },
}


def execute(
    metric: str = "completion_rate",
    top_n: int = 5,
    zone_ids: list[str] | None = None,
    **_: Any,
) -> dict[str, Any]:
    zone_filter = ""
    params: list[Any] = []
    if zone_ids:
        placeholders = ", ".join(["%s"] * len(zone_ids))
        zone_filter = f"WHERE UPPER(m.name) IN ({placeholders})"
        params.extend([z.upper() for z in zone_ids])

    if metric == "completion_rate":
        # Use udm_investmentareas built-in percentage (no slow spatial join)
        sql = f"""
            SELECT
                m.id AS project_id,
                m.name AS area_name,
                m.municipality,
                ROUND(m.area_km2::numeric, 2) AS area_km2,
                ROUND(m.percentage::numeric, 1) AS completion_pct
            FROM udm_investmentareas m
            {zone_filter}
            ORDER BY m.percentage DESC NULLS LAST
            LIMIT %s
        """
        params.append(top_n)

    elif metric == "building_count":
        sql = f"""
            SELECT
                m.id AS project_id,
                m.name AS area_name,
                m.municipality,
                COUNT(b.id) AS building_count
            FROM udm_investmentareas m
            LEFT JOIN udm_building b ON ST_Within(b.geom, m.geom)
            {zone_filter}
            GROUP BY m.id, m.name, m.municipality
            ORDER BY building_count DESC
            LIMIT %s
        """
        params.append(top_n)

    elif metric == "avg_height":
        sql = f"""
            SELECT
                m.id AS project_id,
                m.name AS area_name,
                m.municipality,
                ROUND(AVG(b.buildingheight)::numeric, 1) AS avg_height,
                MAX(b.buildingheight) AS max_height,
                COUNT(b.id) AS building_count
            FROM udm_investmentareas m
            LEFT JOIN udm_building b ON ST_Within(b.geom, m.geom)
            {zone_filter}
            GROUP BY m.id, m.name, m.municipality
            ORDER BY avg_height DESC NULLS LAST
            LIMIT %s
        """
        params.append(top_n)

    elif metric == "total_area":
        sql = f"""
            SELECT
                m.id AS project_id,
                m.name AS area_name,
                m.municipality,
                ROUND(m.area_km2::numeric, 2) AS area_km2
            FROM udm_investmentareas m
            {zone_filter}
            ORDER BY m.area_km2 DESC NULLS LAST
            LIMIT %s
        """
        params.append(top_n)

    else:
        return {"tool": "rank_areas", "error": f"Unknown metric: {metric}"}

    rows = pg_query(sql, tuple(params))
    return {
        "tool": "rank_areas",
        "metric": metric,
        "count": len(rows),
        "data": rows,
    }

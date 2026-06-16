"""MCP Tool: query_buildings — 按高度/用途/区域筛选建筑."""

from __future__ import annotations

from typing import Any

from spatialqa.datasource import pg_query

TOOL_DEF = {
    "type": "function",
    "function": {
        "name": "query_buildings",
        "description": (
            "Query buildings from the udm_building table. "
            "Filter by height range, land use type, construction status, zone, etc. "
            "Returns building list with name, height, floors, land_use, status, zone."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "min_height": {
                    "type": "number",
                    "description": "Minimum building height in meters",
                },
                "max_height": {
                    "type": "number",
                    "description": "Maximum building height in meters",
                },
                "land_use": {
                    "type": "string",
                    "enum": ["Residential", "Commercial", "Industrial", "Agricultural", "Governmental", "Religious", "Educational", "Recreational", "Utility", "Investment"],
                    "description": "Primary use type filter (primaryuseengdesc)",
                },
                "status": {
                    "type": "string",
                    "enum": ["existing", "underConstruction", "undefined", "abandoned"],
                    "description": "Physical status filter",
                },
                "zone_id": {
                    "type": "string",
                    "description": "District name filter (case-insensitive, e.g. 'Yas Island', 'KHALIFA CITY'). Omit to query all districts.",
                },
                "order_by": {
                    "type": "string",
                    "enum": ["height", "floors", "area_sqm", "year_built"],
                    "description": "Sort field (default: height DESC)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max rows to return (default: 50)",
                },
            },
        },
    },
}


def execute(
    min_height: float | None = None,
    max_height: float | None = None,
    land_use: str | None = None,
    status: str | None = None,
    zone_id: str | None = None,
    order_by: str = "height",
    limit: int = 50,
    **_: Any,
) -> dict[str, Any]:
    """Execute the query_buildings tool."""
    conditions: list[str] = []
    params: list[Any] = []
    limit = min(limit, 200)  # Cap to prevent token overflow

    if min_height is not None:
        conditions.append("buildingheight >= %s")
        params.append(min_height)
    if max_height is not None:
        conditions.append("buildingheight <= %s")
        params.append(max_height)
    if land_use:
        conditions.append("primaryuseengdesc = %s")
        params.append(land_use)
    if status:
        conditions.append("physicalstatus = %s")
        params.append(status)
    if zone_id:
        conditions.append("UPPER(distrtictnameeng) = UPPER(%s)")
        params.append(zone_id)

    where = (" WHERE buildingheight > 0" + (" AND " + " AND ".join(conditions) if conditions else "")) if not conditions else (" WHERE " + " AND ".join(conditions))

    # Whitelist order_by to prevent injection — map to real column names
    order_map = {"height": "buildingheight", "floors": "buildingnumberoffloors", "name": "nameenglish"}
    order_col = order_map.get(order_by, "buildingheight")

    sql = (
        f"SELECT id AS building_id, nameenglish AS name, buildingheight AS height, "
        f"buildingnumberoffloors AS floors, primaryuseengdesc AS land_use, "
        f"physicalstatus AS status, distrtictnameeng AS zone_id, "
        f"ST_X(ST_Centroid(geom)) AS lng, ST_Y(ST_Centroid(geom)) AS lat "
        f"FROM udm_building{where} "
        f"ORDER BY {order_col} DESC NULLS LAST "
        f"LIMIT %s"
    )
    params.append(limit)

    rows = pg_query(sql, tuple(params))
    return {
        "tool": "query_buildings",
        "count": len(rows),
        "data": rows,
    }

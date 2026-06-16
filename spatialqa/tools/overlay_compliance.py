"""MCP Tool: overlay_compliance — 检查 Overlay 保护区内的违规建筑."""

from __future__ import annotations

from typing import Any

from spatialqa.datasource import pg_query

TOOL_DEF = {
    "type": "function",
    "function": {
        "name": "overlay_compliance_check",
        "description": (
            "Check buildings inside an overlay zone that violate height restrictions. "
            "Supports Grand Mosque overlay and Airport overlay. "
            "Returns list of non-compliant buildings with their height vs zone limit."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "overlay_type": {
                    "type": "string",
                    "enum": ["grand_mosque", "airport"],
                    "description": "Which overlay zone to check",
                },
                "include_planned": {
                    "type": "boolean",
                    "description": "Whether to include planned (not yet built) buildings (default: true)",
                },
            },
            "required": ["overlay_type"],
        },
    },
}

_OVERLAY_TABLES = {
    "grand_mosque": "grand_mosque_overlay",
    "airport": "airport_environs_overlay_poly",
}

# Known height limits (not stored in real tables)
_HEIGHT_LIMITS = {
    "grand_mosque": 65.0,
    "airport": 45.0,
}


def execute(
    overlay_type: str = "grand_mosque",
    include_planned: bool = True,
    **_: Any,
) -> dict[str, Any]:
    """Find buildings that violate overlay zone height restrictions."""
    table = _OVERLAY_TABLES.get(overlay_type)
    if not table:
        return {"tool": "overlay_compliance_check", "error": f"Unknown overlay: {overlay_type}"}

    height_limit = _HEIGHT_LIMITS.get(overlay_type, 65.0)

    status_filter = ""
    if not include_planned:
        status_filter = "AND b.physicalstatus != 'planned'"

    sql = f"""
        SELECT
            b.id AS building_id,
            b.nameenglish AS building_name,
            b.buildingheight AS building_height,
            b.buildingnumberoffloors AS floors,
            b.primaryuseengdesc AS land_use,
            b.physicalstatus AS status,
            o.zone_description_en AS overlay_name,
            {height_limit} AS zone_max_height,
            b.buildingheight - {height_limit} AS excess_height,
            ST_X(ST_Centroid(b.geom)) AS lng,
            ST_Y(ST_Centroid(b.geom)) AS lat
        FROM udm_building b
        JOIN {table} o ON ST_Within(b.geom, o.geom)
        WHERE b.buildingheight > {height_limit}
        {status_filter}
        ORDER BY b.buildingheight DESC
    """

    rows = pg_query(sql)

    # Also get the overlay zone info
    zone_sql = f"SELECT zone_description_en AS name, zone_code, ST_AsGeoJSON(geom) AS geojson FROM {table}"
    zones = pg_query(zone_sql)

    return {
        "tool": "overlay_compliance_check",
        "overlay_type": overlay_type,
        "zone_info": zones,
        "violations_count": len(rows),
        "violations": rows,
    }

"""MCP Tool: spatial_buffer — 缓冲区分析 (如公交站覆盖盲区)."""

from __future__ import annotations

from typing import Any

from spatialqa.datasource import pg_query

TOOL_DEF = {
    "type": "function",
    "function": {
        "name": "spatial_buffer_analysis",
        "description": (
            "Perform spatial buffer analysis. "
            "Find plots/buildings that are within or beyond a certain distance "
            "from a set of reference features (e.g., bus stops). "
            "Typical use: 'residential plots more than 400m from any bus stop'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "reference_layer": {
                    "type": "string",
                    "enum": ["bus_stop"],
                    "description": "The reference feature layer to measure distance from",
                },
                "target_layer": {
                    "type": "string",
                    "enum": ["udm_plot", "udm_building"],
                    "description": "The target layer to analyze",
                },
                "distance_meters": {
                    "type": "number",
                    "description": "Buffer distance in meters",
                },
                "outside_buffer": {
                    "type": "boolean",
                    "description": "True = find features OUTSIDE buffer (coverage gaps); False = INSIDE buffer",
                },
                "target_land_use": {
                    "type": "string",
                    "description": "Filter target layer by land_use (e.g. 'Residential')",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max rows (default: 50)",
                },
            },
            "required": ["reference_layer", "target_layer", "distance_meters"],
        },
    },
}


def execute(
    reference_layer: str = "bus_stop",
    target_layer: str = "udm_plot",
    distance_meters: float = 400,
    outside_buffer: bool = True,
    target_land_use: str | None = None,
    limit: int = 50,
    **_: Any,
) -> dict[str, Any]:
    """Execute spatial buffer analysis."""
    # Validate layer names (whitelist — prevent injection)
    limit = min(limit, 200)  # Cap to prevent token overflow
    if reference_layer not in ("bus_stop",):
        return {"tool": "spatial_buffer_analysis", "error": f"Invalid reference_layer: {reference_layer}"}
    if target_layer not in ("udm_plot", "udm_building"):
        return {"tool": "spatial_buffer_analysis", "error": f"Invalid target_layer: {target_layer}"}

    # Primary key and geometry column — real table field names
    target_pk = "id"
    comparison = ">" if outside_buffer else "<="
    land_use_filter = ""
    params: list[Any] = [distance_meters]

    if target_land_use:
        land_use_col = "primaryuseengdesc" if target_layer == "udm_plot" else "primaryuseengdesc"
        land_use_filter = f"AND t.{land_use_col} = %s"
        params.append(target_land_use)

    params.append(limit)

    # Build SELECT fields based on target layer
    if target_layer == "udm_plot":
        select_extra = "t.primaryuseengdesc AS land_use, t.status, t.calculatedarea AS area_sqm, t.districteng AS zone_id"
        group_extra = "t.primaryuseengdesc, t.status, t.calculatedarea, t.districteng"
    else:
        select_extra = "t.primaryuseengdesc AS land_use, t.nameenglish AS name, t.buildingheight AS height, t.distrtictnameeng AS zone_id"
        group_extra = "t.primaryuseengdesc, t.nameenglish, t.buildingheight, t.distrtictnameeng"

    # Both layers are now SRID 4326. Use geography cast for meter-based distance.
    # KNN <-> operator uses GIST index directly (same SRID, no ST_Transform needed).
    if outside_buffer:
        # "Outside buffer" = find features whose nearest ref is FARTHER than distance
        # No ST_DWithin pre-filter possible — but we use KNN to get nearest, then filter
        sql = f"""
            SELECT
                t.id AS feature_id,
                {select_extra},
                ST_Distance(t.geom::geography, r.geom::geography) AS nearest_stop_meters
            FROM {target_layer} t
            CROSS JOIN LATERAL (
                SELECT geom
                FROM {reference_layer}
                ORDER BY t.geom <-> geom
                LIMIT 1
            ) r
            WHERE ST_Distance(t.geom::geography, r.geom::geography) {comparison} %s
            {land_use_filter}
            ORDER BY nearest_stop_meters DESC
            LIMIT %s
        """
    else:
        # "Inside buffer" = features within distance — ST_DWithin is index-friendly
        # LATERAL LIMIT 1 guarantees one match per target row, no GROUP BY needed
        sql = f"""
            SELECT
                t.id AS feature_id,
                {select_extra},
                ST_Distance(t.geom::geography, r.geom::geography) AS nearest_stop_meters
            FROM {target_layer} t
            CROSS JOIN LATERAL (
                SELECT geom
                FROM {reference_layer}
                WHERE ST_DWithin(t.geom::geography, geom::geography, %s)
                ORDER BY t.geom <-> geom
                LIMIT 1
            ) r
            {("WHERE " + land_use_filter.replace("AND ", "")) if land_use_filter else ""}
            ORDER BY nearest_stop_meters ASC
            LIMIT %s
        """

    rows = pg_query(sql, tuple(params))

    return {
        "tool": "spatial_buffer_analysis",
        "reference_layer": reference_layer,
        "target_layer": target_layer,
        "distance_meters": distance_meters,
        "outside_buffer": outside_buffer,
        "count": len(rows),
        "data": rows,
    }

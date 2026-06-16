"""MCP Tool: text_to_sql — LLM 生成 SQL 兜底路径 (长尾场景)."""

from __future__ import annotations

import json
import logging
from typing import Any

from spatialqa.datasource import pg_query

logger = logging.getLogger(__name__)

TOOL_DEF = {
    "type": "function",
    "function": {
        "name": "text_to_sql",
        "description": (
            "Fallback tool: execute a read-only SQL query against the PostGIS database. "
            "Use this ONLY when no other specialized tool can answer the question. "
            "The SQL must be SELECT-only (no INSERT/UPDATE/DELETE/DROP). "
            "Available tables: udm_building, udm_plot, bus_stop, grand_mosque_overlay, "
            "airport_overlay, masterplan_boundary."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "description": "Read-only SELECT SQL query to execute",
                },
                "explanation": {
                    "type": "string",
                    "description": "Brief explanation of what this query does",
                },
            },
            "required": ["sql"],
        },
    },
}

# Whitelist of allowed tables
_ALLOWED_TABLES = {
    # Planning tables (from GeoServer pg_dump)
    "udm_building", "udm_plot", "udm_district", "udm_community", "udm_municipality",
    "udm_investmentareas", "udm_roadcentreline", "udm_parking", "udm_landscape",
    "bus_stop", "bus_route", "bus_line", "busstation", "busdepots", "busshelter",
    "grand_mosque_overlay", "grand_mosque_view_protection_overlay",
    "airport_environs_overlay_poly", "urban_growth_boundary_overlay_poly",
    "coastal_stewardship_zone_overlay", "major_corridor_reservation_overlay",
    "masterplan_ud_plot", "masterplan_ud_road_center",
    "development_code", "bdms_bldg_landuse", "bdms_floors_height",
    # Real livability tables (from FileGDB import)
    "mosque_existing", "busstop_existing", "hospital_existing",
    "school_public_existing", "school_private_existing", "pharmacy_existing",
    "park_local_existing", "park_district_existing", "park_neighbourhoud_existing",
    "park_other_existing", "f_and_b_existing", "convenience_retail_existing",
    "healthcare_medical_centre_existing", "petrolstation_existing",
    "police_stations_existing", "civildefense_centres_existing",
    "civildefense_ambulance_centres_existing", "community_hub_existing",
    "cultural_facilities_existing", "shoppingcenter_mall_souqs_existing",
    "cinema_theatre_existing", "bookshop_existing", "library_existing",
    "natural_sites_existing", "wedding_hall_existing",
    "neighbourhood_majlis_existing", "nonmuslimworshiphome_existing",
    "co_op_existing", "equestrain_clubs_existing", "adventure_theme_parks_existing",
    "elc_nursery_existing", "district_overview_scores",
    "sport_facilities_outdoor_pitches_courts_existing",
    "sport_facilities_sport_centres_existing",
    "sport_facilities_health_fitness_centres_existing",
    "sport_facilities_swimming_pools_existing",
}

# Blocked keywords (case-insensitive)
_BLOCKED_KEYWORDS = {
    "insert", "update", "delete", "drop", "alter", "create",
    "truncate", "grant", "revoke", "execute", "exec",
}


def _validate_sql(sql: str) -> str | None:
    """Return error message if SQL is unsafe, else None."""
    sql_lower = sql.lower().strip()

    # Must start with SELECT or WITH
    if not (sql_lower.startswith("select") or sql_lower.startswith("with")):
        return "Only SELECT queries are allowed"

    # Check for blocked keywords
    for kw in _BLOCKED_KEYWORDS:
        # Check for keyword as a whole word
        if f" {kw} " in f" {sql_lower} ":
            return f"Blocked keyword: {kw.upper()}"

    # Check for semicolons (prevent multi-statement)
    if ";" in sql and sql.strip().rstrip(";").count(";") > 0:
        return "Multiple statements not allowed"

    return None


def execute(
    sql: str,
    explanation: str = "",
    **_: Any,
) -> dict[str, Any]:
    """Execute a validated read-only SQL query."""
    # Validate
    error = _validate_sql(sql)
    if error:
        return {"tool": "text_to_sql", "error": error, "sql": sql}

    logger.info("text_to_sql executing: %s", sql[:200])

    try:
        rows = pg_query(sql.rstrip(";"))
        # Serialize any non-JSON-serializable values
        for row in rows:
            for k, v in row.items():
                if not isinstance(v, (str, int, float, bool, type(None), list, dict)):
                    row[k] = str(v)
        return {
            "tool": "text_to_sql",
            "explanation": explanation,
            "count": len(rows),
            "data": rows,
        }
    except Exception as e:
        return {
            "tool": "text_to_sql",
            "error": str(e),
            "sql": sql,
        }

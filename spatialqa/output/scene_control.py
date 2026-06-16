"""3D scene control + GeoJSON — aligned with FeiDu ui-action.json protocol.

FeiDu frontend expects ui_actions in this wrapper format:
{
  "result": {
    "ui_actions": [
      {"action": "clear_overlay", "params": {}},
      {"action": "location", "params": {"coordinates": [lng, lat], "addressName": "..."}},
      ...
    ]
  }
}

Supported actions:
  - clear_overlay: reset map state (always first)
  - location: center map on coordinates
  - facility_distribution_points_lite: tag facilities by objectIds
  - buffer_facility_query_lite: buffer circle + facility labels
  - evaluate_land_use_change: highlight a specific plot
  - charts: ECharts visualization (handled separately by chart_generator.py)
"""

from __future__ import annotations

import json
from typing import Any


# ---------------------------------------------------------------------------
# GeoJSON builder (internal use — not part of FeiDu protocol)
# ---------------------------------------------------------------------------

def make_geojson_features(rows: list[dict[str, Any]], geojson_key: str = "geojson") -> dict:
    """Convert query result rows with GeoJSON geometries into a FeatureCollection."""
    features = []
    for row in rows:
        geojson_str = row.get(geojson_key)
        if not geojson_str:
            lng = row.get("lng")
            lat = row.get("lat")
            if lng is not None and lat is not None:
                geometry = {"type": "Point", "coordinates": [float(lng), float(lat)]}
            else:
                continue
        else:
            geometry = json.loads(geojson_str) if isinstance(geojson_str, str) else geojson_str

        props = {k: v for k, v in row.items() if k not in (geojson_key, "lng", "lat", "geom")}
        features.append({
            "type": "Feature",
            "geometry": geometry,
            "properties": props,
        })

    return {
        "type": "FeatureCollection",
        "features": features,
    }


# ---------------------------------------------------------------------------
# FeiDu ui-action protocol builders
# ---------------------------------------------------------------------------

def clear_overlay() -> dict:
    """Always call first — reset map state."""
    return {"action": "clear_overlay", "params": {}}


def location(lng: float, lat: float, address_name: str = "") -> dict:
    """Center map on coordinates with optional label."""
    return {
        "action": "location",
        "params": {
            "coordinates": [lng, lat],
            "addressName": address_name,
        },
    }


def facility_distribution_points(object_ids: list[int]) -> dict:
    """Tag facilities on map by object IDs."""
    return {
        "action": "facility_distribution_points_lite",
        "params": {
            "objectIds": object_ids,
        },
    }


def buffer_facility_query(
    center_lng: float,
    center_lat: float,
    radius: float,
    address_name: str = "",
    object_ids: list[int] | None = None,
) -> dict:
    """Draw buffer circle and tag facilities within."""
    return {
        "action": "buffer_facility_query_lite",
        "params": {
            "facilityInformationArray": [{"objectIds": object_ids or []}],
            "centerPointCoordinates": [center_lng, center_lat],
            "radius": radius,
            "addressName": address_name,
        },
    }


def evaluate_land_use_change(
    scenario_id: str,
    plot_number: str,
    district_id: str,
) -> dict:
    """Highlight a plot after land-use change simulation."""
    return {
        "action": "evaluate_land_use_change",
        "params": {
            "scenarioId": scenario_id,
            "plotNumber": plot_number,
            "districtId": district_id,
        },
    }


# Note: charts action is handled by chart_generator.py which already
# outputs ECharts-compatible JSON. The wrapper adds it as:
# {"action": "charts", "params": <echarts_option>}


def wrap_ui_actions(actions: list[dict]) -> dict:
    """Wrap actions in FeiDu's expected response format."""
    return {
        "result": {
            "ui_actions": actions,
        },
    }


# ---------------------------------------------------------------------------
# Legacy helpers (backward compatibility with our internal format)
# ---------------------------------------------------------------------------

def fly_to(lng: float, lat: float, altitude: float = 2000, duration: float = 2.0) -> dict:
    """Internal fly-to — maps to FeiDu 'location' action."""
    return location(lng, lat)


def highlight_features(
    feature_ids: list[str],
    color: str = "#FF4444",
    opacity: float = 0.8,
    label: str = "",
) -> dict:
    """Internal highlight — kept for backward compat with tests."""
    return {
        "action": "highlight",
        "params": {
            "feature_ids": feature_ids,
            "color": color,
            "opacity": opacity,
            "label": label,
        },
    }


def toggle_layer(layer_name: str, visible: bool = True) -> dict:
    return {
        "action": "toggleLayer",
        "params": {"layer": layer_name, "visible": visible},
    }


# ---------------------------------------------------------------------------
# Main builder — generates FeiDu-compatible ui_actions
# ---------------------------------------------------------------------------

def build_scene_control(
    tool_name: str,
    result: dict[str, Any],
) -> dict[str, Any]:
    """Build scene control instructions based on tool result.

    Returns dict with 'geojson', 'scene_instructions' (internal),
    and 'ui_actions' (FeiDu protocol).
    """
    data = result.get("data") or result.get("violations") or []
    instructions: list[dict] = []  # internal format
    ui_actions: list[dict] = [clear_overlay()]  # FeiDu format — always start with clear

    geojson = make_geojson_features(data)

    if tool_name == "query_buildings":
        if data:
            first = data[0]
            if first.get("lng") and first.get("lat"):
                instructions.append(fly_to(first["lng"], first["lat"], altitude=5000))
                ui_actions.append(location(first["lng"], first["lat"], first.get("name", "")))
            ids = [r.get("building_id", "") for r in data if r.get("building_id")]
            if ids:
                instructions.append(highlight_features(ids, color="#5470C6", label="Query Results"))

    elif tool_name == "overlay_compliance_check":
        if data:
            ids = [r.get("building_id", "") for r in data if r.get("building_id")]
            if ids:
                instructions.append(highlight_features(ids, color="#FF4444", label="Violations"))
            first = data[0]
            if first.get("lng") and first.get("lat"):
                instructions.append(fly_to(first["lng"], first["lat"], altitude=3000))
                ui_actions.append(location(
                    first["lng"], first["lat"],
                    first.get("overlay_name", "Protection Zone"),
                ))
        zones = result.get("zone_info", [])
        if zones:
            zone_geojson = make_geojson_features(zones, geojson_key="geojson")
            geojson["overlay_zones"] = zone_geojson

    elif tool_name == "spatial_buffer_analysis":
        if data:
            ids = [r.get("feature_id", "") for r in data if r.get("feature_id")]
            color = "#FF8C00" if result.get("outside_buffer") else "#00CC66"
            label = "Coverage Gaps" if result.get("outside_buffer") else "Within Buffer"
            if ids:
                instructions.append(highlight_features(ids, color=color, label=label))

    elif tool_name == "rank_areas":
        if data:
            instructions.append(toggle_layer("masterplan_boundary", True))

    return {
        "geojson": geojson,
        "scene_instructions": instructions,
        "ui_actions": wrap_ui_actions(ui_actions),
    }

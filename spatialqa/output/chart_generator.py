"""ECharts option JSON generator — auto-chart from query results."""

from __future__ import annotations

from typing import Any


def auto_chart(
    data: list[dict[str, Any]],
    chart_type: str | None = None,
    title: str = "",
    x_field: str | None = None,
    y_field: str | None = None,
    series_field: str | None = None,
) -> dict[str, Any] | None:
    """Generate an ECharts option JSON from query result data.

    If chart_type is None, auto-detect the best chart type.
    Returns None if data is not suitable for charting.
    """
    if not data:
        return None

    # Auto-detect fields and chart type
    if x_field is None or y_field is None:
        x_field, y_field, chart_type = _auto_detect(data, chart_type)

    if x_field is None or y_field is None:
        return None

    x_values = [_fmt(row.get(x_field, "")) for row in data]
    y_values = [_num(row.get(y_field, 0)) for row in data]

    if chart_type == "bar":
        return _bar_chart(title, x_values, y_values, x_field, y_field)
    elif chart_type == "horizontal_bar":
        return _horizontal_bar(title, x_values, y_values, x_field, y_field)
    elif chart_type == "pie":
        return _pie_chart(title, x_values, y_values)
    elif chart_type == "line":
        return _line_chart(title, x_values, y_values, x_field, y_field)
    else:
        return _bar_chart(title, x_values, y_values, x_field, y_field)


def _auto_detect(
    data: list[dict[str, Any]], hint: str | None
) -> tuple[str | None, str | None, str]:
    """Auto-detect x/y fields and chart type from data structure."""
    if not data:
        return None, None, "bar"

    row = data[0]
    # Look for common name/label fields
    name_fields = ["name", "area_name", "building_name", "overlay_name", "feature_id", "building_id", "plot_id"]
    num_fields = ["height", "building_height", "floors", "count", "building_count",
                  "completion_pct", "avg_height", "max_height", "area_sqm",
                  "total_area_sqm", "area_km2", "excess_height", "nearest_stop_meters",
                  "violations_count", "developed_plots"]

    x = None
    for f in name_fields:
        if f in row:
            x = f
            break

    y = None
    for f in num_fields:
        if f in row:
            y = f
            break

    # Fallback: first string field → x, first number field → y
    if x is None or y is None:
        for k, v in row.items():
            if x is None and isinstance(v, str):
                x = k
            elif y is None and isinstance(v, (int, float)):
                y = k

    chart = hint or "bar"
    # If few items and has percentage → horizontal bar
    if len(data) <= 10 and y and "pct" in y:
        chart = "horizontal_bar"
    elif len(data) <= 5:
        chart = "bar"

    return x, y, chart


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    return str(v)


def _num(v: Any) -> float:
    if v is None:
        return 0
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0


def _bar_chart(title: str, x: list[str], y: list[float], x_label: str, y_label: str) -> dict:
    opt = {
        "tooltip": {"trigger": "axis"},
        "xAxis": {"type": "category", "data": x, "name": x_label, "axisLabel": {"rotate": 30}},
        "yAxis": {"type": "value", "name": y_label},
        "series": [{"type": "bar", "data": y, "itemStyle": {"color": "#5470c6"}}],
    }
    if title:
        opt["title"] = {"text": title, "left": "center"}
    return opt


def _horizontal_bar(title: str, x: list[str], y: list[float], x_label: str, y_label: str) -> dict:
    opt = {
        "tooltip": {"trigger": "axis"},
        "xAxis": {"type": "value", "name": y_label},
        "yAxis": {"type": "category", "data": x, "name": x_label, "inverse": True},
        "series": [{"type": "bar", "data": y, "itemStyle": {"color": "#91cc75"}}],
        "grid": {"left": "20%"},
    }
    if title:
        opt["title"] = {"text": title, "left": "center"}
    return opt


def _pie_chart(title: str, x: list[str], y: list[float]) -> dict:
    opt = {
        "tooltip": {"trigger": "item"},
        "series": [{
            "type": "pie",
            "radius": "60%",
            "data": [{"name": n, "value": v} for n, v in zip(x, y)],
        }],
    }
    if title:
        opt["title"] = {"text": title, "left": "center"}
    return opt


def _line_chart(title: str, x: list[str], y: list[float], x_label: str, y_label: str) -> dict:
    opt = {
        "tooltip": {"trigger": "axis"},
        "xAxis": {"type": "category", "data": x, "name": x_label},
        "yAxis": {"type": "value", "name": y_label},
        "series": [{"type": "line", "data": y, "smooth": True}],
    }
    if title:
        opt["title"] = {"text": title, "left": "center"}
    return opt

"""End-to-end tests for the 5 Demo scenarios.

These tests can run against a real PostGIS + LLM, or with mocked DB.
Use `pytest tests/ -v` to run.
"""

from __future__ import annotations

import json
import os
import pytest
from unittest.mock import patch, MagicMock

# ---------------------------------------------------------------------------
# Test helpers — mock the LLM and DB for offline testing
# ---------------------------------------------------------------------------

# Sample mock data matching init_db.sql
MOCK_BUILDINGS_200M = [
    {"building_id": "BLD-001", "name": "Sky Tower", "height": 250, "floors": 74, "land_use": "Commercial", "status": "Completed", "zone_id": "ZONE-A", "area_sqm": 4500, "year_built": 2010, "lng": 54.405, "lat": 24.505},
    {"building_id": "BLD-022", "name": "Etihad Towers T1", "height": 305, "floors": 88, "land_use": "Mixed", "status": "Completed", "zone_id": "ZONE-D", "area_sqm": 5500, "year_built": 2011, "lng": 54.396, "lat": 24.497},
    {"building_id": "BLD-023", "name": "Etihad Towers T2", "height": 280, "floors": 80, "land_use": "Residential", "status": "Completed", "zone_id": "ZONE-D", "area_sqm": 4800, "year_built": 2011, "lng": 54.398, "lat": 24.497},
    {"building_id": "BLD-024", "name": "Nation Towers T1", "height": 268, "floors": 65, "land_use": "Mixed", "status": "Completed", "zone_id": "ZONE-D", "area_sqm": 5200, "year_built": 2012, "lng": 54.394, "lat": 24.496},
    {"building_id": "BLD-015", "name": "ADGM Tower", "height": 270, "floors": 80, "land_use": "Commercial", "status": "Completed", "zone_id": "ZONE-D", "area_sqm": 5000, "year_built": 2018, "lng": 54.395, "lat": 24.500},
    {"building_id": "BLD-002", "name": "Sun Tower", "height": 210, "floors": 65, "land_use": "Residential", "status": "Completed", "zone_id": "ZONE-A", "area_sqm": 3800, "year_built": 2011, "lng": 54.407, "lat": 24.507},
    {"building_id": "BLD-003", "name": "Gate Tower 1", "height": 220, "floors": 62, "land_use": "Mixed", "status": "Completed", "zone_id": "ZONE-A", "area_sqm": 5200, "year_built": 2012, "lng": 54.409, "lat": 24.510},
    {"building_id": "BLD-004", "name": "Gate Tower 2", "height": 220, "floors": 62, "land_use": "Mixed", "status": "Completed", "zone_id": "ZONE-A", "area_sqm": 5200, "year_built": 2012, "lng": 54.411, "lat": 24.510},
]

MOCK_VIOLATIONS = [
    {"building_id": "BLD-027", "building_name": "Mosque District Bldg C", "building_height": 120, "floors": 35, "land_use": "Commercial", "status": "Under Construction", "overlay_name": "Sheikh Zayed Grand Mosque Protection Zone", "zone_max_height": 65, "excess_height": 55, "lng": 54.472, "lat": 24.412},
    {"building_id": "BLD-028", "building_name": "Mosque Vicinity Tower", "building_height": 160, "floors": 42, "land_use": "Mixed", "status": "Planned", "overlay_name": "Sheikh Zayed Grand Mosque Protection Zone", "zone_max_height": 65, "excess_height": 95, "lng": 54.480, "lat": 24.418},
    {"building_id": "BLD-026", "building_name": "Mosque District Bldg B", "building_height": 85, "floors": 22, "land_use": "Residential", "status": "Completed", "overlay_name": "Sheikh Zayed Grand Mosque Protection Zone", "zone_max_height": 65, "excess_height": 20, "lng": 54.478, "lat": 24.415},
]


class TestScenario1_BuildingsAbove200m:
    """Demo 场景 1: 全市 200 米以上的楼有哪些"""

    def test_query_buildings_tool_directly(self):
        """Test query_buildings tool with min_height=200."""
        from spatialqa.tools.query_buildings import execute

        with patch("spatialqa.tools.query_buildings.pg_query") as mock_pg:
            mock_pg.return_value = MOCK_BUILDINGS_200M
            result = execute(min_height=200)

        assert result["tool"] == "query_buildings"
        assert result["count"] == 8
        assert all(b["height"] >= 200 for b in result["data"])

    def test_chart_generation(self):
        """Test ECharts auto-chart for building height data."""
        from spatialqa.output.chart_generator import auto_chart

        chart = auto_chart(MOCK_BUILDINGS_200M, title="全市200米以上建筑")
        assert chart is not None
        assert chart["title"]["text"] == "全市200米以上建筑"
        assert "series" in chart

    def test_scene_control_for_buildings(self):
        """Test 3D scene control for building query results."""
        from spatialqa.output.scene_control import build_scene_control

        result = {"data": MOCK_BUILDINGS_200M}
        scene = build_scene_control("query_buildings", result)
        assert scene["geojson"]["type"] == "FeatureCollection"
        assert len(scene["geojson"]["features"]) > 0
        assert len(scene["scene_instructions"]) > 0


class TestScenario2_OverlayCompliance:
    """Demo 场景 2: 大清真寺保护区内违规建筑"""

    def test_overlay_compliance_tool(self):
        """Test overlay_compliance_check tool."""
        from spatialqa.tools.overlay_compliance import execute

        zone_info = [{"name": "Sheikh Zayed Grand Mosque Protection Zone", "max_height": 65, "restriction_type": "Height", "geojson": '{"type":"Polygon","coordinates":[[[54.46,24.40],[54.49,24.40],[54.49,24.425],[54.46,24.425],[54.46,24.40]]]}'}]

        with patch("spatialqa.tools.overlay_compliance.pg_query") as mock_pg:
            # First call: violations query, Second call: zone info
            mock_pg.side_effect = [MOCK_VIOLATIONS, zone_info]
            result = execute(overlay_type="grand_mosque")

        assert result["tool"] == "overlay_compliance_check"
        assert result["violations_count"] == 3
        assert all(v["building_height"] > v["zone_max_height"] for v in result["violations"])

    def test_scene_red_highlight(self):
        """Test that violations get red highlighting."""
        from spatialqa.output.scene_control import build_scene_control

        result = {"violations": MOCK_VIOLATIONS, "zone_info": []}
        scene = build_scene_control("overlay_compliance_check", result)
        # Should have highlight instruction with red color
        highlights = [i for i in scene["scene_instructions"] if i["action"] == "highlight"]
        assert len(highlights) > 0
        assert highlights[0]["params"]["color"] == "#FF4444"


class TestScenario3_SpatialBuffer:
    """Demo 场景 3: 距公交站400米外的住宅区"""

    def test_spatial_buffer_tool(self):
        """Test spatial_buffer_analysis tool."""
        from spatialqa.tools.spatial_buffer import execute

        mock_data = [
            {"feature_id": "PLT-E05", "land_use": "Residential", "status": "Vacant", "area_sqm": 9000, "zone_id": "ZONE-E", "nearest_stop_meters": 2500, "geojson": '{"type":"Polygon","coordinates":[]}'},
            {"feature_id": "PLT-X02", "land_use": "Residential", "status": "Developed", "area_sqm": 4000, "zone_id": None, "nearest_stop_meters": 5000, "geojson": '{"type":"Polygon","coordinates":[]}'},
        ]

        with patch("spatialqa.tools.spatial_buffer.pg_query") as mock_pg:
            mock_pg.return_value = mock_data
            result = execute(
                reference_layer="bus_stop",
                target_layer="udm_plot",
                distance_meters=400,
                outside_buffer=True,
                target_land_use="Residential",
            )

        assert result["tool"] == "spatial_buffer_analysis"
        assert result["outside_buffer"] is True
        assert result["count"] == 2


class TestScenario4_RankAreas:
    """Demo 场景 4: 五大投资区域开发完成度排名"""

    def test_rank_areas_completion(self):
        """Test rank_areas tool with completion_rate metric."""
        from spatialqa.tools.rank_areas import execute

        mock_data = [
            {"project_id": "MP-004", "area_name": "Al Maryah Island", "zone_id": "ZONE-D", "stage": "Phase 3", "planned_plots": 40, "developed_plots": 5, "total_plots": 5, "completion_pct": 12.5},
            {"project_id": "MP-001", "area_name": "Al Reem Island", "zone_id": "ZONE-A", "stage": "Phase 2", "planned_plots": 120, "developed_plots": 5, "total_plots": 8, "completion_pct": 4.2},
            {"project_id": "MP-003", "area_name": "Saadiyat Island", "zone_id": "ZONE-C", "stage": "Phase 2", "planned_plots": 60, "developed_plots": 2, "total_plots": 6, "completion_pct": 3.3},
            {"project_id": "MP-002", "area_name": "Yas Island", "zone_id": "ZONE-B", "stage": "Phase 1", "planned_plots": 80, "developed_plots": 4, "total_plots": 7, "completion_pct": 5.0},
            {"project_id": "MP-005", "area_name": "Raha Beach", "zone_id": "ZONE-E", "stage": "Phase 1", "planned_plots": 50, "developed_plots": 2, "total_plots": 5, "completion_pct": 4.0},
        ]

        with patch("spatialqa.tools.rank_areas.pg_query") as mock_pg:
            mock_pg.return_value = mock_data
            result = execute(metric="completion_rate", top_n=5)

        assert result["tool"] == "rank_areas"
        assert result["metric"] == "completion_rate"
        assert result["count"] == 5

    def test_horizontal_bar_for_ranking(self):
        """Test that ranking data gets horizontal bar chart."""
        from spatialqa.output.chart_generator import auto_chart

        data = [
            {"area_name": "Al Maryah Island", "completion_pct": 12.5},
            {"area_name": "Yas Island", "completion_pct": 5.0},
            {"area_name": "Al Reem Island", "completion_pct": 4.2},
        ]
        chart = auto_chart(data, title="开发完成度排名")
        assert chart is not None


class TestScenario5_MultiTurnDialog:
    """Demo 场景 5: 多轮对话 — 追问上下文"""

    def test_session_history_management(self):
        """Test that session correctly maintains conversation history."""
        from spatialqa.session import Session

        s = Session()
        s.add("system", "You are SpatialQA.")
        s.add("user", "五大投资区域开发完成度排名")
        s.add("assistant", "以下是排名...")
        s.add("user", "刚才那个结果，按区域分组看看")

        history = s.get_history()
        # Should have all messages
        assert len(history) == 4
        # System message should be first
        assert history[0]["role"] == "system"
        # Last message should be the follow-up
        assert "按区域分组" in history[-1]["content"]

    def test_session_sliding_window(self):
        """Test sliding window trims old messages."""
        from spatialqa.session import Session

        s = Session(max_turns=2)
        s.add("system", "system")
        for i in range(10):
            s.add("user", f"msg {i}")
            s.add("assistant", f"reply {i}")

        history = s.get_history()
        # Should have system + last 4 messages (2 turns * 2)
        assert len(history) == 5  # 1 system + 4 recent

    def test_session_tool_calls_serialization(self):
        """P0-2: assistant messages with tool_calls must include them in history."""
        from spatialqa.session import Session
        from unittest.mock import MagicMock

        s = Session()
        s.add("system", "system prompt")
        s.add("user", "query")

        # Simulate an OpenAI tool_call object
        tc = MagicMock()
        tc.id = "call_abc123"
        tc.function.name = "query_buildings"
        tc.function.arguments = '{"min_height": 200}'

        s.add_assistant_with_tool_calls("", [tc])
        s.add("tool", '{"data": []}', tool_call_id="call_abc123", name="query_buildings")

        history = s.get_history()
        # The assistant message should have tool_calls
        assistant_msg = [m for m in history if m["role"] == "assistant"][0]
        assert "tool_calls" in assistant_msg
        assert assistant_msg["tool_calls"][0]["id"] == "call_abc123"
        assert assistant_msg["tool_calls"][0]["function"]["name"] == "query_buildings"

        # The tool message should have tool_call_id
        tool_msg = [m for m in history if m["role"] == "tool"][0]
        assert tool_msg["tool_call_id"] == "call_abc123"


class TestTextToSqlSafety:
    """Test SQL injection prevention in text_to_sql tool."""

    def test_rejects_non_select(self):
        from spatialqa.tools.text_to_sql import execute
        result = execute(sql="DROP TABLE udm_building")
        assert "error" in result

    def test_rejects_insert(self):
        from spatialqa.tools.text_to_sql import execute
        result = execute(sql="INSERT INTO udm_building VALUES ('x')")
        assert "error" in result

    def test_rejects_multiple_statements(self):
        from spatialqa.tools.text_to_sql import execute
        result = execute(sql="SELECT 1; DROP TABLE udm_building")
        assert "error" in result

    def test_allows_valid_select(self):
        from spatialqa.tools.text_to_sql import execute
        with patch("spatialqa.tools.text_to_sql.pg_query") as mock_pg:
            mock_pg.return_value = [{"count": 30}]
            result = execute(sql="SELECT COUNT(*) as count FROM udm_building")
        assert result["count"] == 1
        assert result["data"][0]["count"] == 30


class TestSchemaLoader:
    """Test schema YAML loading and prompt generation."""

    def test_load_all_schemas(self):
        from spatialqa.schema_loader import load_all_schemas
        schemas = load_all_schemas()
        assert len(schemas) >= 5
        table_names = {s["table"] for s in schemas}
        assert "udm_building" in table_names
        assert "udm_plot" in table_names
        assert "bus_stop" in table_names

    def test_schemas_to_prompt(self):
        from spatialqa.schema_loader import schemas_to_prompt
        prompt = schemas_to_prompt()
        assert "udm_building" in prompt
        assert "height" in prompt
        assert "GEOMETRY" in prompt

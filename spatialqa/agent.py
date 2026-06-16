"""Agentic Orchestration Engine — ReAct loop with tool-use and error retry."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Iterator

from openai import OpenAI

from spatialqa.schema_loader import schemas_to_prompt
from spatialqa.session import Session
from spatialqa.output.chart_generator import auto_chart
from spatialqa.output.scene_control import build_scene_control

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------

from spatialqa.tools import query_buildings, overlay_compliance, spatial_buffer, query_plots, rank_areas, text_to_sql

_TOOL_MODULES = {
    "query_buildings": query_buildings,
    "overlay_compliance_check": overlay_compliance,
    "spatial_buffer_analysis": spatial_buffer,
    "query_plots": query_plots,
    "rank_areas": rank_areas,
    "text_to_sql": text_to_sql,
}

_TOOL_DEFS = [mod.TOOL_DEF for mod in _TOOL_MODULES.values()]

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT_TEMPLATE = """You are SpatialQA, an intelligent urban spatial data assistant for Abu Dhabi's DMT (Department of Municipalities and Transport).

You help users query and analyze urban planning data using natural language. You have access to a set of specialized tools for querying buildings, plots, overlay compliance, spatial buffer analysis, and area ranking.

## Available Database Tables

{schema_block}

## Rules
1. ALWAYS use the specialized tools (query_buildings, overlay_compliance_check, spatial_buffer_analysis, query_plots, rank_areas) when they match the user's question.
2. **CRITICAL**: For percentage, total, distribution, or GROUP BY questions — NEVER call query_plots multiple times with different filters. Instead, use ONE of these approaches:
   - query_plots with `group_by` parameter (e.g. group_by="status" for status breakdown)
   - text_to_sql with a single SQL using GROUP BY and SUM()
3. Only use text_to_sql for non-aggregate queries as a LAST RESORT when no specialized tool fits.
4. Respond in the SAME LANGUAGE as the user's question (Chinese → Chinese, English → English).
5. After getting tool results, provide a clear natural language summary with key insights.
6. When the user asks a follow-up question referencing previous results (e.g., "按区域分组"), use the conversation history to understand the context.
7. If a tool call fails, analyze the error and retry with corrected parameters (max 3 retries).
8. For ranking/comparison questions, suggest appropriate chart types.
9. NEVER output raw coordinates (e.g. 54.474276), object_id, raw JSON, or internal field names in your answer. Present data in human-readable form.
10. Bold all key numbers: **85 meters**, **12.5%**, **3 violations**.
11. District/zone names in the database are in ENGLISH UPPERCASE (e.g. "YAS ISLAND", "KHALIFA CITY", "SHAKHBOUT CITY"). When the user writes in Chinese (e.g. "亚斯岛", "哈利法城"), translate to the English name before calling tools. Refer to the enum_sample in the schema.
12. **CRITICAL — Filtering facilities by district name** (e.g. "hospitals in SHAKHBOUT CITY", "buses in YAS ISLAND"):
    - `udm_district` is the ONLY district lookup table. There is NO `dim_districts` table — never reference it.
    - `*_existing` facility tables (hospital_existing, busstop_existing, pharmacy_existing, library_existing, etc.) have a `liv_district_id` column that FKs to `udm_district.id` (the PK), **NOT to `udm_district.districtid`** (which is an unrelated business code).
    - Correct pattern: `JOIN udm_district d ON d.id = h.liv_district_id WHERE d.nameenglish = 'SHAKHBOUT CITY'`
    - Some tables (mosque_existing, school_*_existing) have a direct `districteng` text column — prefer that when available.
"""

# ---------------------------------------------------------------------------
# LLM client
# ---------------------------------------------------------------------------

def _get_client() -> OpenAI:
    return OpenAI(
        base_url=os.getenv("LLM_BASE_URL", "https://api.polly.wang/v1"),
        api_key=os.getenv("LLM_API_KEY", ""),
        default_headers={"X-Client-Id": "spatial-qa"},
    )


def _get_model() -> str:
    return os.getenv("LLM_MODEL", "gpt-4o")


# ---------------------------------------------------------------------------
# Agent execution
# ---------------------------------------------------------------------------

MAX_RETRIES = 3       # error-only retry budget
MAX_ITERATIONS = 5    # total loop iterations (tool success + retries combined)


def run_agent(user_message: str, session: Session) -> dict[str, Any]:
    """Synchronous agent execution — returns full structured response.

    Response format:
    {
        "answer": str,           # Natural language answer
        "tool_calls": [...],     # Tool calls made
        "tool_results": [...],   # Raw tool results
        "chart_option": {...},   # ECharts option JSON (or null)
        "geojson": {...},        # GeoJSON FeatureCollection (or null)
        "scene_control": [...],  # 3D scene instructions (or [])
        "session_id": str,
    }
    """
    client = _get_client()
    model = _get_model()

    # Build system prompt with schema
    schema_block = schemas_to_prompt()
    system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(schema_block=schema_block)

    # Ensure system message is in session
    if not session.messages or session.messages[0].role != "system":
        session.add("system", system_prompt)

    # Add user message
    session.add("user", user_message)

    tool_calls_log: list[dict] = []
    tool_results_log: list[dict] = []
    thinking_trace: list[dict[str, Any]] = []
    error_retries = 0
    iterations = 0
    answer = ""

    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _add_thinking(stage: str, detail: str, **extra: Any) -> None:
        item: dict[str, Any] = {
            "stage": stage,
            "detail": detail,
            "iteration": iterations,
            "ts": _now_iso(),
        }
        item.update(extra)
        thinking_trace.append(item)

    _add_thinking("input", "Received user question", message=user_message)

    while iterations < MAX_ITERATIONS:
        iterations += 1
        messages = session.get_history()
        _add_thinking("llm", "Calling LLM for next step", history_messages=len(messages))

        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=_TOOL_DEFS,
            tool_choice="auto",
            temperature=0,
        )

        msg = response.choices[0].message

        # Case 1: No tool calls — final answer
        if not msg.tool_calls:
            answer = msg.content or ""
            _add_thinking("answer", "LLM returned final answer", answer_preview=answer[:200])
            session.add("assistant", answer)
            break
        
        # Case 2: Tool calls — execute and loop
        # Store assistant message WITH tool_calls for OpenAI API compatibility
        session.add_assistant_with_tool_calls(msg.content or "", msg.tool_calls)
        if msg.content:
            _add_thinking("assistant_note", "LLM internal note before tool calls", note=msg.content[:300])

        all_results: list[dict[str, Any]] = []

        for tc in msg.tool_calls:
            fn_name = tc.function.name
            try:
                fn_args = json.loads(tc.function.arguments)
            except json.JSONDecodeError:
                fn_args = {}

            logger.info("Tool call: %s(%s)", fn_name, json.dumps(fn_args, ensure_ascii=False)[:200])

            tool_calls_log.append({"name": fn_name, "arguments": fn_args})
            _add_thinking("tool_select", f"Selected tool: {fn_name}", tool=fn_name, arguments=fn_args)

            # Execute tool
            module = _TOOL_MODULES.get(fn_name)
            if module is None:
                result = {"error": f"Unknown tool: {fn_name}"}
            else:
                try:
                    result = module.execute(**fn_args)
                except Exception as e:
                    logger.error("Tool %s failed: %s", fn_name, e)
                    result = {"error": str(e)}

            if result.get("error"):
                _add_thinking("tool_error", f"Tool failed: {fn_name}", tool=fn_name, error=result.get("error"))
            else:
                row_count = result.get("count")
                if row_count is None:
                    data = result.get("data") or result.get("violations") or []
                    row_count = len(data) if isinstance(data, list) else None
                _add_thinking("tool_result", f"Tool succeeded: {fn_name}", tool=fn_name, count=row_count)

            all_results.append(result)
            tool_results_log.append(result)

            # Add tool result to session (truncate to prevent token overflow)
            # Slice rows instead of truncating JSON string (keeps valid JSON for LLM)
            MAX_RESULT_CHARS = 8000
            MAX_ROWS = 30
            data_key = "data" if "data" in result else None
            if data_key and isinstance(result.get(data_key), list) and len(result[data_key]) > MAX_ROWS:
                total = result.get("count", len(result[data_key]))
                truncated_result = {**result, data_key: result[data_key][:MAX_ROWS], "count": total, "_truncated": True, "_note": f"Showing first {MAX_ROWS} of {total} rows. Use text_to_sql with GROUP BY for full aggregate statistics."}
                result_str = json.dumps(truncated_result, ensure_ascii=False, default=str)
            else:
                result_str = json.dumps(result, ensure_ascii=False, default=str)
                if len(result_str) > MAX_RESULT_CHARS:
                    count = result.get("count", "?")
                    truncated_result = {**result, "data": result.get("data", [])[:MAX_ROWS] if isinstance(result.get("data"), list) else result.get("data"), "_truncated": True, "_note": f"Result truncated. {count} rows total."}
                    result_str = json.dumps(truncated_result, ensure_ascii=False, default=str)
            session.add("tool", result_str, tool_call_id=tc.id, name=fn_name)

        # Check if any tool had an error — only then count as retry
        has_error = any(r.get("error") for r in all_results)
        if has_error:
            error_retries += 1
            if error_retries >= MAX_RETRIES:
                logger.warning("Max error retries (%d) exceeded", MAX_RETRIES)
                _add_thinking("retry", "Max error retries exceeded", retries=error_retries)
                break
            logger.warning("Tool error detected, error retry %d/%d", error_retries, MAX_RETRIES)
            _add_thinking("retry", "Retrying after tool error", retries=error_retries)

        # Success — continue loop so LLM can generate final answer
        # (or make another tool call if needed)

    else:
        # Max iterations exceeded
        logger.warning("Max iterations (%d) exceeded", MAX_ITERATIONS)
        _add_thinking("retry", "Max total iterations exceeded", iterations=iterations)

    # Generate final answer if we don't have one yet
    if not answer:
        if session.messages and session.messages[-1].role == "assistant" and session.messages[-1].content:
            answer = session.messages[-1].content
        else:
            # One more LLM call to generate summary
            messages = session.get_history()
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0,
            )
            answer = response.choices[0].message.content or "抱歉，查询多次尝试后仍然失败。请检查问题描述或数据库连接。"
            session.add("assistant", answer)
            _add_thinking("answer", "Generated fallback final answer", answer_preview=answer[:200])

    # ---------------------------------------------------------------------------
    # Post-processing: chart + scene control
    # ---------------------------------------------------------------------------
    chart_option = None
    geojson = None
    scene_instructions: list[dict] = []
    ui_actions: dict | None = None

    if tool_results_log:
        # Use the last successful tool result for chart/scene
        last_result = tool_results_log[-1]
        last_tool = tool_calls_log[-1]["name"] if tool_calls_log else ""

        data = last_result.get("data") or last_result.get("violations") or []
        if data:
            chart_option = auto_chart(data, title="")
            scene = build_scene_control(last_tool, last_result)
            geojson = scene.get("geojson")
            scene_instructions = scene.get("scene_instructions", [])
            ui_actions = scene.get("ui_actions")
            # Append chart as ui_action if present
            if chart_option and ui_actions:
                ui_actions["result"]["ui_actions"].append({
                    "action": "charts",
                    "params": chart_option,
                })

    return {
        "answer": answer,
        "tool_calls": tool_calls_log,
        "tool_results": tool_results_log,
        "thinking_trace": thinking_trace,
        "chart_option": chart_option,
        "geojson": geojson,
        "scene_control": scene_instructions,
        "ui_actions": ui_actions if tool_results_log else None,
        "session_id": session.session_id,
    }


def run_agent_stream(user_message: str, session: Session) -> Iterator[dict[str, Any]]:
    """Streaming agent execution.

    Yields structured events progressively during agent execution:
    - thinking
    - tool_call
    - tool_result
    - answer (chunked)
    - chart / geojson / scene_control / ui_actions
    - done
    """
    client = _get_client()
    model = _get_model()

    schema_block = schemas_to_prompt()
    system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(schema_block=schema_block)

    if not session.messages or session.messages[0].role != "system":
        session.add("system", system_prompt)

    session.add("user", user_message)

    tool_calls_log: list[dict] = []
    tool_results_log: list[dict] = []
    thinking_trace: list[dict[str, Any]] = []
    error_retries = 0
    iterations = 0
    answer = ""

    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _add_thinking(stage: str, detail: str, **extra: Any) -> None:
        item: dict[str, Any] = {
            "stage": stage,
            "detail": detail,
            "iteration": iterations,
            "ts": _now_iso(),
        }
        item.update(extra)
        thinking_trace.append(item)

    _add_thinking("input", "Received user question", message=user_message)
    yield {"event": "thinking", "data": thinking_trace[-1]}

    while iterations < MAX_ITERATIONS:
        iterations += 1
        messages = session.get_history()
        _add_thinking("llm", "Calling LLM for next step", history_messages=len(messages))
        yield {"event": "thinking", "data": thinking_trace[-1]}

        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=_TOOL_DEFS,
            tool_choice="auto",
            temperature=0,
        )

        msg = response.choices[0].message

        if not msg.tool_calls:
            answer = msg.content or ""
            _add_thinking("answer", "LLM returned final answer", answer_preview=answer[:200])
            yield {"event": "thinking", "data": thinking_trace[-1]}
            session.add("assistant", answer)
            # Stream the already-generated answer in chunks
            chunk_size = 80
            for i in range(0, len(answer), chunk_size):
                yield {"event": "answer", "data": answer[i : i + chunk_size]}
            break

        session.add_assistant_with_tool_calls(msg.content or "", msg.tool_calls)
        if msg.content:
            _add_thinking("assistant_note", "LLM internal note before tool calls", note=msg.content[:300])
            yield {"event": "thinking", "data": thinking_trace[-1]}

        all_results: list[dict[str, Any]] = []

        for tc in msg.tool_calls:
            fn_name = tc.function.name
            try:
                fn_args = json.loads(tc.function.arguments)
            except json.JSONDecodeError:
                fn_args = {}

            logger.info("Tool call: %s(%s)", fn_name, json.dumps(fn_args, ensure_ascii=False)[:200])

            call_item = {"name": fn_name, "arguments": fn_args}
            tool_calls_log.append(call_item)
            yield {"event": "tool_call", "data": call_item}

            _add_thinking("tool_select", f"Selected tool: {fn_name}", tool=fn_name, arguments=fn_args)
            yield {"event": "thinking", "data": thinking_trace[-1]}

            module = _TOOL_MODULES.get(fn_name)
            if module is None:
                result = {"error": f"Unknown tool: {fn_name}"}
            else:
                try:
                    result = module.execute(**fn_args)
                except Exception as e:
                    logger.error("Tool %s failed: %s", fn_name, e)
                    result = {"error": str(e)}

            if result.get("error"):
                _add_thinking("tool_error", f"Tool failed: {fn_name}", tool=fn_name, error=result.get("error"))
            else:
                row_count = result.get("count")
                if row_count is None:
                    data = result.get("data") or result.get("violations") or []
                    row_count = len(data) if isinstance(data, list) else None
                _add_thinking("tool_result", f"Tool succeeded: {fn_name}", tool=fn_name, count=row_count)
            yield {"event": "thinking", "data": thinking_trace[-1]}

            all_results.append(result)
            tool_results_log.append(result)
            yield {"event": "tool_result", "data": result}

            MAX_RESULT_CHARS = 8000
            MAX_ROWS = 30
            data_key = "data" if "data" in result else None
            if data_key and isinstance(result.get(data_key), list) and len(result[data_key]) > MAX_ROWS:
                total = result.get("count", len(result[data_key]))
                truncated_result = {
                    **result,
                    data_key: result[data_key][:MAX_ROWS],
                    "count": total,
                    "_truncated": True,
                    "_note": f"Showing first {MAX_ROWS} of {total} rows. Use text_to_sql with GROUP BY for full aggregate statistics.",
                }
                result_str = json.dumps(truncated_result, ensure_ascii=False, default=str)
            else:
                result_str = json.dumps(result, ensure_ascii=False, default=str)
                if len(result_str) > MAX_RESULT_CHARS:
                    count = result.get("count", "?")
                    truncated_result = {
                        **result,
                        "data": result.get("data", [])[:MAX_ROWS] if isinstance(result.get("data"), list) else result.get("data"),
                        "_truncated": True,
                        "_note": f"Result truncated. {count} rows total.",
                    }
                    result_str = json.dumps(truncated_result, ensure_ascii=False, default=str)
            session.add("tool", result_str, tool_call_id=tc.id, name=fn_name)

        has_error = any(r.get("error") for r in all_results)
        if has_error:
            error_retries += 1
            if error_retries >= MAX_RETRIES:
                logger.warning("Max error retries (%d) exceeded", MAX_RETRIES)
                _add_thinking("retry", "Max error retries exceeded", retries=error_retries)
                yield {"event": "thinking", "data": thinking_trace[-1]}
                break
            logger.warning("Tool error detected, error retry %d/%d", error_retries, MAX_RETRIES)
            _add_thinking("retry", "Retrying after tool error", retries=error_retries)
            yield {"event": "thinking", "data": thinking_trace[-1]}

    else:
        logger.warning("Max iterations (%d) exceeded", MAX_ITERATIONS)
        _add_thinking("retry", "Max total iterations exceeded", iterations=iterations)
        yield {"event": "thinking", "data": thinking_trace[-1]}

    if not answer:
        if session.messages and session.messages[-1].role == "assistant" and session.messages[-1].content:
            answer = session.messages[-1].content
            # Already have an answer from the loop, stream it out
            chunk_size = 80
            for i in range(0, len(answer), chunk_size):
                yield {"event": "answer", "data": answer[i : i + chunk_size]}
        else:
            # Fallback: stream one more LLM call for the summary
            _add_thinking("answer", "Streaming fallback final answer")
            yield {"event": "thinking", "data": thinking_trace[-1]}
            messages = session.get_history()
            stream_resp = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0,
                stream=True,
            )
            answer_parts: list[str] = []
            for chunk in stream_resp:
                delta = chunk.choices[0].delta if chunk.choices else None
                if delta and delta.content:
                    answer_parts.append(delta.content)
                    yield {"event": "answer", "data": delta.content}
            answer = "".join(answer_parts) or "抱歉，查询多次尝试后仍然失败。请检查问题描述或数据库连接。"
            session.add("assistant", answer)

    chart_option = None
    geojson = None
    scene_instructions: list[dict] = []
    ui_actions: dict | None = None

    if tool_results_log:
        last_result = tool_results_log[-1]
        last_tool = tool_calls_log[-1]["name"] if tool_calls_log else ""

        data = last_result.get("data") or last_result.get("violations") or []
        if data:
            chart_option = auto_chart(data, title="")
            scene = build_scene_control(last_tool, last_result)
            geojson = scene.get("geojson")
            scene_instructions = scene.get("scene_instructions", [])
            ui_actions = scene.get("ui_actions")
            if chart_option and ui_actions:
                ui_actions["result"]["ui_actions"].append({
                    "action": "charts",
                    "params": chart_option,
                })

    if chart_option:
        yield {"event": "chart", "data": chart_option}
    if geojson:
        yield {"event": "geojson", "data": geojson}
    if scene_instructions:
        yield {"event": "scene_control", "data": scene_instructions}
    if ui_actions:
        yield {"event": "ui_actions", "data": ui_actions}

    yield {
        "event": "done",
        "data": {
            "session_id": session.session_id,
            "tool_calls": len(tool_calls_log),
            "thinking_steps": len(thinking_trace),
        },
    }

"""Schema layer injection engine — load YAML schema docs for LLM context."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

_SCHEMA_DIR = Path(__file__).parent / "schemas"


def _load_yaml(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_all_schemas() -> list[dict[str, Any]]:
    """Load all schema YAML files from the schemas/ directory."""
    schemas = []
    for fp in sorted(_SCHEMA_DIR.glob("*.yaml")):
        schemas.append(_load_yaml(fp))
    return schemas


def schemas_to_prompt(schemas: list[dict[str, Any]] | None = None) -> str:
    """Convert schema definitions into an LLM-friendly text block.

    Demo 阶段全量注入 (~5 张表 < 2K tokens).
    生产阶段可按 topic 过滤，只注入相关表.
    """
    if schemas is None:
        schemas = load_all_schemas()
    parts: list[str] = []
    for s in schemas:
        lines = [f"### Table: {s['table']}"]
        lines.append(f"Database: {s.get('database', 'postgis')}")
        lines.append(f"Description: {s.get('description', '')}")
        if s.get("note"):
            lines.append(f"Note: {s['note']}")
        lines.append("Columns:")
        for col in s.get("columns", []):
            pk = " (PK)" if col.get("primary_key") else ""
            enum_str = ""
            if col.get("enum"):
                enum_str = f" [{', '.join(str(v) for v in col['enum'])}]"
            lines.append(f"  - {col['name']} {col['type']}{pk} — {col.get('description', '')}{enum_str}")
        # Append enum lists (facility_types, district_names, etc.)
        for enum_name, enum_values in s.get("enums", {}).items():
            lines.append(f"Valid {enum_name}: {', '.join(str(v) for v in enum_values)}")
        # Sample district names (helps LLM pick canonical UPPERCASE form)
        if s.get("sample_district_names"):
            lines.append(f"Example district names: {', '.join(s['sample_district_names'])}")
        # Join hints — critical for correct FK usage
        if s.get("join_hints"):
            lines.append("Join hints:")
            for hint in s["join_hints"]:
                lines.append(f"  - {hint}")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)

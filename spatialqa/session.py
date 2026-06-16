"""Multi-turn dialog session management with sliding window."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Message:
    role: str  # "user" | "assistant" | "tool"
    content: str
    timestamp: float = field(default_factory=time.time)
    tool_call_id: str | None = None
    name: str | None = None  # tool name
    tool_calls: list[dict[str, Any]] | None = None  # OpenAI tool_calls on assistant msgs


@dataclass
class Session:
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    messages: list[Message] = field(default_factory=list)
    max_turns: int = 10  # sliding window: keep last N user+assistant pairs
    created_at: float = field(default_factory=time.time)

    def add(self, role: str, content: str, **kwargs: Any) -> None:
        self.messages.append(Message(role=role, content=content, **kwargs))

    def add_assistant_with_tool_calls(self, content: str, tool_calls_raw: list) -> None:
        """Add an assistant message that contains tool_calls (OpenAI format).

        Serializes the raw tool_calls objects into dicts for later replay.
        """
        serialized = []
        for tc in tool_calls_raw:
            serialized.append({
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            })
        self.messages.append(Message(
            role="assistant",
            content=content or "",
            tool_calls=serialized,
        ))

    def get_history(self) -> list[dict[str, Any]]:
        """Return messages formatted for OpenAI chat API, with sliding window."""
        # Keep system messages + last N*2 messages
        system_msgs = [m for m in self.messages if m.role == "system"]
        non_system = [m for m in self.messages if m.role != "system"]
        windowed = non_system[-(self.max_turns * 2) :]
        result = []
        for m in system_msgs + windowed:
            d: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.tool_call_id:
                d["tool_call_id"] = m.tool_call_id
            if m.name:
                d["name"] = m.name
            if m.tool_calls:
                d["tool_calls"] = m.tool_calls
            result.append(d)
        return result


class SessionManager:
    """In-memory session store. Production would use Redis/DB."""

    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def get_or_create(self, session_id: str | None = None) -> Session:
        if session_id and session_id in self._sessions:
            return self._sessions[session_id]
        s = Session(session_id=session_id or uuid.uuid4().hex[:12])
        self._sessions[s.session_id] = s
        return s

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

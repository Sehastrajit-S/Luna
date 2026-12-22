"""Inputs shared by tool handlers."""

from dataclasses import dataclass

from sqlalchemy.orm import Session


@dataclass(frozen=True)
class ToolCall:
    tool_name: str
    args: dict
    db: Session
    conversation_id: int

"""Shared data structures for static and AI-assisted code analysis."""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class DetectedFinding:
    rule_id: Optional[str]
    title: str
    description: str
    severity: str  # critical | high | medium | low | informational
    category: str
    line_start: Optional[int]
    line_end: Optional[int]
    column_number: Optional[int]
    confidence: float
    detection_source: str  # Static Analysis | Gemini AI
    suggested_resolution: Optional[str] = None

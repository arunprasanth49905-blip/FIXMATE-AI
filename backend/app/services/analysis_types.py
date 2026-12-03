"""Shared data structures for static and AI-assisted code analysis."""

from dataclasses import dataclass
import hashlib
import re
from typing import Iterable, Optional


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


def compute_finding_fingerprint(
    relative_path: str,
    rule_id: Optional[str],
    category: str,
    title: str,
    line_start: Optional[int],
) -> str:
    """Compute a deterministic, secret-free SHA-256 identity for an analysis finding."""
    norm_path = relative_path.replace("\\", "/").strip().lower()
    norm_rule = (rule_id or "none").strip().upper()
    norm_cat = category.strip().lower()
    norm_title = " ".join(re.sub(r"[^a-z0-9]+", " ", title.lower()).split())
    norm_line = str(line_start) if line_start is not None else "none"
    payload = f"{norm_path}|{norm_rule}|{norm_cat}|{norm_title}|{norm_line}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def diff_finding_fingerprints(
    previous_items: Iterable[tuple[str, DetectedFinding]],
    current_items: Iterable[tuple[str, DetectedFinding]],
) -> dict[str, set[str]]:
    """Classify findings across runs into recurring, resolved, and newly_introduced."""
    prev_fps = {
        compute_finding_fingerprint(rel, f.rule_id, f.category, f.title, f.line_start)
        for rel, f in previous_items
    }
    curr_fps = {
        compute_finding_fingerprint(rel, f.rule_id, f.category, f.title, f.line_start)
        for rel, f in current_items
    }
    return {
        "recurring": prev_fps & curr_fps,
        "resolved": prev_fps - curr_fps,
        "newly_introduced": curr_fps - prev_fps,
    }

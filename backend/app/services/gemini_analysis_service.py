"""Gemini-assisted bug detection service with secret redaction and structured JSON validation."""

import asyncio
import json
import re
from typing import Any, Optional

from app.core.config import Settings
from app.core.logging import get_logger
from app.services.analysis_types import DetectedFinding
from app.services.gemini_service import GENAI_SDK_AVAILABLE, genai, genai_types

logger = get_logger(__name__)

_SECRET_SCRUB_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"sk-[0-9A-Za-z\-_]{16,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"ghp_[0-9A-Za-z]{20,}"), "[REDACTED_GITHUB_TOKEN]"),
    (
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (
        re.compile(r"([a-zA-Z][a-zA-Z0-9+\-.]*://[^:\s/'\"`]+:)([^@\s/'\"`]+)(@)"),
        r"\1[REDACTED]\3",
    ),
    (
        re.compile(r"(?i)(Bearer\s+)([A-Za-z0-9\-._~+/]+=*)"),
        r"\1[REDACTED_TOKEN]",
    ),
    (
        re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*([=:])\s*['\"][^'\"]{4,}['\"]"),
        r"\1\2 '[REDACTED]'",
    ),
]

_VALID_SEVERITIES = {"critical", "high", "medium", "low", "informational"}


def redact_secrets_from_source(source_code: str) -> str:
    """Scrub potential credentials and keys from source text before AI submission."""
    scrubbed = source_code
    for pattern, replacement in _SECRET_SCRUB_PATTERNS:
        scrubbed = pattern.sub(replacement, scrubbed)
    return scrubbed


class GeminiAnalysisService:
    """Performs bounded, advisory Gemini bug detection on sanitized source snippets."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _build_prompt(
        self, files: list[tuple[str, str, str]]
    ) -> tuple[str, list[str]]:
        """
        Build a bounded prompt from [(relative_path, language, source_code)].

        Returns (prompt_text, included_relative_paths).
        """
        header = (
            "You are a senior software security and reliability reviewer.\n"
            "Analyze the following source files for real software bugs, logic errors, "
            "resource leaks, and security vulnerabilities.\n"
            "Return ONLY a JSON array of objects with these fields:\n"
            '  "relative_path": string,\n'
            '  "title": string (max 120 chars),\n'
            '  "description": string,\n'
            '  "severity": one of ["critical", "high", "medium", "low", "informational"],\n'
            '  "category": string,\n'
            '  "line_start": integer or null,\n'
            '  "column_number": integer or null,\n'
            '  "confidence": number between 0.0 and 1.0,\n'
            '  "suggested_resolution": string\n'
            "If no bugs are found, return [].\n\n"
        )

        budget = self._settings.gemini_max_prompt_chars - len(header)
        chunks: list[str] = []
        included: list[str] = []

        for rel_path, language, raw_source in files:
            scrubbed = redact_secrets_from_source(raw_source)
            numbered_lines = "\n".join(
                f"{idx}: {line}" for idx, line in enumerate(scrubbed.splitlines(), start=1)
            )
            block = f"=== FILE: {rel_path} ({language}) ===\n{numbered_lines}\n\n"
            if len(block) <= budget:
                chunks.append(block)
                included.append(rel_path)
                budget -= len(block)

        return header + "".join(chunks), included

    def _parse_findings_json(
        self, raw_text: str, valid_paths: set[str]
    ) -> dict[str, list[DetectedFinding]]:
        """Parse and strictly validate Gemini JSON output."""
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)

        parsed: Any = json.loads(cleaned)
        if isinstance(parsed, dict) and "findings" in parsed:
            parsed = parsed["findings"]
        if not isinstance(parsed, list):
            raise ValueError("Gemini response JSON must be an array of findings.")

        by_file: dict[str, list[DetectedFinding]] = {}
        for item in parsed[:50]:
            if not isinstance(item, dict):
                continue
            rel_path = str(item.get("relative_path") or "").strip()
            if rel_path not in valid_paths:
                continue
            title = str(item.get("title") or "").strip()[:250]
            description = str(item.get("description") or "").strip()[:4000]
            if not title or not description:
                continue

            severity_raw = str(item.get("severity") or "medium").strip().lower()
            severity = severity_raw if severity_raw in _VALID_SEVERITIES else "medium"
            category = str(item.get("category") or "ai-review").strip()[:60] or "ai-review"

            line_raw = item.get("line_start")
            line_start = int(line_raw) if isinstance(line_raw, int) and line_raw >= 1 else None

            col_raw = item.get("column_number")
            col_num = int(col_raw) if isinstance(col_raw, int) and col_raw >= 1 else None

            conf_raw = item.get("confidence")
            try:
                confidence = float(conf_raw) if conf_raw is not None else 0.7
            except (TypeError, ValueError):
                confidence = 0.7
            confidence = max(0.0, min(1.0, confidence))

            resolution = item.get("suggested_resolution")
            suggested = str(resolution).strip()[:2000] if resolution else None

            by_file.setdefault(rel_path, []).append(
                DetectedFinding(
                    rule_id="AI001",
                    title=title,
                    description=description,
                    severity=severity,
                    category=category,
                    line_start=line_start,
                    line_end=line_start,
                    column_number=col_num,
                    confidence=confidence,
                    detection_source="Gemini AI",
                    suggested_resolution=suggested,
                )
            )
        return by_file

    def _call_gemini_sync(self, prompt: str) -> str:
        client = genai.Client(api_key=self._settings.gemini_api_key.strip())
        config = genai_types.GenerateContentConfig(
            max_output_tokens=self._settings.gemini_max_output_tokens,
            temperature=0.1,
            response_mime_type="application/json",
        )
        response = client.models.generate_content(
            model=self._settings.gemini_model,
            contents=prompt,
            config=config,
        )
        return (getattr(response, "text", None) or "").strip()

    async def analyze_files(
        self, files: list[tuple[str, str, str]]
    ) -> tuple[dict[str, list[DetectedFinding]], str, Optional[str]]:
        """
        Analyze sanitized files via Gemini.

        Returns (findings_by_rel_path, gemini_status, error_message).
        gemini_status in {'completed', 'unavailable', 'failed', 'skipped'}.
        """
        if not files:
            return {}, "skipped", None

        if not GENAI_SDK_AVAILABLE or not self._settings.is_gemini_configured:
            return (
                {},
                "unavailable",
                "Gemini API key is not configured; static analysis completed independently.",
            )

        prompt, included_paths = self._build_prompt(files)
        if not included_paths:
            return (
                {},
                "skipped",
                "Files exceeded the Gemini prompt budget; static analysis completed independently.",
            )

        try:
            raw_text = await asyncio.wait_for(
                asyncio.to_thread(self._call_gemini_sync, prompt),
                timeout=float(self._settings.gemini_timeout_seconds),
            )
            parsed = self._parse_findings_json(raw_text, set(included_paths))
            return parsed, "completed", None
        except (TimeoutError, asyncio.TimeoutError):
            return (
                {},
                "failed",
                f"Gemini analysis timed out after {self._settings.gemini_timeout_seconds}s.",
            )
        except (json.JSONDecodeError, ValueError) as exc:
            logger.warning("Malformed Gemini analysis JSON: %s", exc)
            return {}, "failed", "Gemini returned malformed JSON output; static findings preserved."
        except Exception as exc:
            raw_msg = redact_secrets_from_source(str(exc))
            api_key = self._settings.gemini_api_key.strip()
            if api_key:
                raw_msg = raw_msg.replace(api_key, "[REDACTED]")
            lowered = raw_msg.lower()
            if "429" in lowered or "quota" in lowered or "resource_exhausted" in lowered:
                return {}, "failed", "Gemini API quota or rate limit exceeded."
            if "401" in lowered or "403" in lowered or "api_key_invalid" in lowered:
                return {}, "failed", "Gemini API key was rejected."
            if "404" in lowered or "not found" in lowered:
                return {}, "failed", "Configured Gemini model was not found or is unavailable."
            if isinstance(exc, (ConnectionError, OSError)) or "network" in lowered or "connect" in lowered:
                return {}, "failed", "Network error while contacting Gemini API."
            logger.warning("Gemini analysis failed: %s", raw_msg)
            detail = " ".join(raw_msg.split())[:160]
            msg = (
                f"Gemini analysis failed due to an upstream error ({type(exc).__name__}: {detail})."
                if detail
                else f"Gemini analysis failed due to an upstream error ({type(exc).__name__})."
            )
            return {}, "failed", msg

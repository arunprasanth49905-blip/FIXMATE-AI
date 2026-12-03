"""Gemini-assisted code repair generation with secret redaction and strict validation."""

import asyncio
from dataclasses import dataclass
import json
import re
from typing import Any

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.services.gemini_analysis_service import redact_secrets_from_source
from app.services.gemini_service import GENAI_SDK_AVAILABLE, genai, genai_types

logger = get_logger(__name__)


@dataclass(frozen=True)
class GeneratedRepairProposal:
    summary: str
    explanation: str
    expected_impact: str
    potential_risks: str
    verification_recommendations: str
    proposed_content: str


class GeminiRepairService:
    """Generates bounded, validated code repair proposals via Gemini without touching disk."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _build_prompt(
        self,
        *,
        relative_path: str,
        language: str,
        source_code: str,
        finding_title: str,
        finding_description: str,
        rule_id: str | None,
        severity: str,
        line_start: int | None,
    ) -> str:
        scrubbed_source = redact_secrets_from_source(source_code)
        max_source_chars = max(2000, self._settings.gemini_max_prompt_chars - 2500)
        if len(scrubbed_source) > max_source_chars:
            raise AppException(
                message="Source file exceeds the maximum prompt size for AI repair generation.",
                code="SOURCE_TOO_LARGE_FOR_AI",
                status_code=400,
            )

        numbered_lines = "\n".join(
            f"{idx}: {line}" for idx, line in enumerate(scrubbed_source.splitlines(), start=1)
        )
        return (
            "You are a senior software engineer producing a minimal, safe code repair.\n"
            "Fix ONLY the reported issue in the target file. Preserve unrelated code, formatting, "
            "and public interfaces. Do not invent unnecessary dependencies or refactor unrelated code.\n"
            "Return ONLY a single JSON object with these exact string fields:\n"
            '  "summary": short 1-sentence summary (max 200 chars),\n'
            '  "explanation": clear explanation of the root cause and fix,\n'
            '  "expected_impact": expected behavioral impact of the repair,\n'
            '  "potential_risks": potential edge cases or regressions to check,\n'
            '  "verification_recommendations": how to verify the fix,\n'
            '  "proposed_content": the COMPLETE updated source file text (without line numbers).\n\n'
            f"Target File: {relative_path} ({language})\n"
            f"Finding Title: {finding_title}\n"
            f"Rule ID: {rule_id or 'N/A'}\n"
            f"Severity: {severity}\n"
            f"Line: {line_start if line_start is not None else 'Unknown'}\n"
            f"Description: {finding_description}\n\n"
            f"=== ORIGINAL SOURCE ({relative_path}) ===\n"
            f"{numbered_lines}\n"
        )

    def _parse_response(self, raw_text: str, original_content: str) -> GeneratedRepairProposal:
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)

        try:
            parsed: Any = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise AppException(
                message="Gemini returned malformed JSON for the repair proposal.",
                code="INVALID_REPAIR_OUTPUT",
                status_code=502,
            ) from exc

        if not isinstance(parsed, dict):
            raise AppException(
                message="Gemini repair output must be a JSON object.",
                code="INVALID_REPAIR_OUTPUT",
                status_code=502,
            )

        summary = str(parsed.get("summary") or "").strip()[:250]
        explanation = str(parsed.get("explanation") or "").strip()[:4000]
        expected_impact = str(parsed.get("expected_impact") or "Resolves the reported finding.").strip()[:2000]
        potential_risks = str(parsed.get("potential_risks") or "Review diff before applying.").strip()[:2000]
        verification_recommendations = str(
            parsed.get("verification_recommendations")
            or "Run static verification and inspect the updated file."
        ).strip()[:2000]
        proposed_content = parsed.get("proposed_content")

        if not summary or not explanation or not isinstance(proposed_content, str):
            raise AppException(
                message="Gemini repair output is missing required fields (summary, explanation, or proposed_content).",
                code="INVALID_REPAIR_OUTPUT",
                status_code=502,
            )

        if not proposed_content.strip():
            raise AppException(
                message="Gemini returned empty proposed source content.",
                code="INVALID_REPAIR_OUTPUT",
                status_code=502,
            )

        if "\x00" in proposed_content:
            raise AppException(
                message="Gemini repair output contained invalid null bytes.",
                code="INVALID_REPAIR_OUTPUT",
                status_code=502,
            )

        proposed_bytes = proposed_content.encode("utf-8")
        if len(proposed_bytes) > self._settings.max_file_size_bytes:
            raise AppException(
                message="Generated repair exceeds maximum allowed file size.",
                code="INVALID_REPAIR_OUTPUT",
                status_code=502,
            )

        if proposed_content == original_content:
            raise AppException(
                message="Gemini proposed content is identical to the original source.",
                code="INVALID_REPAIR_OUTPUT",
                status_code=502,
            )

        return GeneratedRepairProposal(
            summary=summary,
            explanation=explanation,
            expected_impact=expected_impact,
            potential_risks=potential_risks,
            verification_recommendations=verification_recommendations,
            proposed_content=proposed_content,
        )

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

    async def generate_repair(
        self,
        *,
        relative_path: str,
        language: str,
        source_code: str,
        finding_title: str,
        finding_description: str,
        rule_id: str | None,
        severity: str,
        line_start: int | None,
    ) -> GeneratedRepairProposal:
        if not GENAI_SDK_AVAILABLE or not self._settings.is_gemini_configured:
            raise AppException(
                message="Gemini API key is not configured; cannot generate AI repair.",
                code="GEMINI_UNAVAILABLE",
                status_code=503,
            )

        prompt = self._build_prompt(
            relative_path=relative_path,
            language=language,
            source_code=source_code,
            finding_title=finding_title,
            finding_description=finding_description,
            rule_id=rule_id,
            severity=severity,
            line_start=line_start,
        )

        try:
            raw_text = await asyncio.wait_for(
                asyncio.to_thread(self._call_gemini_sync, prompt),
                timeout=float(self._settings.gemini_timeout_seconds),
            )
            return self._parse_response(raw_text, source_code)
        except AppException:
            raise
        except (TimeoutError, asyncio.TimeoutError) as exc:
            raise AppException(
                message=f"Gemini repair generation timed out after {self._settings.gemini_timeout_seconds}s.",
                code="GEMINI_TIMEOUT",
                status_code=504,
            ) from exc
        except Exception as exc:
            raw_msg = redact_secrets_from_source(str(exc))
            api_key = self._settings.gemini_api_key.strip()
            if api_key:
                raw_msg = raw_msg.replace(api_key, "[REDACTED]")
            lowered = raw_msg.lower()
            if "429" in lowered or "quota" in lowered or "resource_exhausted" in lowered:
                msg = "Gemini API quota or rate limit exceeded."
            elif "401" in lowered or "403" in lowered or "api_key_invalid" in lowered:
                msg = "Gemini API key was rejected."
            elif isinstance(exc, (ConnectionError, OSError)) or "network" in lowered or "connect" in lowered:
                msg = "Network error while contacting Gemini API."
            else:
                detail = " ".join(raw_msg.split())[:160]
                msg = (
                    f"Gemini repair generation failed ({type(exc).__name__}: {detail})."
                    if detail
                    else f"Gemini repair generation failed ({type(exc).__name__})."
                )
            logger.warning("Gemini repair generation failed: %s", raw_msg)
            raise AppException(
                message=msg,
                code="REPAIR_GENERATION_FAILED",
                status_code=502,
            ) from exc

"""Dispatcher for deterministic language-specific static analysis."""

from app.services.analysis_types import DetectedFinding
from app.services.javascript_analysis_service import JavaScriptAnalysisService
from app.services.python_analysis_service import PythonAnalysisService
from app.services.typescript_analysis_service import TypeScriptAnalysisService


class StaticAnalysisService:
    """Routes source files to deterministic Python, JavaScript, or TypeScript analyzers."""

    def __init__(self) -> None:
        self._python = PythonAnalysisService()
        self._javascript = JavaScriptAnalysisService()
        self._typescript = TypeScriptAnalysisService()

    def analyze_file(self, language: str, source_code: str) -> tuple[list[DetectedFinding], bool]:
        """Run static analysis for the given language. Returns (findings, parse_failed)."""
        if language == "Python":
            return self._python.analyze(source_code)
        if language == "JavaScript":
            return self._javascript.analyze(source_code)
        if language == "TypeScript":
            return self._typescript.analyze(source_code)
        return [], False

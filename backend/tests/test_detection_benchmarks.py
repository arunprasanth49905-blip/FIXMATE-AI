"""Deterministic benchmark runner and regression tests for static bug detection."""

from collections import Counter, defaultdict
import json
from pathlib import Path
import time
from typing import Any

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService

BENCHMARK_DIR = Path(__file__).resolve().parent / "fixtures" / "benchmarks"
MANIFEST_PATH = BENCHMARK_DIR / "manifest.json"
PROJECT_MANIFEST_PATH = BENCHMARK_DIR / "projects" / "manifest.json"


def _safe_div(num: float, den: float) -> float:
    return num / den if den > 0 else 0.0


def _compute_metrics_dict(tp: int, fp: int, tn: int, fn: int) -> dict[str, Any]:
    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = _safe_div(2 * precision * recall, precision + recall)
    specificity = _safe_div(tn, tn + fp)
    accuracy = _safe_div(tp + tn, tp + fp + tn + fn)
    return {
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "specificity": round(specificity, 4),
        "accuracy": round(accuracy, 4),
    }


def run_benchmark_suite() -> dict[str, Any]:
    """Run StaticAnalysisService deterministically over all labeled benchmark fixtures."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    svc = StaticAnalysisService()

    overall = Counter(tp=0, fp=0, tn=0, fn=0, duplicates=0, syntax_tp=0, syntax_fp=0, syntax_fn=0)
    by_lang: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)
    per_fixture: list[dict[str, Any]] = []

    for entry in manifest["fixtures"]:
        fixture_path = BENCHMARK_DIR / entry["path"]
        source_code = fixture_path.read_text(encoding="utf-8")
        language = entry["language"]
        expected_list: list[str] = list(entry["expected_rules"])
        expected_counts = Counter(expected_list)
        is_syntax_expected = bool(entry.get("is_syntax_error", False))

        findings, parse_failed = svc.analyze_file(language, source_code)
        actual_counts = Counter(f.rule_id for f in findings if f.rule_id)

        unique_keys = {(f.rule_id, f.line_start, f.title) for f in findings}
        duplicates = len(findings) - len(unique_keys)
        overall["duplicates"] += duplicates

        if is_syntax_expected and parse_failed:
            overall["syntax_tp"] += 1
        elif not is_syntax_expected and parse_failed:
            overall["syntax_fp"] += 1
        elif is_syntax_expected and not parse_failed:
            overall["syntax_fn"] += 1

        all_rules = set(expected_counts.keys()) | set(actual_counts.keys())
        fix_tp = 0
        fix_fp = 0
        fix_fn = 0
        fix_tn = 0

        for rule_id in all_rules:
            exp_n = expected_counts.get(rule_id, 0)
            act_n = actual_counts.get(rule_id, 0)
            tp = min(exp_n, act_n)
            fp = max(0, act_n - exp_n)
            fn = max(0, exp_n - act_n)
            fix_tp += tp
            fix_fp += fp
            fix_fn += fn
            by_rule[rule_id]["tp"] += tp
            by_rule[rule_id]["fp"] += fp
            by_rule[rule_id]["fn"] += fn
            by_rule[rule_id]["expected"] += exp_n

        if not expected_list and not findings:
            fix_tn = 1

        overall["tp"] += fix_tp
        overall["fp"] += fix_fp
        overall["tn"] += fix_tn
        overall["fn"] += fix_fn

        by_lang[language]["tp"] += fix_tp
        by_lang[language]["fp"] += fix_fp
        by_lang[language]["tn"] += fix_tn
        by_lang[language]["fn"] += fix_fn

        per_fixture.append(
            {
                "id": entry["id"],
                "language": language,
                "expected": expected_list,
                "actual": [f.rule_id for f in findings],
                "parse_failed": parse_failed,
                "tp": fix_tp,
                "fp": fix_fp,
                "tn": fix_tn,
                "fn": fix_fn,
            }
        )

    return {
        "fixture_count": len(manifest["fixtures"]),
        "overall": _compute_metrics_dict(
            overall["tp"], overall["fp"], overall["tn"], overall["fn"]
        ),
        "duplicates": overall["duplicates"],
        "syntax_tracking": {
            "syntax_tp": overall["syntax_tp"],
            "syntax_fp": overall["syntax_fp"],
            "syntax_fn": overall["syntax_fn"],
        },
        "by_language": {
            lang: _compute_metrics_dict(c["tp"], c["fp"], c["tn"], c["fn"])
            for lang, c in sorted(by_lang.items())
        },
        "by_rule": {
            rule: {
                **_compute_metrics_dict(c["tp"], c["fp"], 0, c["fn"]),
                "expected_count": c["expected"],
                "insufficient_evidence": c["expected"] < 2,
            }
            for rule, c in sorted(by_rule.items())
        },
        "fixtures": per_fixture,
    }


def test_detection_benchmark_accuracy_and_determinism() -> None:
    report1 = run_benchmark_suite()
    report2 = run_benchmark_suite()
    assert report1 == report2
    assert report1["duplicates"] == 0
    assert report1["overall"]["precision"] >= 0.95
    assert report1["overall"]["recall"] >= 0.90
    assert report1["overall"]["f1"] >= 0.92


def _infer_lang(rel: str) -> str:
    lower = rel.lower()
    if lower.endswith(".py"):
        return "Python"
    if lower.endswith((".ts", ".tsx")):
        return "TypeScript"
    if lower.endswith((".js", ".jsx")):
        return "JavaScript"
    if lower.endswith(".json"):
        return "JSON"
    return "Text"


def run_project_benchmark_suite() -> dict[str, Any]:
    """Run file-level + ProjectGraphService deterministically over multi-file Phase 6 projects."""
    manifest = json.loads(PROJECT_MANIFEST_PATH.read_text(encoding="utf-8"))
    static_svc = StaticAnalysisService()
    graph_svc = ProjectGraphService()

    overall = Counter(tp=0, fp=0, tn=0, fn=0)
    by_lang: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)
    per_project: list[dict[str, Any]] = []
    t_start = time.perf_counter()

    for entry in manifest["projects"]:
        proj_root = BENCHMARK_DIR / "projects" / entry["root"]
        language = entry["language"]
        expected_list: list[str] = list(entry["expected_rules"])
        expected_counts = Counter(expected_list)

        pfiles: list[ProjectFile] = []
        source_by_id: dict[int, str] = {}
        tsconfig_text: str | None = None
        all_findings = []

        for idx, rel in enumerate(entry["files"], start=1):
            src = (proj_root / rel).read_text(encoding="utf-8")
            lang = _infer_lang(rel)
            if rel == "tsconfig.json":
                tsconfig_text = src
                continue
            pf = ProjectFile(
                id=idx,
                project_id=1,
                relative_path=rel,
                language=lang,
                size_bytes=len(src.encode("utf-8")),
                status="active",
            )
            pfiles.append(pf)
            source_by_id[idx] = src
            f_items, _ = static_svc.analyze_file(lang, src)
            all_findings.extend(f_items)

        graph_by_file, _ = graph_svc.analyze_dependencies(
            pfiles,
            source_by_id,
            is_full_project=True,
            tsconfig_text=tsconfig_text,
        )
        for items in graph_by_file.values():
            all_findings.extend(items)

        actual_counts = Counter(f.rule_id for f in all_findings if f.rule_id)
        all_rules = set(expected_counts.keys()) | set(actual_counts.keys())
        proj_tp = proj_fp = proj_fn = proj_tn = 0

        for rule_id in all_rules:
            exp_n = expected_counts.get(rule_id, 0)
            act_n = actual_counts.get(rule_id, 0)
            tp = min(exp_n, act_n)
            fp = max(0, act_n - exp_n)
            fn = max(0, exp_n - act_n)
            proj_tp += tp
            proj_fp += fp
            proj_fn += fn
            by_rule[rule_id]["tp"] += tp
            by_rule[rule_id]["fp"] += fp
            by_rule[rule_id]["fn"] += fn
            by_rule[rule_id]["expected"] += exp_n

        if not expected_list and not all_findings:
            proj_tn = 1

        overall["tp"] += proj_tp
        overall["fp"] += proj_fp
        overall["tn"] += proj_tn
        overall["fn"] += proj_fn
        by_lang[language]["tp"] += proj_tp
        by_lang[language]["fp"] += proj_fp
        by_lang[language]["tn"] += proj_tn
        by_lang[language]["fn"] += proj_fn

        per_project.append(
            {
                "id": entry["id"],
                "language": language,
                "expected": expected_list,
                "actual": sorted(f.rule_id for f in all_findings if f.rule_id),
                "tp": proj_tp,
                "fp": proj_fp,
                "tn": proj_tn,
                "fn": proj_fn,
            }
        )

    latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
    return {
        "project_count": len(manifest["projects"]),
        "latency_ms": latency_ms,
        "overall": _compute_metrics_dict(
            overall["tp"], overall["fp"], overall["tn"], overall["fn"]
        ),
        "by_language": {
            lang: _compute_metrics_dict(c["tp"], c["fp"], c["tn"], c["fn"])
            for lang, c in sorted(by_lang.items())
        },
        "by_rule": {
            rule: {
                **_compute_metrics_dict(c["tp"], c["fp"], 0, c["fn"]),
                "expected_count": c["expected"],
                "insufficient_evidence": c["expected"] < 2,
            }
            for rule, c in sorted(by_rule.items())
        },
        "projects": per_project,
    }


def test_phase6_project_benchmarks_and_scoring_validation() -> None:
    # Validate scoring helper math directly
    m = _compute_metrics_dict(tp=8, fp=2, tn=3, fn=1)
    assert m["precision"] == round(8 / 10, 4)
    assert m["recall"] == round(8 / 9, 4)
    assert m["specificity"] == round(3 / 5, 4)
    assert m["accuracy"] == round(11 / 14, 4)

    p1 = run_project_benchmark_suite()
    p2 = run_project_benchmark_suite()
    assert p1["overall"] == p2["overall"]
    assert p1["projects"] == p2["projects"]
    assert p1["overall"]["precision"] >= 0.90
    assert p1["overall"]["recall"] >= 0.90

"""Lightweight, read-only project dependency graph analysis for Python, JS, and TS."""

import ast
from collections import defaultdict
from pathlib import PurePosixPath
import re
from typing import Optional

from app.models.project_file import ProjectFile
from app.services.analysis_types import DetectedFinding
from app.services.javascript_analysis_service import scan_js_tokens

_JS_REL_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[\s\S]*?\s+from\s+)?|export\s+[\s\S]*?\s+from\s+|require\s*\()\s*['"](?P<spec>\.\.?/[^'"]+)['"]"""
)
_JS_TS_EXTS = ("", ".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.tsx", "/index.js", "/index.jsx")


def _normalize_posix(path_str: str) -> str:
    parts: list[str] = []
    for part in PurePosixPath(path_str.replace("\\", "/")).parts:
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            else:
                return ""  # Escapes project root
        else:
            parts.append(part)
    return "/".join(parts)


def _resolve_python_relative_import(
    importer_rel: str, level: int, module: Optional[str], imported_names: list[str], active_paths: dict[str, int]
) -> tuple[Optional[int], str]:
    """Return (target_file_id_or_None, human_expected_target)."""
    cur_dir = PurePosixPath(importer_rel).parent
    up_parts = [".."] * max(0, level - 1)
    base_dir = cur_dir.joinpath(*up_parts) if up_parts else cur_dir

    candidates: list[str] = []
    if module:
        mod_rel = module.replace(".", "/")
        raw_base = _normalize_posix(str(base_dir / mod_rel))
        if raw_base:
            candidates.extend([f"{raw_base}.py", f"{raw_base}/__init__.py"])
        # Also handle `from .pkg import submod`
        for name in imported_names:
            sub = _normalize_posix(str(base_dir / mod_rel / name))
            if sub:
                candidates.extend([f"{sub}.py", f"{sub}/__init__.py"])
        expected_label = f"{raw_base or mod_rel}.py"
    else:
        for name in imported_names:
            sub = _normalize_posix(str(base_dir / name))
            if sub:
                candidates.extend([f"{sub}.py", f"{sub}/__init__.py"])
        expected_label = f"{_normalize_posix(str(base_dir / (imported_names[0] if imported_names else '')) )}.py"

    for cand in candidates:
        if cand in active_paths:
            return active_paths[cand], cand
    return None, expected_label


def _resolve_js_relative_import(
    importer_rel: str, spec: str, active_paths: dict[str, int]
) -> tuple[Optional[int], str]:
    cur_dir = PurePosixPath(importer_rel).parent
    joined = str(cur_dir / spec)
    norm = _normalize_posix(joined)
    if not norm:
        return None, spec
    for ext in _JS_TS_EXTS:
        cand = f"{norm}{ext}"
        if cand in active_paths:
            return active_paths[cand], cand
    return None, spec


class ProjectGraphService:
    """Builds a bounded local-import graph across indexed ProjectFile records."""

    def analyze_dependencies(
        self,
        all_active_files: list[ProjectFile],
        source_by_file_id: dict[int, str],
        *,
        target_file_ids: Optional[set[int]] = None,
        is_full_project: bool = True,
    ) -> tuple[dict[int, list[DetectedFinding]], dict[int, set[int]]]:
        """
        Return (findings_by_file_id, dependency_edges).

        When `target_file_ids` is set (selected-file analysis), only emits findings
        for files in `target_file_ids` and skips project-wide cycle findings.
        """
        active_by_path: dict[str, int] = {
            pf.relative_path.replace("\\", "/"): pf.id for pf in all_active_files
        }
        pf_by_id: dict[int, ProjectFile] = {pf.id: pf for pf in all_active_files}
        edges: dict[int, set[int]] = defaultdict(set)
        edge_lines: dict[tuple[int, int], int] = {}
        findings_by_file: dict[int, list[DetectedFinding]] = defaultdict(list)

        files_to_inspect = (
            [pf for pf in all_active_files if pf.id in target_file_ids]
            if target_file_ids is not None
            else all_active_files
        )

        for pf in files_to_inspect:
            source = source_by_file_id.get(pf.id)
            if source is None:
                continue
            lang = pf.language or ""

            if lang == "Python":
                try:
                    tree = ast.parse(source)
                except SyntaxError:
                    continue
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and node.level >= 1:
                        names = [a.name for a in node.names if a.name != "*"]
                        target_id, expected = _resolve_python_relative_import(
                            pf.relative_path,
                            node.level,
                            node.module,
                            names,
                            active_by_path,
                        )
                        if target_id is None:
                            findings_by_file[pf.id].append(
                                DetectedFinding(
                                    rule_id="GRAPH001",
                                    title=f"Missing relative import target '{expected}'",
                                    description=f"Relative import in '{pf.relative_path}' references '{expected}', which was not found among active project files.",
                                    severity="medium",
                                    category="dependency",
                                    line_start=node.lineno,
                                    line_end=node.lineno,
                                    column_number=1,
                                    confidence=0.9,
                                    detection_source="Static Analysis",
                                    suggested_resolution=f"Verify the relative import path or create '{expected}'.",
                                )
                            )
                        elif target_id != pf.id:
                            edges[pf.id].add(target_id)
                            edge_lines.setdefault((pf.id, target_id), node.lineno)

            elif lang in ("JavaScript", "TypeScript"):
                masked_code, _, syntax_err = scan_js_tokens(source, lang, "GRAPH_LEX")
                if syntax_err is not None:
                    continue
                for match in _JS_REL_IMPORT_RE.finditer(source):
                    # Ensure the import/export/require keyword itself is executable code (not inside comment/string)
                    if masked_code[match.start()] == " ":
                        continue
                    spec = match.group("spec")
                    lineno = source[: match.start()].count("\n") + 1
                    target_id, _ = _resolve_js_relative_import(
                        pf.relative_path, spec, active_by_path
                    )
                    if target_id is None:
                        findings_by_file[pf.id].append(
                            DetectedFinding(
                                rule_id="GRAPH001",
                                title=f"Missing relative import target '{spec}'",
                                description=f"Relative import '{spec}' in '{pf.relative_path}' does not match any active file in the project.",
                                severity="medium",
                                category="dependency",
                                line_start=lineno,
                                line_end=lineno,
                                column_number=1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution=f"Fix the relative import path '{spec}' or add the target module.",
                            )
                        )
                    elif target_id != pf.id:
                        edges[pf.id].add(target_id)
                        edge_lines.setdefault((pf.id, target_id), lineno)

        # Circular import detection (full-project analysis only)
        if is_full_project and edges:
            reported_cycles: set[tuple[int, int]] = set()
            visited: set[int] = set()
            visiting: set[int] = set()
            path_stack: list[int] = []

            def _dfs(node_id: int) -> None:
                visiting.add(node_id)
                path_stack.append(node_id)
                for nbr in sorted(edges.get(node_id, ())):
                    if nbr in visiting:
                        idx = path_stack.index(nbr)
                        cycle_nodes = path_stack[idx:]
                        pair_key = (min(node_id, nbr), max(node_id, nbr))
                        if pair_key not in reported_cycles:
                            reported_cycles.add(pair_key)
                            cycle_names = " -> ".join(
                                pf_by_id[nid].relative_path for nid in cycle_nodes + [nbr]
                            )
                            lineno = edge_lines.get((node_id, nbr), 1)
                            findings_by_file[node_id].append(
                                DetectedFinding(
                                    rule_id="GRAPH002",
                                    title="Circular local import dependency detected",
                                    description=f"Circular import cycle: {cycle_names}",
                                    severity="medium",
                                    category="architecture",
                                    line_start=lineno,
                                    line_end=lineno,
                                    column_number=1,
                                    confidence=0.9,
                                    detection_source="Static Analysis",
                                    suggested_resolution="Break the cycle by extracting shared code into a separate module.",
                                )
                            )
                    elif nbr not in visited:
                        _dfs(nbr)
                path_stack.pop()
                visiting.remove(node_id)
                visited.add(node_id)

            for fid in sorted(edges.keys()):
                if fid not in visited:
                    _dfs(fid)

        return dict(findings_by_file), dict(edges)

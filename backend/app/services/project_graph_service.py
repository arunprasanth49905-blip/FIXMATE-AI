"""Lightweight, deterministic cross-file dependency and semantic analysis for Python, JS, and TS."""

import ast
from collections import defaultdict
from pathlib import PurePosixPath
import re
from typing import Optional

from app.models.project_file import ProjectFile
from app.services.analysis_types import DetectedFinding
from app.services.framework_analysis_service import analyze_python_frameworks
from app.services.fullstack_integration_service import analyze_fullstack_integration
from app.services.interprocedural_analysis_service import analyze_interprocedural_dataflow
from app.services.runtime_analysis_service import analyze_runtime_behavior
from app.services.javascript_analysis_service import compute_ts_type_block_lines
from app.services.symbol_index_service import (
    FunctionSignature,
    ImportRef,
    ModuleIndex,
    SymbolIndexService,
    TsConfigPaths,
    parse_tsconfig_json,
)

_ENTRYPOINT_BASENAMES: frozenset[str] = frozenset(
    {"main.py", "app.py", "__init__.py", "__main__.py", "index.ts", "index.tsx", "index.js", "index.jsx", "app.tsx", "app.jsx"}
)


def _is_test_or_entrypoint(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lower()
    base = PurePosixPath(norm).name
    if base in _ENTRYPOINT_BASENAMES:
        return True
    if base.startswith("test_") or base.endswith("_test.py"):
        return True
    if ".test." in base or ".spec." in base:
        return True
    if "/tests/" in f"/{norm}" or norm.startswith("tests/"):
        return True
    return False


def _count_js_call_args(masked_code: str, open_paren_idx: int) -> Optional[int]:
    """Count top-level arguments inside `(...)` starting at `open_paren_idx`; None if spread/unbalanced."""
    n = len(masked_code)
    depth = 0
    i = open_paren_idx
    arg_count = 0
    has_token = False

    while i < n:
        ch = masked_code[i]
        if ch in ("(", "[", "{"):
            depth += 1
            if depth > 1:
                has_token = True
        elif ch in (")", "]", "}"):
            depth -= 1
            if depth == 0:
                return (arg_count + 1) if has_token else 0
            has_token = True
        elif ch == "," and depth == 1:
            arg_count += 1
            has_token = False
        elif not ch.isspace():
            if ch == "." and masked_code[i : i + 3] == "...":
                return None  # Spread argument makes arity dynamic
            has_token = True
        i += 1
    return None


class ProjectGraphService:
    """Builds ModuleIndex graph and runs cross-file + semantic checks without code execution."""

    def __init__(self, symbol_index: Optional[SymbolIndexService] = None) -> None:
        self._indexer = symbol_index or SymbolIndexService()

    def _get_or_build_index(
        self,
        pf: ProjectFile,
        src: str,
        cache: Optional[dict[int, ModuleIndex]],
    ) -> ModuleIndex:
        """Return a matching cached ModuleIndex for this request or build and store one."""
        if cache is not None:
            cached = cache.get(pf.id)
            if (
                cached is not None
                and cached.source_code == src
                and cached.language == (pf.language or "")
                and cached.relative_path == pf.relative_path.replace("\\", "/")
            ):
                return cached
        built = self._indexer.build_module_index(pf, src)
        if cache is not None:
            cache[pf.id] = built
        return built

    def find_direct_dependency_ids(
        self,
        target_files: list[ProjectFile],
        all_active_files: list[ProjectFile],
        source_by_file_id: dict[int, str],
        tsconfig: Optional[TsConfigPaths] = None,
        precomputed_indices: Optional[dict[int, ModuleIndex]] = None,
        visited_ids: Optional[set[int]] = None,
    ) -> list[int]:
        """Return deduplicated file IDs of direct local imports for `target_files`."""
        active_by_path = {
            pf.relative_path.replace("\\", "/"): pf.id for pf in all_active_files
        }
        neighbor_ids: list[int] = []
        seen: set[int] = set(visited_ids) if visited_ids is not None else {pf.id for pf in target_files}
        seen.update(pf.id for pf in target_files)

        for pf in target_files:
            src = source_by_file_id.get(pf.id)
            if src is None:
                continue
            mod_idx = self._get_or_build_index(pf, src, precomputed_indices)
            for imp in mod_idx.imports:
                if mod_idx.language == "Python":
                    check_names = (
                        [orig for orig, _ in imp.imported_names]
                        if (imp.level >= 1 and not imp.module_spec and imp.imported_names)
                        else [imp.imported_names[0][0] if imp.imported_names else None]
                    )
                    for nm in check_names:
                        tid, _, is_local = self._indexer.resolve_python_target(
                            mod_idx.relative_path,
                            imp.level,
                            imp.module_spec,
                            nm,
                            active_by_path,
                        )
                        if is_local and tid is not None and tid not in seen:
                            seen.add(tid)
                            neighbor_ids.append(tid)
                elif mod_idx.language in ("JavaScript", "TypeScript"):
                    tid, _, is_local = self._indexer.resolve_js_target(
                        mod_idx.relative_path,
                        imp.module_spec,
                        active_by_path,
                        tsconfig=tsconfig,
                    )
                    if is_local and tid is not None and tid not in seen:
                        seen.add(tid)
                        neighbor_ids.append(tid)

        return neighbor_ids

    def _resolve_symbol_in_module(
        self,
        target_idx: ModuleIndex,
        symbol_name: str,
        indices_by_id: dict[int, ModuleIndex],
        active_by_path: dict[str, int],
        tsconfig: Optional[TsConfigPaths],
        visited: Optional[set[tuple[int, str]]] = None,
    ) -> tuple[bool, bool]:
        """
        Check whether `symbol_name` is exported by `target_idx`.

        Returns (found, uncertain). If `uncertain` is True, caller must not report GRAPH003.
        """
        if target_idx.parse_failed:
            return False, True
        if target_idx.has_getattr or target_idx.has_wildcard_reexport or target_idx.has_dynamic_exports:
            return False, True

        if target_idx.has_all:
            if symbol_name in target_idx.all_exports:
                return True, False
            # If __all__ is explicitly defined, symbols outside it are not exported
            return False, False

        if symbol_name in target_idx.exports:
            return True, False

        # Python package __init__.py can implicitly expose sibling module `pkg/symbol_name.py`
        if target_idx.language == "Python" and target_idx.relative_path.endswith("/__init__.py"):
            pkg_dir = PurePosixPath(target_idx.relative_path).parent
            for cand in (f"{pkg_dir}/{symbol_name}.py", f"{pkg_dir}/{symbol_name}/__init__.py"):
                if cand in active_by_path:
                    return True, False

        # Follow explicit re-exports with cycle guard
        if symbol_name in target_idx.re_exports:
            seen = visited or set()
            key = (target_idx.file_id, symbol_name)
            if key in seen:
                return False, True
            seen.add(key)
            mod_spec, level, orig_name = target_idx.re_exports[symbol_name]
            if target_idx.language == "Python":
                next_id, _, is_local = self._indexer.resolve_python_target(
                    target_idx.relative_path, level, mod_spec, orig_name, active_by_path
                )
            else:
                next_id, _, is_local = self._indexer.resolve_js_target(
                    target_idx.relative_path, mod_spec, active_by_path, tsconfig=tsconfig
                )
            if not is_local or next_id is None or next_id not in indices_by_id:
                return False, True
            return self._resolve_symbol_in_module(
                indices_by_id[next_id],
                orig_name,
                indices_by_id,
                active_by_path,
                tsconfig,
                seen,
            )

        return False, False

    def _resolve_signature_in_module(
        self,
        target_idx: ModuleIndex,
        symbol_name: str,
        indices_by_id: dict[int, ModuleIndex],
        active_by_path: dict[str, int],
        tsconfig: Optional[TsConfigPaths],
        visited: Optional[set[tuple[int, str]]] = None,
    ) -> Optional[FunctionSignature]:
        if symbol_name in target_idx.functions:
            return target_idx.functions[symbol_name]
        if symbol_name in target_idx.classes:
            return target_idx.classes[symbol_name]
        if symbol_name in target_idx.re_exports:
            seen = visited or set()
            key = (target_idx.file_id, symbol_name)
            if key in seen:
                return None
            seen.add(key)
            mod_spec, level, orig_name = target_idx.re_exports[symbol_name]
            if target_idx.language == "Python":
                next_id, _, _ = self._indexer.resolve_python_target(
                    target_idx.relative_path, level, mod_spec, orig_name, active_by_path
                )
            else:
                next_id, _, _ = self._indexer.resolve_js_target(
                    target_idx.relative_path, mod_spec, active_by_path, tsconfig=tsconfig
                )
            if next_id is not None and next_id in indices_by_id:
                return self._resolve_signature_in_module(
                    indices_by_id[next_id],
                    orig_name,
                    indices_by_id,
                    active_by_path,
                    tsconfig,
                    seen,
                )
        return None

    def _check_python_calls(
        self,
        mod_idx: ModuleIndex,
        indices_by_id: dict[int, ModuleIndex],
        active_by_path: dict[str, int],
        findings: list[DetectedFinding],
        active_top_roots: Optional[set[str]] = None,
    ) -> None:
        if mod_idx.parsed_tree is None:
            return

        # Build local callable, class, & module-alias maps
        callable_sigs: dict[str, FunctionSignature] = {}
        callable_sigs.update(mod_idx.functions)
        callable_sigs.update(mod_idx.classes)
        class_defs: dict[str, tuple[ModuleIndex, str]] = {
            cname: (mod_idx, cname) for cname in mod_idx.classes
        }
        for cname in mod_idx.class_methods:
            class_defs.setdefault(cname, (mod_idx, cname))
        module_aliases: dict[str, ModuleIndex] = {}

        for imp in mod_idx.imports:
            if imp.is_module_import:
                tid, _, _ = self._indexer.resolve_python_target(
                    mod_idx.relative_path, 0, imp.module_spec, None, active_by_path, active_top_roots
                )
                if tid is not None and tid in indices_by_id:
                    bound = imp.imported_names[0][1]
                    module_aliases[bound] = indices_by_id[tid]
            else:
                for orig_name, alias in imp.imported_names:
                    tid, _, _ = self._indexer.resolve_python_target(
                        mod_idx.relative_path,
                        imp.level,
                        imp.module_spec,
                        orig_name,
                        active_by_path,
                        active_top_roots,
                    )
                    if tid is not None and tid in indices_by_id:
                        target_mod = indices_by_id[tid]
                        sig = self._resolve_signature_in_module(
                            target_mod, orig_name, indices_by_id, active_by_path, None
                        )
                        if sig is not None:
                            callable_sigs[alias] = sig
                        if orig_name in target_mod.classes or orig_name in target_mod.class_methods:
                            class_defs[alias] = (target_mod, orig_name)

        def _lookup_class_method(
            cls_mod: ModuleIndex, cls_name: str, method_name: str, *, allow_instance: bool
        ) -> Optional[FunctionSignature]:
            visited_cls: set[tuple[int, str]] = set()
            queue: list[tuple[ModuleIndex, str]] = [(cls_mod, cls_name)]
            while queue:
                c_mod, c_name = queue.pop(0)
                if (c_mod.file_id, c_name) in visited_cls:
                    continue
                visited_cls.add((c_mod.file_id, c_name))
                entry = c_mod.class_methods.get(c_name, {}).get(method_name)
                if entry is not None:
                    kind, m_sig = entry
                    if kind in ("staticmethod", "classmethod") or allow_instance:
                        return m_sig
                    return None
                for base_name in c_mod.class_bases.get(c_name, ()):
                    if base_name in c_mod.class_methods or base_name in c_mod.classes:
                        queue.append((c_mod, base_name))
                    elif c_mod.file_id == mod_idx.file_id and base_name in class_defs:
                        queue.append(class_defs[base_name])
            return None

        # Infer simple local `var = ClassName(...)` instance bindings per function/module
        instance_types: dict[str, tuple[ModuleIndex, str]] = {}
        for stmt in ast.walk(mod_idx.parsed_tree):
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id in class_defs
            ):
                instance_types[stmt.targets[0].id] = class_defs[stmt.value.func.id]

        # Collect decorator nodes so we don't flag `@decorator` expressions
        decorator_call_ids: set[int] = set()
        for node in ast.walk(mod_idx.parsed_tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for dec in node.decorator_list:
                    for sub in ast.walk(dec):
                        if isinstance(sub, ast.Call):
                            decorator_call_ids.add(id(sub))

        # Map ast.Call node id -> enclosing class name for `self.method(...)` checks
        self_class_by_call: dict[int, str] = {}
        for cls_node in mod_idx.parsed_tree.body:
            if isinstance(cls_node, ast.ClassDef) and cls_node.name in class_defs:
                for sub in ast.walk(cls_node):
                    if isinstance(sub, ast.Call):
                        self_class_by_call[id(sub)] = cls_node.name

        for node in ast.walk(mod_idx.parsed_tree):
            if not isinstance(node, ast.Call) or id(node) in decorator_call_ids:
                continue
            if any(isinstance(a, ast.Starred) for a in node.args):
                continue
            if any(kw.arg is None for kw in node.keywords):
                continue

            sig: Optional[FunctionSignature] = None
            if isinstance(node.func, ast.Name):
                sig = callable_sigs.get(node.func.id)
            elif (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
            ):
                recv = node.func.value.id
                if recv in module_aliases:
                    target_mod = module_aliases[recv]
                    sig = self._resolve_signature_in_module(
                        target_mod, node.func.attr, indices_by_id, active_by_path, None
                    )
                elif recv in class_defs:
                    c_mod, c_name = class_defs[recv]
                    sig = _lookup_class_method(
                        c_mod, c_name, node.func.attr, allow_instance=False
                    )
                elif recv in instance_types:
                    c_mod, c_name = instance_types[recv]
                    sig = _lookup_class_method(
                        c_mod, c_name, node.func.attr, allow_instance=True
                    )
                elif recv == "self" and id(node) in self_class_by_call:
                    c_name = self_class_by_call[id(node)]
                    c_mod, _ = class_defs[c_name]
                    sig = _lookup_class_method(
                        c_mod, c_name, node.func.attr, allow_instance=True
                    )

            if sig is None:
                continue

            num_pos = len(node.args)
            kw_names = [kw.arg for kw in node.keywords if kw.arg is not None]

            # 1. Too many positional arguments
            if sig.max_positional is not None and num_pos > sig.max_positional:
                findings.append(
                    DetectedFinding(
                        rule_id="PY013",
                        title=f"Too many positional arguments in call to '{sig.name}()'",
                        description=f"'{sig.name}()' accepts at most {sig.max_positional} positional argument(s), but {num_pos} were given.",
                        severity="high",
                        category="semantic",
                        line_start=node.lineno,
                        line_end=getattr(node, "end_lineno", node.lineno),
                        column_number=node.col_offset + 1,
                        confidence=0.95,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Remove extra positional arguments or pass them by keyword if supported by '{sig.name}()'.",
                    )
                )
                continue

            # 2. Duplicate or unexpected keyword arguments
            kw_by_pos = set(sig.positional_names[sig.posonly_count : num_pos])
            valid_kw_targets = set(sig.positional_names[sig.posonly_count :]) | set(sig.kwonly_names)
            seen_kws: set[str] = set()
            bad_kw = False
            for kw_name in kw_names:
                if kw_name in seen_kws or kw_name in kw_by_pos:
                    findings.append(
                        DetectedFinding(
                            rule_id="PY013",
                            title=f"Multiple values for argument '{kw_name}' in '{sig.name}()'",
                            description=f"Argument '{kw_name}' is supplied more than once when calling '{sig.name}()'.",
                            severity="high",
                            category="semantic",
                            line_start=node.lineno,
                            line_end=getattr(node, "end_lineno", node.lineno),
                            column_number=node.col_offset + 1,
                            confidence=0.95,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Pass '{kw_name}' only once in the call to '{sig.name}()'.",
                        )
                    )
                    bad_kw = True
                    break
                seen_kws.add(kw_name)
                if not sig.has_kwargs and kw_name not in valid_kw_targets:
                    findings.append(
                        DetectedFinding(
                            rule_id="PY013",
                            title=f"Unexpected keyword argument '{kw_name}' in '{sig.name}()'",
                            description=f"'{sig.name}()' does not accept keyword argument '{kw_name}'.",
                            severity="high",
                            category="semantic",
                            line_start=node.lineno,
                            line_end=getattr(node, "end_lineno", node.lineno),
                            column_number=node.col_offset + 1,
                            confidence=0.95,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Remove '{kw_name}' or match a valid parameter of '{sig.name}()'.",
                        )
                    )
                    bad_kw = True
                    break
            if bad_kw:
                continue

            # 3. Missing required positional or keyword-only arguments
            missing_pos = [
                pname
                for pname in sig.positional_names[num_pos : sig.min_positional]
                if pname not in seen_kws
            ]
            missing_kwonly = [k for k in sig.required_kwonly if k not in seen_kws]
            missing_all = missing_pos + missing_kwonly
            if missing_all:
                findings.append(
                    DetectedFinding(
                        rule_id="PY013",
                        title=f"Missing required argument(s) in call to '{sig.name}()'",
                        description=f"Call to '{sig.name}()' is missing required argument(s): {', '.join(missing_all)}.",
                        severity="high",
                        category="semantic",
                        line_start=node.lineno,
                        line_end=getattr(node, "end_lineno", node.lineno),
                        column_number=node.col_offset + 1,
                        confidence=0.95,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Supply required argument(s) ({', '.join(missing_all)}) to '{sig.name}()'.",
                    )
                )

    def _check_django_url_view_params(
        self,
        mod_idx: ModuleIndex,
        target_idx: ModuleIndex,
        imp: ImportRef,
        indices_by_id: dict[int, ModuleIndex],
        active_by_path: dict[str, int],
        tsconfig: Optional[TsConfigPaths],
        findings: list[DetectedFinding],
    ) -> None:
        if mod_idx.parsed_tree is None:
            return
        alias_to_sig: dict[str, FunctionSignature] = {}
        for orig_name, local_alias in imp.imported_names:
            sig = self._resolve_signature_in_module(
                target_idx, orig_name, indices_by_id, active_by_path, tsconfig
            )
            if sig is not None:
                alias_to_sig[local_alias] = sig
        if not alias_to_sig:
            return

        django_url_imported = any(
            i.module_spec.startswith("django.urls") for i in mod_idx.imports
        )
        if not django_url_imported:
            return

        for node in ast.walk(mod_idx.parsed_tree):
            if not (isinstance(node, ast.Call) and len(node.args) >= 2):
                continue
            fn_name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
            )
            if fn_name != "path":
                continue
            route_arg, view_arg = node.args[0], node.args[1]
            if not (
                isinstance(route_arg, ast.Constant)
                and isinstance(route_arg.value, str)
                and isinstance(view_arg, ast.Name)
                and view_arg.id in alias_to_sig
            ):
                continue
            sig = alias_to_sig[view_arg.id]
            if sig.has_kwargs:
                continue
            url_params = re.findall(r"<(?:[A-Za-z_]\w*:)?([A-Za-z_]\w*)>", route_arg.value)
            accepted = set(sig.positional_names) | set(sig.kwonly_names)
            for up in url_params:
                if up not in accepted:
                    findings.append(
                        DetectedFinding(
                            rule_id="DJANGO006",
                            title=f"Django URL parameter '{up}' not accepted by view '{view_arg.id}()'",
                            description=f"URL pattern '{route_arg.value}' captures '{up}', but '{view_arg.id}()' does not accept '{up}' or **kwargs.",
                            severity="high",
                            category="django-urls",
                            line_start=node.lineno,
                            line_end=getattr(node, "end_lineno", node.lineno),
                            column_number=node.col_offset + 1,
                            confidence=0.92,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Add parameter '{up}' to '{view_arg.id}()' or remove it from the URL pattern.",
                        )
                    )

    def _check_js_ts_calls(
        self,
        mod_idx: ModuleIndex,
        indices_by_id: dict[int, ModuleIndex],
        active_by_path: dict[str, int],
        tsconfig: Optional[TsConfigPaths],
        findings: list[DetectedFinding],
    ) -> None:
        if mod_idx.masked_code is None:
            return

        fixed_sigs: dict[str, FunctionSignature] = {
            name: sig for name, sig in mod_idx.functions.items() if sig.is_fixed_arity
        }
        for imp in mod_idx.imports:
            if imp.is_type_only or imp.is_dynamic or imp.is_namespace:
                continue
            tid, _, _ = self._indexer.resolve_js_target(
                mod_idx.relative_path, imp.module_spec, active_by_path, tsconfig=tsconfig
            )
            if tid is None or tid not in indices_by_id:
                continue
            target_idx = indices_by_id[tid]
            for orig_name, alias in imp.imported_names:
                lookup = orig_name
                if orig_name == "default":
                    if target_idx.default_export_name:
                        lookup = target_idx.default_export_name
                    else:
                        continue
                sig = self._resolve_signature_in_module(
                    target_idx, lookup, indices_by_id, active_by_path, tsconfig
                )
                if sig is not None and sig.is_fixed_arity:
                    fixed_sigs[alias] = sig

        if not fixed_sigs:
            return

        masked = mod_idx.masked_code
        ts_type_lines = compute_ts_type_block_lines(masked)
        # Match bare identifier calls `fn(` not preceded by `.` or `function `
        call_re = re.compile(r"(?<![.\w$])([A-Za-z_$][\w$]*)\s*\(")
        for m in call_re.finditer(masked):
            fn_name = m.group(1)
            sig = fixed_sigs.get(fn_name)
            if sig is None:
                continue
            # Skip function declaration header itself
            prefix_slice = masked[max(0, m.start() - 20) : m.start()]
            if re.search(r"\bfunction\s+$", prefix_slice):
                continue
            lineno = masked[: m.start()].count("\n") + 1
            if lineno in ts_type_lines:
                continue
            if lineno == sig.line_start and fn_name in mod_idx.functions:
                continue
            open_paren_idx = m.end() - 1
            actual_args = _count_js_call_args(masked, open_paren_idx)
            if actual_args is None:
                continue
            if actual_args != sig.min_positional:
                findings.append(
                    DetectedFinding(
                        rule_id="SEM001",
                        title=f"Function '{fn_name}()' argument count mismatch",
                        description=f"'{fn_name}()' expects {sig.min_positional} argument(s), but {actual_args} were passed.",
                        severity="medium",
                        category="semantic",
                        line_start=lineno,
                        line_end=lineno,
                        column_number=1,
                        confidence=0.85,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Pass {sig.min_positional} argument(s) to '{fn_name}()'.",
                    )
                )

    def analyze_dependencies(
        self,
        all_active_files: list[ProjectFile],
        source_by_file_id: dict[int, str],
        *,
        target_file_ids: Optional[set[int]] = None,
        is_full_project: bool = True,
        tsconfig_text: Optional[str] = None,
        precomputed_indices: Optional[dict[int, ModuleIndex]] = None,
    ) -> tuple[dict[int, list[DetectedFinding]], dict[int, set[int]]]:
        """
        Build ModuleIndex for available files and emit cross-file + semantic findings.

        When `target_file_ids` is provided (selected-file mode), findings are emitted
        ONLY for files in `target_file_ids` while neighbor files in `source_by_file_id`
        are used strictly as read-only symbol context.
        """
        active_by_path: dict[str, int] = {
            pf.relative_path.replace("\\", "/"): pf.id for pf in all_active_files
        }
        active_top_roots = self._indexer.build_python_top_roots(active_by_path)
        pf_by_id: dict[int, ProjectFile] = {pf.id: pf for pf in all_active_files}
        tsconfig = parse_tsconfig_json(tsconfig_text) if tsconfig_text else None

        # Parse each available file once into ModuleIndex (reusing request-scoped cache)
        indices_by_id: dict[int, ModuleIndex] = {}
        for pf in all_active_files:
            src = source_by_file_id.get(pf.id)
            if src is not None:
                indices_by_id[pf.id] = self._get_or_build_index(pf, src, precomputed_indices)

        edges: dict[int, set[int]] = defaultdict(set)
        edge_lines: dict[tuple[int, int], int] = {}
        findings_by_file: dict[int, list[DetectedFinding]] = defaultdict(list)

        # Track referenced exported symbols across the project for GRAPH004
        referenced_exports: dict[int, set[str]] = defaultdict(set)
        wildcard_or_ns_consumers: set[int] = set()

        files_to_inspect = (
            [pf for pf in all_active_files if pf.id in target_file_ids]
            if target_file_ids is not None
            else all_active_files
        )
        inspect_ids = {pf.id for pf in files_to_inspect}

        # Step 1: Import resolution, GRAPH001, GRAPH003, and dependency graph edges
        for pf in all_active_files:
            mod_idx = indices_by_id.get(pf.id)
            if mod_idx is None or mod_idx.parse_failed:
                continue
            emit_for_this_file = pf.id in inspect_ids

            for imp in mod_idx.imports:
                if mod_idx.language == "Python":
                    if imp.is_module_import:
                        tid, expected, is_local = self._indexer.resolve_python_target(
                            mod_idx.relative_path, 0, imp.module_spec, None, active_by_path, active_top_roots
                        )
                        if is_local and tid is None and emit_for_this_file and not imp.is_conditional:
                            findings_by_file[pf.id].append(
                                DetectedFinding(
                                    rule_id="GRAPH001",
                                    title=f"Missing local module '{expected}'",
                                    description=f"Import '{imp.module_spec}' in '{mod_idx.relative_path}' does not match an active file in the project.",
                                    severity="medium",
                                    category="dependency",
                                    line_start=imp.line_start,
                                    line_end=imp.line_start,
                                    column_number=1,
                                    confidence=0.9,
                                    detection_source="Static Analysis",
                                    suggested_resolution=f"Verify module path '{imp.module_spec}'.",
                                )
                            )
                        elif tid is not None:
                            wildcard_or_ns_consumers.add(tid)
                            if tid != pf.id and not imp.is_conditional:
                                edges[pf.id].add(tid)
                                edge_lines.setdefault((pf.id, tid), imp.line_start)
                        continue

                    # `from ... import ...`
                    # Case A: `from . import a, b` (module_spec == "" and level >= 1)
                    if imp.level >= 1 and not imp.module_spec:
                        for orig_name, _ in imp.imported_names:
                            tid, expected, _ = self._indexer.resolve_python_target(
                                mod_idx.relative_path, imp.level, "", orig_name, active_by_path, active_top_roots
                            )
                            if tid is None:
                                if emit_for_this_file and not imp.is_conditional:
                                    findings_by_file[pf.id].append(
                                        DetectedFinding(
                                            rule_id="GRAPH001",
                                            title=f"Missing relative import target '{expected}'",
                                            description=f"Relative import '{orig_name}' in '{mod_idx.relative_path}' was not found among active project files.",
                                            severity="medium",
                                            category="dependency",
                                            line_start=imp.line_start,
                                            line_end=imp.line_start,
                                            column_number=1,
                                            confidence=0.9,
                                            detection_source="Static Analysis",
                                            suggested_resolution=f"Verify relative import '{orig_name}' or create '{expected}'.",
                                        )
                                    )
                            else:
                                wildcard_or_ns_consumers.add(tid)
                                if tid != pf.id and not imp.is_conditional:
                                    edges[pf.id].add(tid)
                                    edge_lines.setdefault((pf.id, tid), imp.line_start)
                        continue

                    # Case B: `from pkg.mod import x, y` or `from .mod import x, y`
                    tid, expected, is_local = self._indexer.resolve_python_target(
                        mod_idx.relative_path, imp.level, imp.module_spec, None, active_by_path, active_top_roots
                    )
                    if not is_local:
                        continue
                    if tid is None:
                        if emit_for_this_file and not imp.is_conditional:
                            findings_by_file[pf.id].append(
                                DetectedFinding(
                                    rule_id="GRAPH001",
                                    title=f"Missing relative import target '{expected}'",
                                    description=f"Import '{imp.module_spec}' in '{mod_idx.relative_path}' references '{expected}', which was not found among active project files.",
                                    severity="medium",
                                    category="dependency",
                                    line_start=imp.line_start,
                                    line_end=imp.line_start,
                                    column_number=1,
                                    confidence=0.9,
                                    detection_source="Static Analysis",
                                    suggested_resolution=f"Verify the import path or create '{expected}'.",
                                )
                            )
                        continue

                    if tid != pf.id and not imp.is_conditional:
                        edges[pf.id].add(tid)
                        edge_lines.setdefault((pf.id, tid), imp.line_start)

                    target_idx = indices_by_id.get(tid)
                    if target_idx is not None:
                        if (
                            emit_for_this_file
                            and mod_idx.parsed_tree is not None
                            and target_idx.parsed_tree is not None
                        ):
                            ext_async_deps: set[str] = set()
                            for orig_name, local_alias in imp.imported_names:
                                for t_stmt in target_idx.parsed_tree.body:
                                    if (
                                        isinstance(t_stmt, ast.AsyncFunctionDef)
                                        and t_stmt.name == orig_name
                                        and t_stmt.returns is not None
                                        and "AsyncSession" in ast.dump(t_stmt.returns)
                                    ):
                                        ext_async_deps.add(local_alias)
                            if ext_async_deps:
                                for fw_item in analyze_python_frameworks(
                                    mod_idx.parsed_tree,
                                    external_async_session_deps=ext_async_deps,
                                ):
                                    if fw_item.rule_id == "SQLA001":
                                        findings_by_file[pf.id].append(fw_item)
                            self._check_django_url_view_params(
                                mod_idx,
                                target_idx,
                                imp,
                                indices_by_id,
                                active_by_path,
                                tsconfig,
                                findings_by_file[pf.id],
                            )
                        for orig_name, _ in imp.imported_names:
                            referenced_exports[tid].add(orig_name)
                            if not emit_for_this_file or imp.is_conditional:
                                continue
                            found, uncertain = self._resolve_symbol_in_module(
                                target_idx, orig_name, indices_by_id, active_by_path, tsconfig
                            )
                            if not found and not uncertain:
                                findings_by_file[pf.id].append(
                                    DetectedFinding(
                                        rule_id="GRAPH003",
                                        title=f"Missing imported symbol '{orig_name}' from '{target_idx.relative_path}'",
                                        description=f"'{mod_idx.relative_path}' imports '{orig_name}' from '{target_idx.relative_path}', but '{orig_name}' is not exported there.",
                                        severity="high",
                                        category="dependency",
                                        line_start=imp.line_start,
                                        line_end=imp.line_start,
                                        column_number=1,
                                        confidence=0.9,
                                        detection_source="Static Analysis",
                                        suggested_resolution=f"Export '{orig_name}' from '{target_idx.relative_path}' or fix the imported symbol name.",
                                    )
                                )

                elif mod_idx.language in ("JavaScript", "TypeScript"):
                    tid, _, is_local = self._indexer.resolve_js_target(
                        mod_idx.relative_path, imp.module_spec, active_by_path, tsconfig=tsconfig
                    )
                    if not is_local:
                        continue
                    if tid is None:
                        if emit_for_this_file and not imp.is_dynamic:
                            findings_by_file[pf.id].append(
                                DetectedFinding(
                                    rule_id="GRAPH001",
                                    title=f"Missing relative import target '{imp.module_spec}'",
                                    description=f"Import '{imp.module_spec}' in '{mod_idx.relative_path}' does not match any active file in the project.",
                                    severity="medium",
                                    category="dependency",
                                    line_start=imp.line_start,
                                    line_end=imp.line_start,
                                    column_number=1,
                                    confidence=0.9,
                                    detection_source="Static Analysis",
                                    suggested_resolution=f"Fix the import path '{imp.module_spec}' or add the target module.",
                                )
                            )
                        continue

                    if tid != pf.id and not imp.is_type_only and not imp.is_dynamic:
                        edges[pf.id].add(tid)
                        edge_lines.setdefault((pf.id, tid), imp.line_start)

                    if imp.is_namespace or imp.is_dynamic:
                        wildcard_or_ns_consumers.add(tid)

                    target_idx = indices_by_id.get(tid)
                    if target_idx is not None:
                        if (
                            emit_for_this_file
                            and mod_idx.parsed_tree is not None
                            and target_idx.parsed_tree is not None
                        ):
                            ext_async_deps: set[str] = set()
                            for orig_name, local_alias in imp.imported_names:
                                for t_stmt in target_idx.parsed_tree.body:
                                    if (
                                        isinstance(t_stmt, ast.AsyncFunctionDef)
                                        and t_stmt.name == orig_name
                                        and t_stmt.returns is not None
                                        and "AsyncSession" in ast.dump(t_stmt.returns)
                                    ):
                                        ext_async_deps.add(local_alias)
                            if ext_async_deps:
                                for fw_item in analyze_python_frameworks(
                                    mod_idx.parsed_tree,
                                    external_async_session_deps=ext_async_deps,
                                ):
                                    if fw_item.rule_id == "SQLA001":
                                        findings_by_file[pf.id].append(fw_item)
                            self._check_django_url_view_params(
                                mod_idx,
                                target_idx,
                                imp,
                                indices_by_id,
                                active_by_path,
                                tsconfig,
                                findings_by_file[pf.id],
                            )
                        for orig_name, _ in imp.imported_names:
                            if orig_name == "*":
                                wildcard_or_ns_consumers.add(tid)
                                continue
                            referenced_exports[tid].add(orig_name)
                            if not emit_for_this_file or imp.is_dynamic or imp.is_type_only:
                                continue
                            if orig_name == "default":
                                if not target_idx.default_export and not target_idx.parse_failed and not target_idx.has_dynamic_exports:
                                    findings_by_file[pf.id].append(
                                        DetectedFinding(
                                            rule_id="GRAPH003",
                                            title=f"Missing default export in '{target_idx.relative_path}'",
                                            description=f"'{mod_idx.relative_path}' imports default from '{target_idx.relative_path}', which has no default export.",
                                            severity="high",
                                            category="dependency",
                                            line_start=imp.line_start,
                                            line_end=imp.line_start,
                                            column_number=1,
                                            confidence=0.9,
                                            detection_source="Static Analysis",
                                            suggested_resolution=f"Add a default export to '{target_idx.relative_path}' or use a named import.",
                                        )
                                    )
                            else:
                                found, uncertain = self._resolve_symbol_in_module(
                                    target_idx, orig_name, indices_by_id, active_by_path, tsconfig
                                )
                                if not found and not uncertain:
                                    findings_by_file[pf.id].append(
                                        DetectedFinding(
                                            rule_id="GRAPH003",
                                            title=f"Missing imported symbol '{orig_name}' from '{target_idx.relative_path}'",
                                            description=f"'{mod_idx.relative_path}' imports '{orig_name}' from '{target_idx.relative_path}', which does not export '{orig_name}'.",
                                            severity="high",
                                            category="dependency",
                                            line_start=imp.line_start,
                                            line_end=imp.line_start,
                                            column_number=1,
                                            confidence=0.9,
                                            detection_source="Static Analysis",
                                            suggested_resolution=f"Export '{orig_name}' from '{target_idx.relative_path}' or fix the import name.",
                                        )
                                    )

        # Step 2: Semantic function call checks (only for target files)
        for pf in files_to_inspect:
            mod_idx = indices_by_id.get(pf.id)
            if mod_idx is None or mod_idx.parse_failed:
                continue
            if mod_idx.language == "Python":
                self._check_python_calls(
                    mod_idx, indices_by_id, active_by_path, findings_by_file[pf.id], active_top_roots
                )
            elif mod_idx.language in ("JavaScript", "TypeScript"):
                self._check_js_ts_calls(
                    mod_idx, indices_by_id, active_by_path, tsconfig, findings_by_file[pf.id]
                )

        # Step 3: Circular import detection & GRAPH004 unused exports (full-project analysis only)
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

        if is_full_project and edges:
            for pf in all_active_files:
                mod_idx = indices_by_id.get(pf.id)
                if (
                    mod_idx is None
                    or mod_idx.parse_failed
                    or pf.id in wildcard_or_ns_consumers
                    or pf.id not in referenced_exports
                    or _is_test_or_entrypoint(mod_idx.relative_path)
                    or mod_idx.has_all
                    or mod_idx.has_wildcard_reexport
                    or mod_idx.has_dynamic_exports
                    or mod_idx.has_getattr
                ):
                    continue
                used_by_others = referenced_exports.get(pf.id, set())
                if mod_idx.default_export and "default" not in used_by_others:
                    findings_by_file[pf.id].append(
                        DetectedFinding(
                            rule_id="GRAPH004",
                            title="Unused exported symbol 'default'",
                            description=f"Default export in '{mod_idx.relative_path}' is not imported by any project file.",
                            severity="informational",
                            category="dead-code",
                            line_start=1,
                            line_end=1,
                            column_number=1,
                            confidence=0.8,
                            detection_source="Static Analysis",
                            suggested_resolution="Verify whether the default export is part of an external API or can be removed.",
                        )
                    )
                for sym in sorted(mod_idx.exports):
                    if (
                        sym.startswith("_")
                        or sym in used_by_others
                        or sym in mod_idx.referenced_names
                    ):
                        continue
                    sig = mod_idx.functions.get(sym) or mod_idx.classes.get(sym)
                    lineno = sig.line_start if sig else 1
                    findings_by_file[pf.id].append(
                        DetectedFinding(
                            rule_id="GRAPH004",
                            title=f"Unused exported symbol '{sym}'",
                            description=f"Exported symbol '{sym}' in '{mod_idx.relative_path}' is not imported by any project file or referenced internally.",
                            severity="informational",
                            category="dead-code",
                            line_start=lineno,
                            line_end=lineno,
                            column_number=1,
                            confidence=0.8,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Verify whether '{sym}' is part of an external API or can be removed.",
                        )
                    )

        fs_findings = analyze_fullstack_integration(
            list(indices_by_id.values()), target_file_ids=target_file_ids
        )
        for fid, fs_items in fs_findings.items():
            findings_by_file[fid].extend(fs_items)

        rt_findings = analyze_runtime_behavior(
            list(indices_by_id.values()), target_file_ids=target_file_ids
        )
        for fid, rt_items in rt_findings.items():
            findings_by_file[fid].extend(rt_items)

        df_findings = analyze_interprocedural_dataflow(
            list(indices_by_id.values()), target_file_ids=target_file_ids
        )
        for fid, df_items in df_findings.items():
            findings_by_file[fid].extend(df_items)

        return dict(findings_by_file), dict(edges)

"""Phase 16: Bounded interprocedural & cross-file data-flow analysis (read-only, no code execution)."""

import ast
from dataclasses import dataclass, field
import re
from typing import Optional

from app.services.analysis_types import DetectedFinding
from app.services.runtime_analysis_service import _strip_js_comments_and_strings, iter_js_function_blocks
from app.services.symbol_index_service import ModuleIndex

_MAX_CALL_DEPTH = 4
_RESOURCE_FACTORY_FUNCS = frozenset({"open", "NamedTemporaryFile", "TemporaryFile", "socket", "connect", "Session", "SessionLocal"})
_SINK_ATTRS = frozenset({"execute", "executemany", "raw"})
_SINK_NAMES = frozenset({"open", "eval", "exec"})


def _df_finding(
    rule_id: str,
    title: str,
    description: str,
    severity: str,
    category: str,
    line: int,
    confidence: float,
    resolution: str,
    column: int = 1,
) -> DetectedFinding:
    return DetectedFinding(
        rule_id=rule_id,
        title=title,
        description=description,
        severity=severity,
        category=category,
        line_start=max(1, line),
        line_end=max(1, line),
        column_number=max(1, column),
        confidence=confidence,
        detection_source="Static Analysis",
        suggested_resolution=resolution,
    )


@dataclass
class _PyFnSummary:
    file_id: int
    name: str
    node: ast.FunctionDef | ast.AsyncFunctionDef
    is_async: bool = False
    may_return_none: bool = False
    returns_resource: bool = False
    param_names: tuple[str, ...] = ()
    param_deref_unguarded: set[int] = field(default_factory=set)
    sink_params: set[int] = field(default_factory=set)
    forwarded_return_calls: list[str] = field(default_factory=list)


@dataclass
class _JsFnSummary:
    file_id: int
    name: str
    start_line: int
    is_async: bool = False
    may_return_null: bool = False
    param_names: tuple[str, ...] = ()
    param_deref_unguarded: set[int] = field(default_factory=set)


def _has_none_guard_for(fn: ast.AST, var_name: str) -> bool:
    """Conservatively check if `var_name` is None-checked anywhere in `fn`."""
    for sub in ast.walk(fn):
        if isinstance(sub, ast.If):
            t = sub.test
            if isinstance(t, ast.Name) and t.id == var_name:
                return True
            if isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not) and isinstance(t.operand, ast.Name) and t.operand.id == var_name:
                return True
            if isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) and t.left.id == var_name:
                if any(isinstance(op, (ast.Is, ast.IsNot, ast.Eq, ast.NotEq)) for op in t.ops):
                    return True
        elif isinstance(sub, ast.IfExp):
            t = sub.test
            if isinstance(t, ast.Name) and t.id == var_name:
                return True
            if isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) and t.left.id == var_name:
                return True
        elif isinstance(sub, ast.BoolOp) and isinstance(sub.op, ast.And):
            if any(isinstance(v, ast.Name) and v.id == var_name for v in sub.values):
                return True
    return False


def _has_attr_none_guard(fn: ast.AST, obj_name: str, attr_name: str) -> bool:
    for sub in ast.walk(fn):
        if isinstance(sub, ast.If):
            for n in ast.walk(sub.test):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == obj_name and n.attr == attr_name:
                    return True
    return False


def _build_py_summary(file_id: int, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> _PyFnSummary:
    pnames = tuple(a.arg for a in fn.args.posonlyargs + fn.args.args)
    param_idx = {n: i for i, n in enumerate(pnames)}
    summary = _PyFnSummary(
        file_id=file_id,
        name=fn.name,
        node=fn,
        is_async=isinstance(fn, ast.AsyncFunctionDef),
        param_names=pnames,
    )

    if fn.returns is not None:
        ret_dump = ast.dump(fn.returns)
        if "Optional" in ret_dump or "Constant(value=None)" in ret_dump:
            summary.may_return_none = True

    guarded_params: set[str] = {p for p in pnames if _has_none_guard_for(fn, p)}

    for sub in ast.walk(fn):
        if sub is not fn and isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(sub, ast.Return):
            if sub.value is None or (isinstance(sub.value, ast.Constant) and sub.value.value is None):
                summary.may_return_none = True
            elif isinstance(sub.value, ast.IfExp):
                if (isinstance(sub.value.body, ast.Constant) and sub.value.body.value is None) or (
                    isinstance(sub.value.orelse, ast.Constant) and sub.value.orelse.value is None
                ):
                    summary.may_return_none = True
            elif isinstance(sub.value, ast.Call) and isinstance(sub.value.func, ast.Name):
                cname = sub.value.func.id
                if cname in _RESOURCE_FACTORY_FUNCS:
                    summary.returns_resource = True
                else:
                    summary.forwarded_return_calls.append(cname)
        elif isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name):
            vn = sub.value.id
            if vn in param_idx and vn not in guarded_params and sub.attr not in ("__class__",):
                summary.param_deref_unguarded.add(param_idx[vn])
        elif isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Name):
            vn = sub.value.id
            if vn in param_idx and vn not in guarded_params:
                summary.param_deref_unguarded.add(param_idx[vn])
        elif isinstance(sub, ast.BinOp) and isinstance(sub.op, (ast.Div, ast.FloorDiv, ast.Mod)) and isinstance(sub.right, ast.Name):
            vn = sub.right.id
            if vn in param_idx and vn not in guarded_params:
                summary.sink_params.add(param_idx[vn])
        elif isinstance(sub, ast.Call):
            if isinstance(sub.func, ast.Name) and sub.func.id in _SINK_NAMES and sub.args:
                if isinstance(sub.args[0], ast.Name) and sub.args[0].id in param_idx and sub.args[0].id not in guarded_params:
                    summary.sink_params.add(param_idx[sub.args[0].id])
            elif isinstance(sub.func, ast.Attribute) and sub.func.attr in _SINK_ATTRS and sub.args:
                if isinstance(sub.args[0], ast.Name) and sub.args[0].id in param_idx and sub.args[0].id not in guarded_params:
                    summary.sink_params.add(param_idx[sub.args[0].id])

    return summary


def _analyze_python_interprocedural(
    py_indices: list[ModuleIndex],
    target_file_ids: Optional[set[int]],
    findings_by_file: dict[int, list[DetectedFinding]],
) -> None:
    if not py_indices:
        return

    py_by_mod = {idx.module_name: idx for idx in py_indices}
    py_by_suffix: dict[str, Optional[ModuleIndex]] = {}
    for mod_name, idx in py_by_mod.items():
        parts = mod_name.split(".")
        for i in range(len(parts)):
            suf = ".".join(parts[i:])
            if suf not in py_by_suffix:
                py_by_suffix[suf] = idx
            elif py_by_suffix[suf] is not idx:
                # Ambiguous suffix across multiple modules -> None (conservative!)
                py_by_suffix[suf] = None

    # Build local summaries, class method summaries & Pydantic Optional model fields
    summaries_by_key: dict[tuple[int, str], _PyFnSummary] = {}
    class_method_summaries: dict[tuple[int, str, str], _PyFnSummary] = {}
    pydantic_opt_fields: dict[tuple[int, str], set[str]] = {}
    reexports: dict[tuple[int, str], tuple[int, str]] = {}

    for idx in py_indices:
        if idx.parsed_tree is None:
            continue
        for stmt in idx.parsed_tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                summaries_by_key[(idx.file_id, stmt.name)] = _build_py_summary(idx.file_id, stmt)
            elif isinstance(stmt, ast.ClassDef):
                for m in stmt.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name != "__init__":
                        msum = _build_py_summary(idx.file_id, m)
                        # Drop leading `self`/`cls` index shift: keep param_deref_unguarded aligned with positional args at call site (self is implicit)
                        if m.args.args and m.args.args[0].arg in ("self", "cls"):
                            msum.param_names = msum.param_names[1:]
                            msum.param_deref_unguarded = {pi - 1 for pi in msum.param_deref_unguarded if pi > 0}
                            msum.sink_params = {pi - 1 for pi in msum.sink_params if pi > 0}
                        class_method_summaries[(idx.file_id, stmt.name, m.name)] = msum
                is_pyd = any(
                    (isinstance(b, ast.Name) and b.id in ("BaseModel", "BaseSettings"))
                    or (isinstance(b, ast.Attribute) and b.attr in ("BaseModel", "BaseSettings"))
                    for b in stmt.bases
                )
                if is_pyd:
                    opt_fs: set[str] = set()
                    for item in stmt.body:
                        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                            d = ast.dump(item.annotation)
                            if "Optional" in d or "Constant(value=None)" in d:
                                opt_fs.add(item.target.id)
                    if opt_fs:
                        pydantic_opt_fields[(idx.file_id, stmt.name)] = opt_fs

    # Resolve imports + single-hop re-export chains (O(1) per import)
    imported_maps: dict[int, dict[str, tuple[int, str]]] = {}
    for idx in py_indices:
        imap: dict[str, tuple[int, str]] = {}
        for imp in idx.imports:
            target = py_by_mod.get(imp.module_spec)
            if target is None:
                cand = py_by_suffix.get(imp.module_spec.lstrip("."))
                if cand is not None:
                    target = cand
            if target is not None:
                for orig, alias in imp.imported_names:
                    imap[alias] = (target.file_id, orig)
                    reexports[(idx.file_id, alias)] = (target.file_id, orig)
        imported_maps[idx.file_id] = imap

    def _resolve_fn(file_id: int, name: str, depth: int = 0, visited: Optional[set[tuple[int, str]]] = None) -> Optional[_PyFnSummary]:
        if depth > _MAX_CALL_DEPTH:
            return None
        vis = set() if visited is None else visited
        key = (file_id, name)
        if key in vis:
            return None
        vis.add(key)
        if key in summaries_by_key:
            return summaries_by_key[key]
        ext = imported_maps.get(file_id, {}).get(name)
        seen_ext: set[tuple[int, str]] = set()
        hops = 0
        while ext is not None and hops < _MAX_CALL_DEPTH:
            if ext in summaries_by_key:
                return summaries_by_key[ext]
            if ext in seen_ext:
                break
            seen_ext.add(ext)
            ext = reexports.get(ext)
            hops += 1
        return None

    # Transitive propagation of may_return_none bounded by _MAX_CALL_DEPTH
    for _ in range(_MAX_CALL_DEPTH):
        changed = False
        for key, s in summaries_by_key.items():
            if s.may_return_none:
                continue
            for callee_name in s.forwarded_return_calls:
                cs = _resolve_fn(s.file_id, callee_name)
                if cs is not None and cs.may_return_none:
                    s.may_return_none = True
                    changed = True
                    break
        if not changed:
            break

    def _emit(fid: int, f: DetectedFinding) -> None:
        if target_file_ids is not None and fid not in target_file_ids:
            return
        findings_by_file.setdefault(fid, []).append(f)

    for idx in py_indices:
        if target_file_ids is not None and idx.file_id not in target_file_ids:
            continue
        if idx.parsed_tree is None:
            continue
        opt_models_in_file: dict[str, set[str]] = {}
        for (mfid, mname), fields in pydantic_opt_fields.items():
            if mfid == idx.file_id:
                opt_models_in_file[mname] = fields
        for imp_alias, (tfid, orig) in imported_maps.get(idx.file_id, {}).items():
            if (tfid, orig) in pydantic_opt_fields:
                opt_models_in_file[imp_alias] = pydantic_opt_fields[(tfid, orig)]

        for fn in [s for s in idx.parsed_tree.body if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            # Map parameter annotations to Pydantic models and local class instances
            local_instances: dict[str, tuple[int, str]] = {}
            for st_i in ast.walk(fn):
                if isinstance(st_i, ast.Assign) and len(st_i.targets) == 1 and isinstance(st_i.targets[0], ast.Name):
                    if isinstance(st_i.value, ast.Call) and isinstance(st_i.value.func, ast.Name):
                        cls_n = st_i.value.func.id
                        if any(k[0] == idx.file_id and k[1] == cls_n for k in class_method_summaries):
                            local_instances[st_i.targets[0].id] = (idx.file_id, cls_n)
                        elif cls_n in imported_maps.get(idx.file_id, {}):
                            tfid, torig = imported_maps[idx.file_id][cls_n]
                            if any(k[0] == tfid and k[1] == torig for k in class_method_summaries):
                                local_instances[st_i.targets[0].id] = (tfid, torig)
            param_models: dict[str, set[str]] = {}
            for a in fn.args.posonlyargs + fn.args.args:
                if isinstance(a.annotation, ast.Name) and a.annotation.id in opt_models_in_file:
                    param_models[a.arg] = opt_models_in_file[a.annotation.id]

            nullable_vars: dict[str, str] = {}
            coro_vars: dict[str, str] = {}
            unmanaged_res: dict[str, tuple[int, str]] = {}
            with_lines = {
                getattr(it.context_expr, "lineno", -1)
                for st in ast.walk(fn)
                if isinstance(st, (ast.With, ast.AsyncWith))
                for it in st.items
            }
            closed_vars: set[str] = {
                c.func.value.id
                for c in ast.walk(fn)
                if isinstance(c, ast.Call)
                and isinstance(c.func, ast.Attribute)
                and isinstance(c.func.value, ast.Name)
                and c.func.attr == "close"
            }

            for sub in ast.walk(fn):
                # Track variable assignments from summarized callees
                if isinstance(sub, ast.Assign) and len(sub.targets) == 1 and isinstance(sub.targets[0], ast.Name):
                    vname = sub.targets[0].id
                    cs = None
                    call_label = ""
                    if isinstance(sub.value, ast.Call) and isinstance(sub.value.func, ast.Name):
                        cs = _resolve_fn(idx.file_id, sub.value.func.id)
                        call_label = sub.value.func.id
                    elif (
                        isinstance(sub.value, ast.Call)
                        and isinstance(sub.value.func, ast.Attribute)
                        and isinstance(sub.value.func.value, ast.Name)
                        and sub.value.func.value.id in local_instances
                    ):
                        cfid, ccls = local_instances[sub.value.func.value.id]
                        cs = class_method_summaries.get((cfid, ccls, sub.value.func.attr))
                        call_label = f"{ccls}.{sub.value.func.attr}"
                    if cs is not None:
                        if cs.is_async:
                            coro_vars[vname] = call_label
                        elif cs.may_return_none:
                            nullable_vars[vname] = call_label
                        if cs.returns_resource and cs.file_id == idx.file_id and sub.lineno not in with_lines and vname not in closed_vars:
                            unmanaged_res[vname] = (sub.lineno, call_label)

                # DF001: Indirect dereference of nullable variable assigned from function summary
                if isinstance(sub, (ast.Attribute, ast.Subscript)) and isinstance(sub.value, ast.Name):
                    vn = sub.value.id
                    if vn in nullable_vars and not _has_none_guard_for(fn, vn):
                        _emit(
                            idx.file_id,
                            _df_finding(
                                "DF001",
                                f"Nullable return '{vn}' from '{nullable_vars[vn]}()' used without None guard",
                                f"'{nullable_vars[vn]}()' can return None across a reachable path; dereferencing '{vn}' without checking may raise AttributeError/TypeError.",
                                "high",
                                "data-flow",
                                sub.lineno,
                                0.9,
                                f"Check 'if {vn} is not None:' before dereferencing '{vn}'.",
                            ),
                        )
                    elif vn in coro_vars:
                        # DF005: Coroutine stored in variable and accessed synchronously without await
                        _emit(
                            idx.file_id,
                            _df_finding(
                                "DF005",
                                f"Unawaited coroutine '{vn}' from async '{coro_vars[vn]}()' accessed directly",
                                f"'{coro_vars[vn]}' is async; '{vn}' holds a coroutine object rather than the resolved result.",
                                "high",
                                "data-flow",
                                sub.lineno,
                                0.93,
                                f"Await '{coro_vars[vn]}(...)' before assigning '{vn}'.",
                            ),
                        )

                # Call-site argument propagation: DF002, DF003, DF006
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    cs = _resolve_fn(idx.file_id, sub.func.id)
                    if cs is not None:
                        for arg_i, arg_node in enumerate(sub.args):
                            # DF002: Passing None or unguarded nullable var/call into unguarded dereferenced param
                            if arg_i in cs.param_deref_unguarded:
                                is_none_lit = isinstance(arg_node, ast.Constant) and arg_node.value is None
                                is_null_var = isinstance(arg_node, ast.Name) and arg_node.id in nullable_vars and not _has_none_guard_for(fn, arg_node.id)
                                is_null_call = isinstance(arg_node, ast.Call) and isinstance(arg_node.func, ast.Name) and bool(
                                    (_resolve_fn(idx.file_id, arg_node.func.id) or _PyFnSummary(0, "", fn)).may_return_none
                                )
                                if is_none_lit or is_null_var or is_null_call:
                                    _emit(
                                        idx.file_id,
                                        _df_finding(
                                            "DF002",
                                            f"Nullable argument passed to unguarded parameter of '{sub.func.id}()'",
                                            f"'{sub.func.id}()' unconditionally dereferences parameter '{cs.param_names[arg_i] if arg_i < len(cs.param_names) else arg_i}' without a None check.",
                                            "high",
                                            "data-flow",
                                            sub.lineno,
                                            0.9,
                                            f"Validate non-None before calling '{sub.func.id}()' or guard the parameter inside '{sub.func.id}'.",
                                        ),
                                    )
                            # DF006: Optional Pydantic field passed into unguarded downstream helper
                            if isinstance(arg_node, ast.Attribute) and isinstance(arg_node.value, ast.Name):
                                opt_set = param_models.get(arg_node.value.id)
                                if opt_set and arg_node.attr in opt_set and arg_i in cs.param_deref_unguarded and not _has_none_guard_for(fn, arg_node.value.id) and not _has_attr_none_guard(fn, arg_node.value.id, arg_node.attr):
                                    _emit(
                                        idx.file_id,
                                        _df_finding(
                                            "DF006",
                                            f"Optional model field '{arg_node.value.id}.{arg_node.attr}' passed to unguarded helper '{sub.func.id}()'",
                                            f"'{arg_node.attr}' is Optional on the Pydantic model and '{sub.func.id}()' dereferences it without a None check.",
                                            "high",
                                            "framework-data-flow",
                                            sub.lineno,
                                            0.89,
                                            f"Guard '{arg_node.value.id}.{arg_node.attr} is not None' before calling '{sub.func.id}()'.",
                                        ),
                                    )
                            # DF003: Unvalidated parameter forwarded to sink parameter (e.g. 0 divisor or raw execute/open)
                            if arg_i in cs.sink_params:
                                is_zero = isinstance(arg_node, ast.Constant) and arg_node.value == 0
                                is_unguarded_p = isinstance(arg_node, ast.Name) and arg_node.id in {a.arg for a in fn.args.args} and not _has_none_guard_for(fn, arg_node.id)
                                if is_zero or is_unguarded_p:
                                    _emit(
                                        idx.file_id,
                                        _df_finding(
                                            "DF003",
                                            f"Unvalidated argument forwarded to sink parameter in '{sub.func.id}()'",
                                            f"Argument passes into a sensitive operation/divisor in '{sub.func.id}()' without validation across caller or callee.",
                                            "medium",
                                            "data-flow",
                                            sub.lineno,
                                            0.88,
                                            f"Validate the argument before calling '{sub.func.id}()' or inside '{sub.func.id}'.",
                                        ),
                                    )

            for rvar, (rline, rfn) in unmanaged_res.items():
                _emit(
                    idx.file_id,
                    _df_finding(
                        "DF004",
                        f"Resource '{rvar}' returned by local factory '{rfn}()' is not closed",
                        f"'{rfn}()' transfers resource ownership to '{rvar}', which lacks 'with' or '.close()'.",
                        "high",
                        "resource-data-flow",
                        rline,
                        0.9,
                        f"Use 'with {rfn}() as {rvar}:' or call '{rvar}.close()' in a 'finally' block.",
                    ),
                )


def _analyze_jsts_interprocedural(
    jsts_indices: list[ModuleIndex],
    target_file_ids: Optional[set[int]],
    findings_by_file: dict[int, list[DetectedFinding]],
) -> None:
    if not jsts_indices:
        return

    fn_re = re.compile(r"(?:export\s+)?(?P<async>\basync\s+)?function\s+(?P<name>[A-Za-z_$][\w$]*)\s*\((?P<params>[^)]*)\)(?:\s*:\s*(?P<ret>(?:[^{\n]|\{[^}\n]*\})+))?\s*\{")
    imp_re = re.compile(r"import\s+\{([^}]+)\}\s+from\s+['\"]([^'\"]+)['\"]")

    by_stem: dict[str, list[ModuleIndex]] = {}
    masked_by_id: dict[int, str] = {}
    summaries_by_key: dict[tuple[int, str], _JsFnSummary] = {}

    for idx in jsts_indices:
        stem = idx.relative_path.replace("\\", "/").rsplit(".", 1)[0]
        tail = stem.split("/")[-1]
        by_stem.setdefault(tail, []).append(idx)
        masked = _strip_js_comments_and_strings(idx.source_code)
        masked_by_id[idx.file_id] = masked

        for name, is_async, params_s, ret_ann, body, fn_line in iter_js_function_blocks(masked):
            raw_params = [p.split(":")[0].split("=")[0].strip() for p in params_s.split(",") if p.strip()]
            may_null = bool(re.search(r"\breturn\s+(?:null|undefined)\s*;", body)) or ("| null" in ret_ann or "| undefined" in ret_ann)
            deref_params: set[int] = set()
            for pi, pname in enumerate(raw_params):
                if re.search(rf"\b{re.escape(pname)}\.[A-Za-z_$][\w$]*", body) and f"{pname}?." not in body:
                    if not re.search(rf"\bif\s*\(\s*!?\s*{re.escape(pname)}\b", body):
                        deref_params.add(pi)
            summaries_by_key[(idx.file_id, name)] = _JsFnSummary(
                file_id=idx.file_id,
                name=name,
                start_line=fn_line,
                is_async=is_async,
                may_return_null=may_null,
                param_names=tuple(raw_params),
                param_deref_unguarded=deref_params,
            )

    def _emit(fid: int, f: DetectedFinding) -> None:
        if target_file_ids is not None and fid not in target_file_ids:
            return
        findings_by_file.setdefault(fid, []).append(f)

    for idx in jsts_indices:
        if target_file_ids is not None and idx.file_id not in target_file_ids:
            continue
        prefix = "TS-DF" if idx.language == "TypeScript" else "JS-DF"
        masked = masked_by_id[idx.file_id]
        lines = masked.splitlines()

        # Resolve ES module named imports
        imported_fns: dict[str, _JsFnSummary] = {}
        for m_imp in imp_re.finditer(idx.source_code):
            mod_tail = m_imp.group(2).rsplit("/", 1)[-1].rsplit(".", 1)[0]
            cands = by_stem.get(mod_tail, [])
            if len(cands) == 1:
                tgt = cands[0]
                for item in m_imp.group(1).split(","):
                    parts = [p.strip() for p in item.split(" as ")]
                    orig = parts[0]
                    alias = parts[1] if len(parts) == 2 else orig
                    if (tgt.file_id, orig) in summaries_by_key:
                        imported_fns[alias] = summaries_by_key[(tgt.file_id, orig)]

        local_fns = {name: s for (fid, name), s in summaries_by_key.items() if fid == idx.file_id}

        # Scan calls & variable flows per function/file
        for li, line in enumerate(lines, start=1):
            # Variable assigned from nullable or async call
            m_assign = re.match(r"^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)(?:\s*:\s*[^=]+)?\s*=\s*(await\s+)?([A-Za-z_$][\w$]*)\s*\(([^)]*)\)", line)
            if m_assign:
                vname, has_await, fn_name, _args_s = m_assign.groups()
                sym = imported_fns.get(fn_name) or local_fns.get(fn_name)
                is_cross = fn_name in imported_fns
                if sym is not None:
                    tail = "\n".join(lines[li : min(len(lines), li + 10)])
                    guarded = bool(re.search(rf"\bif\s*\(\s*!?\s*{re.escape(vname)}\b", tail)) or f"{vname}?." in tail
                    if sym.is_async and not has_await and re.search(rf"\b{re.escape(vname)}\.[A-Za-z_$][\w$]*", tail):
                        rid = f"{prefix}004" if is_cross else f"{prefix}003"
                        _emit(
                            idx.file_id,
                            _df_finding(
                                rid,
                                f"Unawaited Promise '{vname}' from async '{fn_name}()' dereferenced synchronously",
                                f"'{fn_name}()' is async; '{vname}' is a Promise unless awaited.",
                                "high",
                                "data-flow",
                                li,
                                0.91,
                                f"Add 'await {fn_name}(...)' before accessing properties on '{vname}'.",
                            ),
                        )
                    elif sym.may_return_null and not guarded and re.search(rf"\b{re.escape(vname)}\.[A-Za-z_$][\w$]*", tail):
                        rid = f"{prefix}004" if is_cross else f"{prefix}001"
                        _emit(
                            idx.file_id,
                            _df_finding(
                                rid,
                                f"Nullable return '{vname}' from '{fn_name}()' accessed without guard",
                                f"'{fn_name}()' can return null/undefined; accessing '{vname}' without optional chaining or a guard risks TypeError.",
                                "high",
                                "data-flow",
                                li,
                                0.9,
                                f"Guard '{vname}' with 'if ({vname})' or use '{vname}?.prop'.",
                            ),
                        )

            # Direct call passing null/undefined to unguarded parameter (DF002)
            m_call = re.search(r"\b([A-Za-z_$][\w$]*)\s*\(([^)]*)\)", line)
            if m_call and not line.lstrip().startswith(("function ", "async function ")):
                cname, args_raw = m_call.group(1), m_call.group(2)
                sym = imported_fns.get(cname) or local_fns.get(cname)
                if sym is not None and sym.param_deref_unguarded:
                    for ai, aval in enumerate(a.strip() for a in args_raw.split(",")):
                        if ai in sym.param_deref_unguarded and aval in ("null", "undefined"):
                            _emit(
                                idx.file_id,
                                _df_finding(
                                    f"{prefix}002",
                                    f"Literal '{aval}' passed to unguarded parameter in '{cname}()'",
                                    f"'{cname}()' dereferences parameter '{sym.param_names[ai] if ai < len(sym.param_names) else ai}' without checking for null/undefined.",
                                    "high",
                                    "data-flow",
                                    li,
                                    0.9,
                                    f"Validate non-null before calling '{cname}()' or add a guard inside '{cname}'.",
                                ),
                            )


def analyze_interprocedural_dataflow(
    indices: list[ModuleIndex],
    target_file_ids: Optional[set[int]] = None,
) -> dict[int, list[DetectedFinding]]:
    """Phase 16 entry point wired into ProjectGraphService.analyze_dependencies."""
    findings_by_file: dict[int, list[DetectedFinding]] = {}
    py_indices = [idx for idx in indices if idx.language == "Python" and not idx.parse_failed]
    jsts_indices = [idx for idx in indices if idx.language in ("JavaScript", "TypeScript")]

    _analyze_python_interprocedural(py_indices, target_file_ids, findings_by_file)
    _analyze_jsts_interprocedural(jsts_indices, target_file_ids, findings_by_file)
    return findings_by_file

"""Deterministic, bounded cross-file symbol indexing for Python, JavaScript, and TypeScript."""

import ast
from dataclasses import dataclass, field
import json
from pathlib import PurePosixPath
import re
from typing import Optional

from app.models.project_file import ProjectFile
from app.services.javascript_analysis_service import scan_js_tokens

_JS_TS_EXTS = (
    "",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    "/index.ts",
    "/index.tsx",
    "/index.js",
    "/index.jsx",
)

# JS/TS export and import patterns run on lexically masked code + original source for specifiers
_JS_EXPORT_FN_RE = re.compile(
    r"(?:^|\n)[ \t]*export\s+(?P<is_default>default\s+)?(?:async\s+)?function\s+(?P<name>[A-Za-z_$][\w$]*)\s*\((?P<params>[^)]*)\)"
)
_JS_EXPORT_DECL_RE = re.compile(
    r"(?:^|\n)[ \t]*export\s+(?:declare\s+)?(?:const|let|var|class|interface|type|enum)\s+([A-Za-z_$][\w$]*)"
)
_JS_EXPORT_LIST_RE = re.compile(
    r"(?:^|\n)[ \t]*export\s+(?:type\s+)?\{([^}]+)\}(?:\s*from\s*['\"]([^'\"]+)['\"])?"
)
_JS_EXPORT_STAR_RE = re.compile(
    r"(?:^|\n)[ \t]*export\s+\*\s+(?:as\s+([A-Za-z_$][\w$]*)\s+)?from\s+['\"]([^'\"]+)['\"]"
)
_JS_EXPORT_DEFAULT_RE = re.compile(r"(?:^|\n)[ \t]*export\s+default\b")
_CJS_MODULE_EXPORTS_OBJ_RE = re.compile(r"module\.exports\s*=\s*\{([^}]+)\}")
_CJS_EXPORTS_PROP_RE = re.compile(r"(?:module\.)?exports\.([A-Za-z_$][\w$]*)\s*=")
_CJS_DYN_EXPORT_RE = re.compile(r"(?:module\.exports\s*=\s*[A-Za-z_$][\w$]*\b|exports\[)")
_JS_TOP_FN_RE = re.compile(
    r"(?:^|\n)[ \t]*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)"
)
_JS_TOP_ARROW_RE = re.compile(
    r"(?:^|\n)[ \t]*(?:export\s+)?const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?\(([^)]*)\)\s*(?::[^=\n]+)?=>"
)
_JS_ESM_IMPORT_RE = re.compile(
    r"""(?:^|\n)[ \t]*import\s+(?P<type_kw>type\s+)?(?P<clause>[\s\S]*?)\s+from\s+['"](?P<spec>[^'"]+)['"]"""
)
_JS_CJS_REQ_RE = re.compile(r"""\brequire\s*\(\s*['"](?P<spec>[^'"]+)['"]\s*\)""")
_JS_DYN_IMPORT_RE = re.compile(r"""\bimport\s*\(\s*['"](?P<spec>[^'"]+)['"]\s*\)""")


@dataclass(frozen=True)
class FunctionSignature:
    name: str
    min_positional: int
    max_positional: Optional[int]
    positional_names: tuple[str, ...]
    posonly_count: int
    kwonly_names: tuple[str, ...]
    required_kwonly: tuple[str, ...]
    has_varargs: bool
    has_kwargs: bool
    line_start: int
    is_fixed_arity: bool = False


@dataclass(frozen=True)
class ImportRef:
    module_spec: str
    level: int
    imported_names: tuple[tuple[str, str], ...]  # (imported_name, local_alias)
    is_default: bool = False
    is_namespace: bool = False
    is_type_only: bool = False
    is_conditional: bool = False
    is_dynamic: bool = False
    line_start: int = 1
    is_module_import: bool = False  # True for Python `import a.b`


@dataclass
class ModuleIndex:
    file_id: int
    relative_path: str
    language: str
    module_name: str
    source_code: str
    parsed_tree: Optional[ast.Module] = None
    masked_code: Optional[str] = None
    parse_failed: bool = False
    exports: set[str] = field(default_factory=set)
    default_export: bool = False
    default_export_name: Optional[str] = None
    re_exports: dict[str, tuple[str, int, str]] = field(default_factory=dict)
    has_wildcard_reexport: bool = False
    has_dynamic_exports: bool = False
    has_getattr: bool = False
    has_all: bool = False
    all_exports: set[str] = field(default_factory=set)
    functions: dict[str, FunctionSignature] = field(default_factory=dict)
    classes: dict[str, FunctionSignature] = field(default_factory=dict)
    class_methods: dict[str, dict[str, tuple[str, FunctionSignature]]] = field(default_factory=dict)
    class_bases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    imports: list[ImportRef] = field(default_factory=list)
    referenced_names: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class TsConfigPaths:
    base_url: str = ""
    paths: dict[str, tuple[str, ...]] = field(default_factory=dict)


def normalize_posix(path_str: str) -> str:
    parts: list[str] = []
    for part in PurePosixPath(path_str.replace("\\", "/")).parts:
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            else:
                return ""
        else:
            parts.append(part)
    return "/".join(parts)


def parse_tsconfig_json(raw_text: str) -> TsConfigPaths:
    """Safely parse tsconfig.json (read-only) for baseUrl and simple path aliases."""
    try:
        # Strip simple // line comments if present outside strings using scan_js_tokens
        masked, _, _ = scan_js_tokens(raw_text, "JSON", "TSCONFIG")
        # Rebuild raw_text without comments while preserving strings
        cleaned_chars = [
            " " if (masked[idx] == " " and raw_text[idx] in ("/", "*")) else raw_text[idx]
            for idx in range(len(raw_text))
        ]
        # Fallback: standard json.loads on raw_text first
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            data = json.loads("".join(cleaned_chars))
    except Exception:
        return TsConfigPaths()

    if not isinstance(data, dict):
        return TsConfigPaths()
    opts = data.get("compilerOptions")
    if not isinstance(opts, dict):
        return TsConfigPaths()

    base_url_raw = opts.get("baseUrl")
    base_url = normalize_posix(str(base_url_raw)) if isinstance(base_url_raw, str) else ""

    paths_map: dict[str, tuple[str, ...]] = {}
    raw_paths = opts.get("paths")
    if isinstance(raw_paths, dict):
        for alias, targets in raw_paths.items():
            if not isinstance(alias, str) or not isinstance(targets, list):
                continue
            if alias.count("*") > 1:
                continue
            safe_targets: list[str] = []
            for t in targets:
                if isinstance(t, str) and t.count("*") <= 1 and not t.startswith("/"):
                    norm_t = normalize_posix(f"{base_url}/{t}" if base_url else t)
                    if norm_t:
                        safe_targets.append(norm_t)
            if safe_targets:
                paths_map[alias] = tuple(safe_targets)

    return TsConfigPaths(base_url=base_url, paths=paths_map)


def _python_module_name(rel_path: str) -> str:
    norm = rel_path.replace("\\", "/")
    if norm.endswith("/__init__.py"):
        norm = norm[: -len("/__init__.py")]
    elif norm.endswith(".py"):
        norm = norm[:-3]
    return norm.replace("/", ".")


def _build_python_signature(
    name: str, args: ast.arguments, lineno: int, *, drop_first: bool = False
) -> FunctionSignature:
    posonly = [a.arg for a in args.posonlyargs]
    reg_args = [a.arg for a in args.args]
    all_pos = posonly + reg_args
    if drop_first and all_pos:
        if posonly:
            posonly = posonly[1:]
        else:
            reg_args = reg_args[1:]
        all_pos = posonly + reg_args

    num_defaults = len(args.defaults)
    # Defaults align to the end of (posonly + args)
    total_pos_orig = len(args.posonlyargs) + len(args.args)
    first_default_idx = max(0, total_pos_orig - num_defaults - (1 if drop_first else 0))
    min_pos = min(len(all_pos), first_default_idx)

    has_varargs = args.vararg is not None
    has_kwargs = args.kwarg is not None
    max_pos: Optional[int] = None if has_varargs else len(all_pos)

    kwonly = [a.arg for a in args.kwonlyargs]
    req_kw = [
        a.arg for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is None
    ]

    return FunctionSignature(
        name=name,
        min_positional=min_pos,
        max_positional=max_pos,
        positional_names=tuple(all_pos),
        posonly_count=len(posonly),
        kwonly_names=tuple(kwonly),
        required_kwonly=tuple(req_kw),
        has_varargs=has_varargs,
        has_kwargs=has_kwargs,
        line_start=lineno,
        is_fixed_arity=(not has_varargs and not has_kwargs and min_pos == len(all_pos) and not kwonly),
    )


def _parse_js_fixed_params(param_str: str) -> Optional[tuple[str, ...]]:
    """Return tuple of parameter names ONLY if all parameters are simple fixed-arity."""
    stripped = param_str.strip()
    if not stripped:
        return ()
    # Bail out conservatively on complex nested types, destructuring, rest, optional, or defaults
    if any(tok in stripped for tok in ("...", "=", "?", "{", "[", "<", "(")):
        return None
    parts = [p.strip() for p in stripped.split(",")]
    names: list[str] = []
    for p in parts:
        if not p:
            continue
        # Strip simple TypeScript `: Type`
        ident = p.split(":")[0].strip()
        if not re.fullmatch(r"[A-Za-z_$][\w$]*", ident):
            return None
        names.append(ident)
    return tuple(names)


class SymbolIndexService:
    """Builds and resolves ModuleIndex objects across active ProjectFiles."""

    def build_module_index(self, pf: ProjectFile, source_code: str) -> ModuleIndex:
        lang = pf.language or ""
        rel_norm = pf.relative_path.replace("\\", "/")
        if lang == "Python":
            return self._index_python_module(pf.id, rel_norm, source_code)
        if lang in ("JavaScript", "TypeScript"):
            return self._index_js_ts_module(pf.id, rel_norm, lang, source_code)
        return ModuleIndex(
            file_id=pf.id,
            relative_path=rel_norm,
            language=lang,
            module_name=rel_norm,
            source_code=source_code,
        )

    def _index_python_module(
        self, file_id: int, rel_path: str, source_code: str
    ) -> ModuleIndex:
        mod_name = _python_module_name(rel_path)
        idx = ModuleIndex(
            file_id=file_id,
            relative_path=rel_path,
            language="Python",
            module_name=mod_name,
            source_code=source_code,
        )
        try:
            tree = ast.parse(source_code)
        except SyntaxError:
            idx.parse_failed = True
            return idx

        idx.parsed_tree = tree

        # Collect all referenced names for unused-export analysis
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Load, ast.Del)):
                idx.referenced_names.add(node.id)

        def _walk_stmts(stmts: list[ast.stmt], *, in_conditional: bool = False) -> None:
            for stmt in stmts:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not in_conditional:
                        idx.exports.add(stmt.name)
                        if stmt.name == "__getattr__":
                            idx.has_getattr = True
                        idx.functions[stmt.name] = _build_python_signature(
                            stmt.name, stmt.args, stmt.lineno
                        )
                elif isinstance(stmt, ast.ClassDef):
                    if not in_conditional:
                        idx.exports.add(stmt.name)
                        idx.class_bases[stmt.name] = tuple(
                            b.id for b in stmt.bases if isinstance(b, ast.Name)
                        )
                        methods_map: dict[str, tuple[str, FunctionSignature]] = {}
                        for _m in stmt.body:
                            if not isinstance(_m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                continue
                            _decs = _m.decorator_list
                            if not _decs:
                                _kind = "instance"
                            elif (
                                len(_decs) == 1
                                and isinstance(_decs[0], ast.Name)
                                and _decs[0].id in ("staticmethod", "classmethod")
                            ):
                                _kind = _decs[0].id
                            else:
                                continue
                            _sig = _build_python_signature(
                                _m.name,
                                _m.args,
                                _m.lineno,
                                drop_first=(_kind != "staticmethod"),
                            )
                            if _m.name == "__init__" and _kind == "instance":
                                idx.classes[stmt.name] = _sig
                            else:
                                methods_map[_m.name] = (_kind, _sig)
                        if methods_map:
                            idx.class_methods[stmt.name] = methods_map
                        for item in stmt.body:
                            if (
                                isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                                and item.name == "__init__"
                            ):
                                idx.classes[stmt.name] = _build_python_signature(
                                    stmt.name, item.args, stmt.lineno, drop_first=True
                                )
                                break
                elif isinstance(stmt, ast.Assign):
                    if not in_conditional:
                        for t in stmt.targets:
                            if isinstance(t, ast.Name):
                                idx.exports.add(t.id)
                                if t.id == "__all__" and isinstance(
                                    stmt.value, (ast.List, ast.Tuple, ast.Set)
                                ):
                                    idx.has_all = True
                                    for elt in stmt.value.elts:
                                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                            idx.all_exports.add(elt.value)
                elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                    if not in_conditional:
                        idx.exports.add(stmt.target.id)
                elif isinstance(stmt, ast.Import):
                    for alias in stmt.names:
                        bound = alias.asname or alias.name.split(".")[0]
                        if not in_conditional:
                            idx.exports.add(bound)
                        idx.imports.append(
                            ImportRef(
                                module_spec=alias.name,
                                level=0,
                                imported_names=((alias.name, bound),),
                                is_conditional=in_conditional,
                                line_start=stmt.lineno,
                                is_module_import=True,
                            )
                        )
                elif isinstance(stmt, ast.ImportFrom):
                    if stmt.module == "__future__":
                        continue
                    names: list[tuple[str, str]] = []
                    for alias in stmt.names:
                        if alias.name == "*":
                            idx.has_wildcard_reexport = True
                            continue
                        bound = alias.asname or alias.name
                        names.append((alias.name, bound))
                        if not in_conditional:
                            idx.exports.add(bound)
                            idx.re_exports[bound] = (
                                stmt.module or "",
                                stmt.level,
                                alias.name,
                            )
                    if names:
                        idx.imports.append(
                            ImportRef(
                                module_spec=stmt.module or "",
                                level=stmt.level,
                                imported_names=tuple(names),
                                is_conditional=in_conditional,
                                line_start=stmt.lineno,
                            )
                        )
                elif isinstance(stmt, ast.If):
                    # Always treat branches inside `if` as conditional (covers `if TYPE_CHECKING:`)
                    _walk_stmts(stmt.body, in_conditional=True)
                    _walk_stmts(stmt.orelse, in_conditional=True)
                elif isinstance(stmt, ast.Try):
                    # `try: ... except ImportError:` or any try-wrapped import is conditional
                    _walk_stmts(stmt.body, in_conditional=True)
                    for h in stmt.handlers:
                        _walk_stmts(h.body, in_conditional=True)
                    _walk_stmts(stmt.orelse, in_conditional=True)
                    _walk_stmts(stmt.finalbody, in_conditional=True)

        _walk_stmts(tree.body, in_conditional=False)
        if idx.has_all:
            idx.exports.update(idx.all_exports)
        return idx

    def _index_js_ts_module(
        self, file_id: int, rel_path: str, language: str, source_code: str
    ) -> ModuleIndex:
        idx = ModuleIndex(
            file_id=file_id,
            relative_path=rel_path,
            language=language,
            module_name=rel_path,
            source_code=source_code,
        )
        masked_code, _, syntax_err = scan_js_tokens(source_code, language, "GRAPH_LEX")
        idx.masked_code = masked_code
        if syntax_err is not None:
            idx.parse_failed = True
            return idx

        # Extract top-level functions & arrow functions (for conservative fixed-arity checking)
        for pattern in (_JS_TOP_FN_RE, _JS_TOP_ARROW_RE):
            for m in pattern.finditer(masked_code):
                fn_name = m.group(1)
                raw_start = m.start()
                param_slice = source_code[m.start(2) : m.end(2)]
                fixed_params = _parse_js_fixed_params(param_slice)
                lineno = masked_code[:raw_start].count("\n") + 1
                if fixed_params is not None and fn_name not in idx.functions:
                    idx.functions[fn_name] = FunctionSignature(
                        name=fn_name,
                        min_positional=len(fixed_params),
                        max_positional=len(fixed_params),
                        positional_names=fixed_params,
                        posonly_count=0,
                        kwonly_names=(),
                        required_kwonly=(),
                        has_varargs=False,
                        has_kwargs=False,
                        line_start=lineno,
                        is_fixed_arity=True,
                    )

        # Named exports vs default-exported function declarations
        for m in _JS_EXPORT_FN_RE.finditer(masked_code):
            if m.group("is_default"):
                idx.default_export = True
                if m.group("name") in idx.functions and idx.default_export_name is None:
                    idx.default_export_name = m.group("name")
            else:
                idx.exports.add(m.group("name"))
        for m in _JS_EXPORT_DECL_RE.finditer(masked_code):
            idx.exports.add(m.group(1))
        if _JS_EXPORT_DEFAULT_RE.search(masked_code):
            idx.default_export = True
            m_def_ident = re.search(
                r"(?:^|\n)[ \t]*export\s+default\s+([A-Za-z_$][\w$]*)\s*;?", masked_code
            )
            if (
                m_def_ident
                and m_def_ident.group(1) in idx.functions
                and idx.default_export_name is None
            ):
                idx.default_export_name = m_def_ident.group(1)

        # Export lists & re-exports: `export { a, b as c } from './mod'`
        for m in _JS_EXPORT_LIST_RE.finditer(source_code):
            if masked_code[m.start() : m.start() + 20].strip() == "":
                continue
            items_str = m.group(1)
            from_spec = m.group(2)
            names_for_reexport: list[tuple[str, str]] = []
            for part in items_str.split(","):
                clean = part.strip()
                if not clean:
                    continue
                if clean.startswith("type "):
                    clean = clean[5:].strip()
                if " as " in clean:
                    orig, alias = [s.strip() for s in clean.split(" as ", 1)]
                else:
                    orig, alias = clean, clean
                if alias == "default" and not from_spec:
                    idx.default_export = True
                else:
                    idx.exports.add(alias)
                if from_spec:
                    idx.re_exports[alias] = (from_spec, 0, orig)
                    names_for_reexport.append((orig, alias))
            if from_spec and names_for_reexport:
                lineno = source_code[: m.start()].count("\n") + 1
                idx.imports.append(
                    ImportRef(
                        module_spec=from_spec,
                        level=0,
                        imported_names=tuple(names_for_reexport),
                        line_start=lineno,
                    )
                )

        # `export * from './mod'`
        for m in _JS_EXPORT_STAR_RE.finditer(source_code):
            if masked_code[m.start() : m.start() + 10].strip() == "":
                continue
            ns_alias = m.group(1)
            from_spec = m.group(2)
            lineno = source_code[: m.start()].count("\n") + 1
            if ns_alias:
                idx.exports.add(ns_alias)
            else:
                idx.has_wildcard_reexport = True
            idx.imports.append(
                ImportRef(
                    module_spec=from_spec,
                    level=0,
                    imported_names=(),
                    is_namespace=True,
                    line_start=lineno,
                )
            )

        # CommonJS exports
        for m in _CJS_MODULE_EXPORTS_OBJ_RE.finditer(masked_code):
            idx.default_export = True
            for part in m.group(1).split(","):
                key = part.split(":")[0].strip()
                if re.fullmatch(r"[A-Za-z_$][\w$]*", key):
                    idx.exports.add(key)
        for m in _CJS_EXPORTS_PROP_RE.finditer(masked_code):
            idx.exports.add(m.group(1))
            idx.default_export = True
        if _CJS_DYN_EXPORT_RE.search(masked_code):
            idx.has_dynamic_exports = True
            idx.default_export = True

        # ESM imports
        for m in _JS_ESM_IMPORT_RE.finditer(source_code):
            if masked_code[m.start() : m.start() + 10].strip() == "":
                continue
            is_type_only = bool(m.group("type_kw"))
            clause = m.group("clause").strip()
            spec = m.group("spec").strip()
            lineno = source_code[: m.start()].count("\n") + 1

            is_default = False
            is_ns = False
            named_list: list[tuple[str, str]] = []

            if clause.startswith("* as "):
                is_ns = True
                alias = clause[5:].strip()
                if alias:
                    named_list.append(("*", alias))
            else:
                if "{" in clause and "}" in clause:
                    before_brace, brace_part = clause.split("{", 1)
                    default_part = before_brace.replace(",", "").strip()
                    if default_part:
                        is_default = True
                        named_list.append(("default", default_part))
                    inside = brace_part.split("}", 1)[0]
                    for part in inside.split(","):
                        clean = part.strip()
                        if not clean:
                            continue
                        if clean.startswith("type "):
                            clean = clean[5:].strip()
                        if " as " in clean:
                            orig, alias = [s.strip() for s in clean.split(" as ", 1)]
                        else:
                            orig, alias = clean, clean
                        named_list.append((orig, alias))
                else:
                    is_default = True
                    if clause:
                        named_list.append(("default", clause))

            idx.imports.append(
                ImportRef(
                    module_spec=spec,
                    level=0,
                    imported_names=tuple(named_list),
                    is_default=is_default,
                    is_namespace=is_ns,
                    is_type_only=is_type_only,
                    line_start=lineno,
                )
            )

        # CommonJS require()
        for m in _JS_CJS_REQ_RE.finditer(source_code):
            if masked_code[m.start()] == " ":
                continue
            spec = m.group("spec").strip()
            lineno = source_code[: m.start()].count("\n") + 1
            idx.imports.append(
                ImportRef(
                    module_spec=spec,
                    level=0,
                    imported_names=(),
                    is_default=True,
                    line_start=lineno,
                )
            )

        # Dynamic import()
        for m in _JS_DYN_IMPORT_RE.finditer(source_code):
            if masked_code[m.start()] == " ":
                continue
            spec = m.group("spec").strip()
            lineno = source_code[: m.start()].count("\n") + 1
            idx.imports.append(
                ImportRef(
                    module_spec=spec,
                    level=0,
                    imported_names=(),
                    is_dynamic=True,
                    line_start=lineno,
                )
            )

        return idx

    @staticmethod
    def build_python_top_roots(active_by_path: dict[str, int]) -> set[str]:
        """Precompute top-level package/module names for O(1) local-import checks."""
        roots: set[str] = set()
        for p in active_by_path:
            slash = p.find("/")
            if slash != -1:
                roots.add(p[:slash])
            elif p.endswith(".py"):
                roots.add(p[:-3])
        return roots

    @staticmethod
    def resolve_python_target(
        importer_rel: str,
        level: int,
        module_spec: str,
        imported_name: Optional[str],
        active_by_path: dict[str, int],
        active_top_roots: Optional[set[str]] = None,
    ) -> tuple[Optional[int], str, bool]:
        """
        Resolve a Python import to (file_id_or_None, expected_label, is_local_candidate).

        For absolute imports (`level == 0`), `is_local_candidate` is True only if the
        top-level package/module root exists among active project files, preventing
        false positives on stdlib or third-party packages.
        """
        if level >= 1:
            cur_dir = PurePosixPath(importer_rel).parent
            up_parts = [".."] * max(0, level - 1)
            base_dir = cur_dir.joinpath(*up_parts) if up_parts else cur_dir
            candidates: list[str] = []
            if module_spec:
                mod_rel = module_spec.replace(".", "/")
                raw_base = normalize_posix(str(base_dir / mod_rel))
                if raw_base:
                    candidates.extend([f"{raw_base}.py", f"{raw_base}/__init__.py"])
                if imported_name:
                    sub = normalize_posix(str(base_dir / mod_rel / imported_name))
                    if sub:
                        candidates.extend([f"{sub}.py", f"{sub}/__init__.py"])
                expected = f"{raw_base or mod_rel}.py"
            else:
                target_part = imported_name or ""
                sub = normalize_posix(str(base_dir / target_part))
                if sub:
                    candidates.extend([f"{sub}.py", f"{sub}/__init__.py"])
                expected = f"{sub or target_part}.py"

            for cand in candidates:
                if cand in active_by_path:
                    return active_by_path[cand], cand, True
            return None, expected, True

        # Absolute import (`level == 0`): only treat as local if top-level package/module exists in project
        if not module_spec:
            return None, "", False
        parts = module_spec.split(".")
        top = parts[0]
        if active_top_roots is not None:
            top_exists = top in active_top_roots
        else:
            top_exists = any(
                p == f"{top}.py" or p.startswith(f"{top}/") for p in active_by_path
            )
        if not top_exists:
            return None, module_spec, False

        mod_rel = module_spec.replace(".", "/")
        for cand in (f"{mod_rel}.py", f"{mod_rel}/__init__.py"):
            if cand in active_by_path:
                return active_by_path[cand], cand, True
        return None, f"{mod_rel}.py", True

    @staticmethod
    def resolve_js_target(
        importer_rel: str,
        spec: str,
        active_by_path: dict[str, int],
        tsconfig: Optional[TsConfigPaths] = None,
    ) -> tuple[Optional[int], str, bool]:
        """Resolve relative or tsconfig-aliased JS/TS import to (file_id, label, is_local)."""
        candidate_bases: list[str] = []
        is_local = False

        if spec.startswith("./") or spec.startswith("../"):
            is_local = True
            cur_dir = PurePosixPath(importer_rel).parent
            norm = normalize_posix(str(cur_dir / spec))
            if norm:
                candidate_bases.append(norm)
        elif tsconfig and tsconfig.paths:
            for alias, targets in tsconfig.paths.items():
                if "*" in alias:
                    prefix, suffix = alias.split("*", 1)
                    if spec.startswith(prefix) and spec.endswith(suffix):
                        mid = spec[len(prefix) : len(spec) - len(suffix) if suffix else len(spec)]
                        is_local = True
                        for t in targets:
                            candidate_bases.append(normalize_posix(t.replace("*", mid)))
                elif spec == alias:
                    is_local = True
                    candidate_bases.extend(targets)

        if not is_local:
            return None, spec, False

        for base in candidate_bases:
            if not base:
                continue
            for ext in _JS_TS_EXTS:
                cand = f"{base}{ext}"
                if cand in active_by_path:
                    return active_by_path[cand], cand, True
        return None, spec, True

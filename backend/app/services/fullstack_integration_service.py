"""Cross-framework and full-stack static integration analysis (read-only, no code execution)."""

import ast
from dataclasses import dataclass, field
import re
from typing import Optional

from app.services.analysis_types import DetectedFinding
from app.services.symbol_index_service import ModuleIndex

_HTTP_METHODS = frozenset({"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"})


@dataclass
class FieldSpec:
    name: str
    alias: Optional[str] = None
    type_name: str = "any"
    required: bool = True
    optional: bool = False


@dataclass
class PydanticModelInfo:
    name: str
    fields: dict[str, FieldSpec] = field(default_factory=dict)
    populate_by_name: bool = False
    extra_forbid: bool = False


@dataclass
class BackendRoute:
    file_id: int
    line: int
    framework: str  # "FastAPI" | "Flask" | "Django"
    raw_path: str
    norm_path: str
    method: str
    required_query: set[str] = field(default_factory=set)
    optional_query: set[str] = field(default_factory=set)
    body_model: Optional[str] = None
    response_model: Optional[str] = None
    response_is_list: bool = False
    status_code: Optional[int] = None
    auth_required: bool = False
    auth_scheme: Optional[str] = None  # "bearer" | "cookie" | "session" | "basic"
    django_converters: tuple[tuple[str, str], ...] = ()
    django_post_fields: set[str] = field(default_factory=set)
    django_get_fields: set[str] = field(default_factory=set)
    json_keys: set[str] = field(default_factory=set)
    fn_node: Optional[ast.FunctionDef | ast.AsyncFunctionDef] = None


@dataclass
class FrontendCall:
    file_id: int
    line: int
    raw_url: str
    norm_path: str
    method: str
    has_body: bool = False
    body_fields: dict[str, str] = field(default_factory=dict)  # field -> inferred literal type
    query_params: set[str] = field(default_factory=set)
    auth_header: Optional[str] = None  # raw header expr
    credentials_mode: Optional[str] = None
    response_type: Optional[str] = None
    accessed_props: set[str] = field(default_factory=set)
    non_optional_props: set[str] = field(default_factory=set)
    envelope_props: set[str] = field(default_factory=set)
    is_refresh: bool = False
    raw_segments: tuple[str, ...] = ()


def _normalize_route_path(raw: str) -> Optional[str]:
    cleaned = raw.strip()
    if not cleaned or cleaned.startswith(("http://", "https://", "//")):
        return None
    if "?" in cleaned:
        cleaned = cleaned.split("?", 1)[0]
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    # Normalize template/path/converter params to `{param}`
    cleaned = re.sub(r"\$\{[^}]+\}", "{param}", cleaned)
    cleaned = re.sub(r"<(?:[A-Za-z_]\w*:)?([A-Za-z_]\w*)>", "{param}", cleaned)
    cleaned = re.sub(r"\{[A-Za-z_]\w*\}", "{param}", cleaned)
    if len(cleaned) > 1 and cleaned.endswith("/"):
        cleaned = cleaned[:-1]
    return cleaned


def _join_prefix(prefix: str, path: str) -> str:
    p = prefix.strip().rstrip("/")
    s = path.strip()
    if not p:
        return s if s.startswith("/") else "/" + s
    if not p.startswith("/"):
        p = "/" + p
    if not s or s == "/":
        return p
    return p + (s if s.startswith("/") else "/" + s)


def _py_type_label(ann: Optional[ast.AST]) -> tuple[str, bool]:
    """Return (simple_type, is_optional)."""
    if ann is None:
        return "any", False
    dump = ast.dump(ann)
    is_opt = "Optional" in dump or "Constant(value=None)" in dump
    if isinstance(ann, ast.Name):
        return ann.id, is_opt
    if isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name):
        if ann.value.id == "Optional":
            inner, _ = _py_type_label(ann.slice)
            return inner, True
        if ann.value.id in ("list", "List", "Sequence"):
            return "array", is_opt
        if ann.value.id in ("dict", "Dict"):
            return "object", is_opt
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        l_t, l_o = _py_type_label(ann.left)
        r_t, r_o = _py_type_label(ann.right)
        if l_t == "None" or isinstance(ann.left, ast.Constant) and ann.left.value is None:
            return r_t, True
        if r_t == "None" or isinstance(ann.right, ast.Constant) and ann.right.value is None:
            return l_t, True
        return l_t, l_o or r_o
    return "any", is_opt


def _types_compatible(py_type: str, js_type: str) -> bool:
    if py_type == "any" or js_type == "any":
        return True
    mapping = {
        "int": {"number"},
        "float": {"number"},
        "str": {"string"},
        "bool": {"boolean"},
        "list": {"array"},
        "array": {"array"},
        "dict": {"object"},
        "object": {"object"},
    }
    allowed = mapping.get(py_type)
    return True if allowed is None else (js_type in allowed)


def _literal_js_type(expr: str) -> str:
    s = expr.strip()
    if s.startswith(("'", '"', "`")):
        return "string"
    if s in ("true", "false"):
        return "boolean"
    if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
        return "number"
    if s.startswith("["):
        return "array"
    if s.startswith("{"):
        return "object"
    return "any"


def _extract_pydantic_models(indices: list[ModuleIndex]) -> dict[str, PydanticModelInfo]:
    models: dict[str, PydanticModelInfo] = {}
    for idx in indices:
        if idx.language != "Python" or idx.parsed_tree is None:
            continue
        for stmt in idx.parsed_tree.body:
            if not isinstance(stmt, ast.ClassDef):
                continue
            is_model = any(
                (isinstance(b, ast.Name) and b.id in ("BaseModel", "BaseSettings"))
                or (isinstance(b, ast.Attribute) and b.attr in ("BaseModel", "BaseSettings"))
                for b in stmt.bases
            )
            if not is_model:
                continue
            info = PydanticModelInfo(name=stmt.name)
            for item in stmt.body:
                if isinstance(item, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "model_config" for t in item.targets
                ):
                    dump = ast.dump(item.value)
                    if "populate_by_name" in dump and "True" in dump:
                        info.populate_by_name = True
                    if "forbid" in dump:
                        info.extra_forbid = True
                elif isinstance(item, ast.ClassDef) and item.name == "Config":
                    for c_item in item.body:
                        if isinstance(c_item, ast.Assign):
                            for t in c_item.targets:
                                if isinstance(t, ast.Name) and t.id in ("allow_population_by_field_name", "populate_by_name"):
                                    if isinstance(c_item.value, ast.Constant) and c_item.value.value is True:
                                        info.populate_by_name = True
                                elif isinstance(t, ast.Name) and t.id == "extra":
                                    if isinstance(c_item.value, ast.Constant) and c_item.value.value == "forbid":
                                        info.extra_forbid = True
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    fname = item.target.id
                    if fname == "model_config":
                        continue
                    t_name, is_opt = _py_type_label(item.annotation)
                    alias: Optional[str] = None
                    req = item.value is None
                    if isinstance(item.value, ast.Call):
                        fn_n = item.value.func.id if isinstance(item.value.func, ast.Name) else ""
                        if fn_n == "Field":
                            req = True
                            if item.value.args and not (
                                isinstance(item.value.args[0], ast.Constant)
                                and item.value.args[0].value is Ellipsis
                            ):
                                req = False
                            for kw in item.value.keywords:
                                if kw.arg in ("default", "default_factory"):
                                    req = False
                                elif kw.arg in ("alias", "serialization_alias") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                                    alias = kw.value.value
                    info.fields[fname] = FieldSpec(
                        name=fname, alias=alias, type_name=t_name, required=req, optional=is_opt
                    )
            models[stmt.name] = info
    return models


def _extract_backend_routes(
    indices: list[ModuleIndex], models: dict[str, PydanticModelInfo]
) -> tuple[list[BackendRoute], set[str], list[DetectedFinding]]:
    routes: list[BackendRoute] = []
    auth_dep_names: set[str] = set()
    auth_scheme_by_dep: dict[str, str] = {}
    findings: list[DetectedFinding] = []

    # First pass: collect router/blueprint prefixes & auth helper functions
    router_prefixes: dict[tuple[int, str], str] = {}
    included_prefixes: dict[tuple[int, str], str] = {}
    view_fn_map: dict[tuple[int, str], ast.FunctionDef | ast.AsyncFunctionDef] = {}

    for idx in indices:
        if idx.language != "Python" or idx.parsed_tree is None:
            continue
        tree = idx.parsed_tree
        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                view_fn_map[(idx.file_id, stmt.name)] = stmt
                dump = ast.dump(stmt)
                if "OAuth2PasswordBearer" in dump or "HTTPBearer" in dump or "HTTPException" in dump and "401" in dump:
                    auth_dep_names.add(stmt.name)
                    auth_scheme_by_dep[stmt.name] = "bearer"
                elif "id='Cookie'" in dump or "attr='Cookie'" in dump or "session" in stmt.name.lower():
                    if "current_user" in stmt.name.lower() or "auth" in stmt.name.lower():
                        auth_dep_names.add(stmt.name)
                        auth_scheme_by_dep[stmt.name] = "cookie"
            elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                tname = stmt.targets[0].id
                if isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name):
                    cname = stmt.value.func.id
                    if cname in ("OAuth2PasswordBearer", "HTTPBearer"):
                        auth_dep_names.add(tname)
                        auth_scheme_by_dep[tname] = "bearer"
                    elif cname in ("APIRouter", "Blueprint"):
                        for kw in stmt.value.keywords:
                            if kw.arg in ("prefix", "url_prefix") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                                router_prefixes[(idx.file_id, tname)] = kw.value.value
        if "include_router" in idx.source_code or "register_blueprint" in idx.source_code:
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr in ("include_router", "register_blueprint") and node.args and isinstance(node.args[0], ast.Name):
                        rname = node.args[0].id
                        for kw in node.keywords:
                            if kw.arg in ("prefix", "url_prefix") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                                included_prefixes[(idx.file_id, rname)] = kw.value.value

    # Map imported symbols across Python files for Django urlpatterns -> views
    py_by_mod = {idx.module_name: idx for idx in indices if idx.language == "Python"}
    py_by_suffix: dict[str, ModuleIndex] = {}
    for mod_name, mod_idx in py_by_mod.items():
        parts = mod_name.split(".")
        for i in range(len(parts)):
            py_by_suffix.setdefault(".".join(parts[i:]), mod_idx)

    # Collect Django include(...) prefix mounts across Python urls modules
    django_include_prefixes: dict[int, str] = {}
    for idx in indices:
        if idx.language != "Python" or idx.parsed_tree is None or "django" not in idx.source_code:
            continue
        for node in ast.walk(idx.parsed_tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("path", "re_path")
                and len(node.args) >= 2
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
                and isinstance(node.args[1], ast.Call)
                and isinstance(node.args[1].func, ast.Name)
                and node.args[1].func.id == "include"
                and node.args[1].args
                and isinstance(node.args[1].args[0], ast.Constant)
                and isinstance(node.args[1].args[0].value, str)
            ):
                inc_mod = node.args[1].args[0].value
                target_idx = py_by_mod.get(inc_mod) or py_by_suffix.get(inc_mod.lstrip("."))
                if target_idx is not None:
                    inc_prefix = "/" + node.args[0].value.lstrip("/")
                    inc_prefix = re.sub(r"\(\?P<([A-Za-z_]\w*)>[^)]+\)", "{param}", inc_prefix)
                    inc_prefix = inc_prefix.lstrip("^").rstrip("$")
                    django_include_prefixes[target_idx.file_id] = inc_prefix

    for idx in indices:
        if idx.language != "Python" or idx.parsed_tree is None:
            continue
        tree = idx.parsed_tree
        src_dump = idx.source_code
        is_fastapi = "fastapi" in src_dump
        is_flask = "flask" in src_dump
        is_django = "django" in src_dump

        # Imported view lookup for Django urls.py
        imported_views: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        for imp in idx.imports:
            target = py_by_mod.get(imp.module_spec) or py_by_suffix.get(imp.module_spec.lstrip("."))
            if target is not None:
                for orig, alias in imp.imported_names:
                    fn = view_fn_map.get((target.file_id, orig))
                    if fn is not None:
                        imported_views[alias] = fn

        # Django path(...) / re_path(...) in urlpatterns
        if is_django:
            django_prefix = django_include_prefixes.get(idx.file_id, "")
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("path", "re_path") and len(node.args) >= 2:
                    if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and isinstance(node.args[1], ast.Name):
                        raw_seg = node.args[0].value
                        if node.func.id == "re_path":
                            raw_seg = re.sub(r"\(\?P<([A-Za-z_]\w*)>[^)]+\)", "{param}", raw_seg)
                            raw_seg = raw_seg.lstrip("^").rstrip("$")
                        raw_p = "/" + raw_seg.lstrip("/")
                        if django_prefix:
                            raw_p = _join_prefix(django_prefix, raw_p)
                        norm_p = _normalize_route_path(raw_p)
                        if not norm_p:
                            continue
                        vfn = imported_views.get(node.args[1].id) or view_fn_map.get((idx.file_id, node.args[1].id))
                        methods = ["GET"]
                        auth_req = False
                        post_fields: set[str] = set()
                        get_fields: set[str] = set()
                        json_keys: set[str] = set()
                        if vfn is not None:
                            vdump = ast.dump(vfn)
                            for d in vfn.decorator_list:
                                dname = d.id if isinstance(d, ast.Name) else (d.func.id if isinstance(d, ast.Call) and isinstance(d.func, ast.Name) else "")
                                if dname == "require_POST":
                                    methods = ["POST"]
                                elif dname == "require_GET":
                                    methods = ["GET"]
                                elif dname == "login_required":
                                    auth_req = True
                            if 'request.method' in ast.unparse(vfn) if hasattr(ast, "unparse") else False:
                                for m_lit in ("POST", "PUT", "DELETE", "PATCH"):
                                    if f"'{m_lit}'" in vdump or f'"{m_lit}"' in vdump:
                                        methods = [m_lit]
                                        break
                            for sub in ast.walk(vfn):
                                if isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Attribute) and isinstance(sub.value.value, ast.Name) and sub.value.value.id == "request":
                                    if isinstance(sub.slice, ast.Constant) and isinstance(sub.slice.value, str):
                                        if sub.value.attr == "POST":
                                            post_fields.add(sub.slice.value)
                                        elif sub.value.attr == "GET":
                                            get_fields.add(sub.slice.value)
                                elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "JsonResponse" and sub.args and isinstance(sub.args[0], ast.Dict):
                                    for k in sub.args[0].keys:
                                        if isinstance(k, ast.Constant) and isinstance(k.value, str):
                                            json_keys.add(k.value)
                        convs = tuple(re.findall(r"<([A-Za-z_]\w*):([A-Za-z_]\w*)>", raw_p))
                        for m_name in methods:
                            routes.append(
                                BackendRoute(
                                    file_id=idx.file_id,
                                    line=node.lineno,
                                    framework="Django",
                                    raw_path=raw_p,
                                    norm_path=norm_p,
                                    method=m_name,
                                    auth_required=auth_req,
                                    auth_scheme="session" if auth_req else None,
                                    django_converters=convs,
                                    django_post_fields=post_fields,
                                    django_get_fields=get_fields,
                                    json_keys=json_keys,
                                    fn_node=vfn,
                                )
                            )

        # FastAPI / Flask decorators
        for stmt in tree.body:
            if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in stmt.decorator_list:
                if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and isinstance(dec.func.value, ast.Name)):
                    continue
                obj_name = dec.func.value.id
                attr = dec.func.attr.lower()
                if not (dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str)):
                    continue
                raw_path = dec.args[0].value
                prefix = included_prefixes.get((idx.file_id, obj_name)) or router_prefixes.get((idx.file_id, obj_name), "")
                full_raw = _join_prefix(prefix, raw_path)
                norm_p = _normalize_route_path(full_raw)
                if not norm_p:
                    continue

                if is_fastapi and attr in ("get", "post", "put", "delete", "patch", "head", "options"):
                    resp_model: Optional[str] = None
                    resp_is_list = False
                    status_code: Optional[int] = None
                    for kw in dec.keywords:
                        if kw.arg == "response_model":
                            if isinstance(kw.value, ast.Name):
                                resp_model = kw.value.id
                            elif isinstance(kw.value, ast.Subscript) and isinstance(kw.value.value, ast.Name) and kw.value.value.id in ("list", "List"):
                                resp_is_list = True
                                if isinstance(kw.value.slice, ast.Name):
                                    resp_model = kw.value.slice.id
                        elif kw.arg == "status_code" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, int):
                            status_code = kw.value.value

                    # Inspect signature for query params, body model, and auth dependencies
                    req_q: set[str] = set()
                    opt_q: set[str] = set()
                    body_m: Optional[str] = None
                    auth_req = False
                    auth_sch: Optional[str] = None
                    path_params = set(re.findall(r"\{([A-Za-z_]\w*)\}", full_raw))

                    args = stmt.args.args
                    dflts = [None] * (len(args) - len(stmt.args.defaults)) + list(stmt.args.defaults)
                    for arg, dflt in zip(args, dflts):
                        aname = arg.arg
                        if aname in path_params:
                            continue
                        if isinstance(dflt, ast.Call) and isinstance(dflt.func, ast.Name) and dflt.func.id == "Depends":
                            if dflt.args and isinstance(dflt.args[0], ast.Name):
                                dep_n = dflt.args[0].id
                                if dep_n in auth_dep_names or "current_user" in dep_n.lower() or "auth" in dep_n.lower():
                                    auth_req = True
                                    auth_sch = auth_scheme_by_dep.get(dep_n, "bearer")
                            continue
                        if isinstance(dflt, ast.Call) and isinstance(dflt.func, ast.Name) and dflt.func.id == "Cookie":
                            if "token" in aname or "session" in aname or "auth" in aname:
                                auth_req = True
                                auth_sch = "cookie"
                            continue
                        t_label, is_opt = _py_type_label(arg.annotation)
                        if t_label in models:
                            body_m = t_label
                        elif not (isinstance(dflt, ast.Call) and isinstance(dflt.func, ast.Name) and dflt.func.id == "Header"):
                            if dflt is None and not is_opt:
                                req_q.add(aname)
                            else:
                                opt_q.add(aname)

                    routes.append(
                        BackendRoute(
                            file_id=idx.file_id,
                            line=stmt.lineno,
                            framework="FastAPI",
                            raw_path=full_raw,
                            norm_path=norm_p,
                            method=attr.upper(),
                            required_query=req_q,
                            optional_query=opt_q,
                            body_model=body_m,
                            response_model=resp_model,
                            response_is_list=resp_is_list,
                            status_code=status_code,
                            auth_required=auth_req,
                            auth_scheme=auth_sch,
                            fn_node=stmt,
                        )
                    )

                elif is_flask and attr in ("route", "get", "post", "put", "delete", "patch"):
                    methods = [attr.upper()] if attr != "route" else ["GET"]
                    if attr == "route":
                        for kw in dec.keywords:
                            if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                                ms = [e.value.upper() for e in kw.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                                if ms:
                                    methods = ms
                    auth_req = any(
                        (isinstance(d, ast.Name) and "login_required" in d.id)
                        or (isinstance(d, ast.Attribute) and "login_required" in d.attr)
                        for d in stmt.decorator_list
                    )
                    for m_name in methods:
                        routes.append(
                            BackendRoute(
                                file_id=idx.file_id,
                                line=stmt.lineno,
                                framework="Flask",
                                raw_path=full_raw,
                                norm_path=norm_p,
                                method=m_name,
                                auth_required=auth_req,
                                auth_scheme="session" if auth_req else None,
                                fn_node=stmt,
                            )
                        )

    # API003: duplicate conflicting endpoint contracts across files
    seen_contracts: dict[tuple[str, str], BackendRoute] = {}
    for rt in routes:
        key = (rt.method, rt.norm_path)
        prev = seen_contracts.get(key)
        if prev is not None and prev.file_id != rt.file_id:
            findings.append(
                DetectedFinding(
                    rule_id="API003",
                    title=f"Conflicting backend route '{rt.method} {rt.norm_path}' across modules",
                    description=f"Endpoint '{rt.method} {rt.norm_path}' is registered in multiple backend files (conflicts with line {prev.line}).",
                    severity="medium",
                    category="api-contract",
                    line_start=rt.line,
                    line_end=rt.line,
                    column_number=1,
                    confidence=0.9,
                    detection_source="Static Analysis",
                    suggested_resolution="Consolidate or disambiguate the duplicate route path/method across modules.",
                )
            )
        elif prev is None:
            seen_contracts[key] = rt

    return routes, auth_dep_names, findings


def _extract_frontend_info(
    indices: list[ModuleIndex],
) -> tuple[
    list[FrontendCall],
    dict[str, dict[str, tuple[str, bool]]],
    dict[str, object],
]:
    calls: list[FrontendCall] = []
    ts_interfaces: dict[str, dict[str, tuple[str, bool]]] = {}
    auth_env: dict[str, object] = {
        "has_auth_interceptor": False,
        "auth_scheme": None,
        "credentials_mode": None,
        "base_url": "",
    }

    # Collect TS interfaces & centralized auth/baseURL config
    for idx in indices:
        if idx.language not in ("JavaScript", "TypeScript"):
            continue
        src = idx.source_code
        m_base = re.search(r"(?:baseURL|API_BASE_URL|BASE_URL)\s*[:=]\s*['\"]([^'\"]+)['\"]", src)
        if m_base and not auth_env["base_url"]:
            auth_env["base_url"] = m_base.group(1)
        if "interceptors.request.use" in src and ("Authorization" in src or "token" in src.lower()):
            auth_env["has_auth_interceptor"] = True
            if "Bearer" in src:
                auth_env["auth_scheme"] = "bearer"
        if re.search(r"withCredentials\s*:\s*true|credentials\s*:\s*['\"]include['\"]", src):
            auth_env["credentials_mode"] = "include"

        if idx.language == "TypeScript":
            for m_if in re.finditer(r"\binterface\s+([A-Za-z_$][\w$]*)\s*\{([^}]*)\}", src, re.DOTALL):
                iname = m_if.group(1)
                fields: dict[str, tuple[str, bool]] = {}
                for line in re.split(r"[;\n]", m_if.group(2)):
                    m_f = re.match(r"^\s*([A-Za-z_$][\w$]*)(\?)?\s*:\s*([^;,\n]+)", line)
                    if m_f:
                        fname, opt_q, ftype = m_f.group(1), bool(m_f.group(2)), m_f.group(3).strip()
                        norm_t = "number" if "number" in ftype else ("string" if "string" in ftype else ("boolean" if "boolean" in ftype else "any"))
                        fields[fname] = (norm_t, opt_q)
                ts_interfaces[iname] = fields

    # Extract fetch() and axios/client calls
    fetch_start_re = re.compile(r"\bfetch\s*\(\s*(['\"`])([^'\"`]+)\1")
    axios_re = re.compile(
        r"\b(?:axios|api|apiClient|client)\.(get|post|put|delete|patch)\s*(?:<([A-Za-z_$][\w$]*)(?:\[\])?>)?\s*\(\s*(['\"`])([^'\"`]+)\3(?:\s*,\s*(\{[\s\S]{0,300}?\}))?"
    )

    def _extract_fetch_opts(text: str, after_url_idx: int) -> str:
        rest = text[after_url_idx:]
        m_comma = re.match(r"^\s*,\s*\{", rest)
        if not m_comma:
            return ""
        start = after_url_idx + m_comma.end() - 1
        depth = 0
        for pos in range(start, min(len(text), start + 800)):
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
                if depth == 0:
                    return text[start : pos + 1]
        return ""

    for idx in indices:
        if idx.language not in ("JavaScript", "TypeScript"):
            continue
        src = idx.source_code
        base_url: str = auth_env["base_url"]  # type: ignore[assignment]

        for m in fetch_start_re.finditer(src):
            raw_url = m.group(2)
            opts = _extract_fetch_opts(src, m.end())
            lineno = src[: m.start()].count("\n") + 1
            method = "GET"
            m_meth = re.search(r"method\s*:\s*['\"]([A-Za-z]+)['\"]", opts)
            if m_meth:
                method = m_meth.group(1).upper()
            full_url = _join_prefix(base_url, raw_url) if base_url and not raw_url.startswith(base_url) else raw_url
            norm_p = _normalize_route_path(full_url)
            if not norm_p:
                continue

            has_body = bool(re.search(r"\bbody\s*:", opts))
            body_fields: dict[str, str] = {}
            m_jb = re.search(r"JSON\.stringify\s*\(\s*\{([^}]*)\}\s*\)", opts)
            if m_jb:
                for part in m_jb.group(1).split(","):
                    if ":" in part:
                        k, v = part.split(":", 1)
                        k_clean = k.strip().strip("'\"")
                        if re.fullmatch(r"[A-Za-z_$][\w$]*", k_clean):
                            body_fields[k_clean] = _literal_js_type(v)
                    else:
                        k_clean = part.strip()
                        if re.fullmatch(r"[A-Za-z_$][\w$]*", k_clean):
                            body_fields[k_clean] = "any"

            q_params: set[str] = set()
            if "?" in raw_url:
                q_str = raw_url.split("?", 1)[1]
                for qp in q_str.split("&"):
                    if "=" in qp:
                        q_params.add(qp.split("=", 1)[0].strip())

            auth_hdr: Optional[str] = None
            m_auth = re.search(r"['\"]?Authorization['\"]?\s*:\s*([^,\n}]+)", opts)
            if m_auth:
                auth_hdr = m_auth.group(1).strip()

            cred_mode: Optional[str] = None
            m_cred = re.search(r"credentials\s*:\s*['\"]([a-z]+)['\"]", opts)
            if m_cred:
                cred_mode = m_cred.group(1)

            # Check response typing & property access in nearby lines (bounded before next API call)
            src_lines = src.splitlines()
            cur_line = src_lines[lineno - 1] if 0 <= lineno - 1 < len(src_lines) else ""
            tail_lines = src_lines[lineno : min(len(src_lines), lineno + 10)]
            bounded_tail: list[str] = []
            for tl in tail_lines:
                if re.search(r"\b(?:fetch|axios|api|apiClient|client)\s*(?:\(|\.)", tl):
                    break
                bounded_tail.append(tl)
            window = "\n".join([cur_line, *bounded_tail])
            resp_type: Optional[str] = None
            m_rt = re.search(r":\s*([A-Za-z_$][\w$]*)\s*=\s*await\b", cur_line)
            if m_rt:
                resp_type = m_rt.group(1)
            accessed_props: set[str] = set()
            non_opt_props: set[str] = set()
            for m_acc in re.finditer(
                r"\b(?:data|res|resp|user|result)\.([A-Za-z_$][\w$]*)(?:\s*\(|\.[A-Za-z_$][\w$]*\s*\()",
                window,
            ):
                accessed_props.add(m_acc.group(1))
                non_opt_props.add(m_acc.group(1))
            for m_acc2 in re.finditer(r"\b(?:data|res|resp|user|result)\.([A-Za-z_$][\w$]*)", window):
                accessed_props.add(m_acc2.group(1))

            calls.append(
                FrontendCall(
                    file_id=idx.file_id,
                    line=lineno,
                    raw_url=raw_url,
                    norm_path=norm_p,
                    method=method,
                    has_body=has_body,
                    body_fields=body_fields,
                    query_params=q_params,
                    auth_header=auth_hdr,
                    credentials_mode=cred_mode,
                    response_type=resp_type,
                    accessed_props=accessed_props,
                    non_optional_props=non_opt_props,
                    is_refresh="refresh" in norm_p.lower(),
                    raw_segments=tuple(s for s in raw_url.split("/") if s),
                )
            )

        for m in axios_re.finditer(src):
            method = m.group(1).upper()
            resp_type = m.group(2)
            raw_url = m.group(4)
            arg2 = m.group(5) or ""
            lineno = src[: m.start()].count("\n") + 1
            full_url = _join_prefix(base_url, raw_url) if base_url and not raw_url.startswith(base_url) else raw_url
            norm_p = _normalize_route_path(full_url)
            if not norm_p:
                continue

            body_fields = {}
            if method in ("POST", "PUT", "PATCH") and arg2.strip().startswith("{"):
                inner = arg2.strip()[1:-1]
                for part in inner.split(","):
                    if ":" in part:
                        k, v = part.split(":", 1)
                        k_clean = k.strip().strip("'\"")
                        if re.fullmatch(r"[A-Za-z_$][\w$]*", k_clean) and k_clean not in ("params", "headers"):
                            body_fields[k_clean] = _literal_js_type(v)

            q_params = set()
            m_params = re.search(r"params\s*:\s*\{([^}]*)\}", arg2)
            if m_params:
                for part in m_params.group(1).split(","):
                    k_clean = part.split(":", 1)[0].strip().strip("'\"")
                    if re.fullmatch(r"[A-Za-z_$][\w$]*", k_clean):
                        q_params.add(k_clean)

            src_lines = src.splitlines()
            cur_line = src_lines[lineno - 1] if 0 <= lineno - 1 < len(src_lines) else ""
            tail_lines = src_lines[lineno : min(len(src_lines), lineno + 10)]
            bounded_tail: list[str] = []
            for tl in tail_lines:
                if re.search(r"\b(?:fetch|axios|api|apiClient|client)\s*(?:\(|\.)", tl):
                    break
                bounded_tail.append(tl)
            window = "\n".join([cur_line, *bounded_tail])

            auth_hdr: Optional[str] = None
            m_auth = re.search(r"['\"]?Authorization['\"]?\s*:\s*([^,\n}]+)", arg2 + "\n" + window)
            if m_auth:
                auth_hdr = m_auth.group(1).strip()

            cred_mode: Optional[str] = None
            m_cred = re.search(r"withCredentials\s*:\s*(true|false)\b", arg2)
            if m_cred:
                cred_mode = "include" if m_cred.group(1) == "true" else "omit"

            accessed_props = set()
            non_opt_props = set()
            for m_acc in re.finditer(
                r"\b(?:data|res|resp|user|result)\.([A-Za-z_$][\w$]*)(?:\s*\(|\.[A-Za-z_$][\w$]*\s*\()",
                window,
            ):
                accessed_props.add(m_acc.group(1))
                non_opt_props.add(m_acc.group(1))
            for m_acc2 in re.finditer(r"\b(?:data|res|resp|user|result)\.([A-Za-z_$][\w$]*)", window):
                accessed_props.add(m_acc2.group(1))

            calls.append(
                FrontendCall(
                    file_id=idx.file_id,
                    line=lineno,
                    raw_url=raw_url,
                    norm_path=norm_p,
                    method=method,
                    has_body=bool(body_fields),
                    body_fields=body_fields,
                    query_params=q_params,
                    auth_header=auth_hdr,
                    credentials_mode=cred_mode,
                    response_type=resp_type,
                    accessed_props=accessed_props,
                    non_optional_props=non_opt_props,
                    is_refresh="refresh" in norm_p.lower(),
                    raw_segments=tuple(s for s in raw_url.split("/") if s),
                )
            )

    return calls, ts_interfaces, auth_env


def _analyze_fastapi_pydantic_contracts(
    routes: list[BackendRoute],
    models: dict[str, PydanticModelInfo],
    findings_by_file: dict[int, list[DetectedFinding]],
) -> None:
    """Phase 14.5: FastAPI <-> Pydantic internal endpoint contract checks (FPC002-FPC005)."""
    for rt in routes:
        if rt.framework != "FastAPI" or rt.fn_node is None:
            continue
        # FPC005: status_code=204 with response_model or non-None return
        if rt.status_code == 204:
            if rt.response_model is not None or any(
                isinstance(s, ast.Return)
                and s.value is not None
                and not (isinstance(s.value, ast.Constant) and s.value.value is None)
                for s in ast.walk(rt.fn_node)
            ):
                findings_by_file[rt.file_id].append(
                    DetectedFinding(
                        rule_id="FPC005",
                        title="FastAPI 204 endpoint returns body or declares response_model",
                        description="HTTP 204 No Content endpoints must not declare a response_model or return a response body.",
                        severity="high",
                        category="fastapi-pydantic",
                        line_start=rt.line,
                        line_end=rt.line,
                        column_number=1,
                        confidence=0.95,
                        detection_source="Static Analysis",
                        suggested_resolution="Remove the response_model / return body or use status_code=200.",
                    )
                )

        if rt.response_model and rt.response_model in models and not rt.response_is_list:
            m_info = models[rt.response_model]
            for sub in ast.walk(rt.fn_node):
                if not (isinstance(sub, ast.Return) and isinstance(sub.value, ast.Dict)):
                    continue
                ret_keys: dict[str, ast.AST] = {}
                for k, v in zip(sub.value.keys, sub.value.values):
                    if isinstance(k, ast.Constant) and isinstance(k.value, str):
                        ret_keys[k.value] = v
                if not ret_keys:
                    continue

                # FPC004: alias mismatch in returned dict when populate_by_name is False
                for fname, fspec in m_info.fields.items():
                    if fspec.alias and not m_info.populate_by_name and fname in ret_keys and fspec.alias not in ret_keys:
                        findings_by_file[rt.file_id].append(
                            DetectedFinding(
                                rule_id="FPC004",
                                title=f"Response dict uses '{fname}' instead of Pydantic alias '{fspec.alias}'",
                                description=f"Model '{m_info.name}' defines alias='{fspec.alias}' without populate_by_name=True.",
                                severity="medium",
                                category="fastapi-pydantic",
                                line_start=sub.lineno,
                                line_end=sub.lineno,
                                column_number=1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution=f"Use key '{fspec.alias}' or enable `populate_by_name=True` on '{m_info.name}'.",
                            )
                        )
                    elif fspec.required and fname not in ret_keys and (not fspec.alias or fspec.alias not in ret_keys):
                        # FPC002: returned dict missing required response_model field
                        findings_by_file[rt.file_id].append(
                            DetectedFinding(
                                rule_id="FPC002",
                                title=f"Returned dict missing required '{m_info.name}.{fname}' field",
                                description=f"Endpoint '{rt.norm_path}' returns a dict missing required field '{fname}' of response_model '{m_info.name}'.",
                                severity="high",
                                category="fastapi-pydantic",
                                line_start=sub.lineno,
                                line_end=sub.lineno,
                                column_number=1,
                                confidence=0.92,
                                detection_source="Static Analysis",
                                suggested_resolution=f"Include '{fname}' in the returned dict or make it optional on '{m_info.name}'.",
                            )
                        )
                    elif fname in ret_keys and not fspec.optional:
                        val_node = ret_keys[fname]
                        if isinstance(val_node, ast.Constant) and val_node.value is None:
                            # FPC003: None returned for non-optional field
                            findings_by_file[rt.file_id].append(
                                DetectedFinding(
                                    rule_id="FPC003",
                                    title=f"None returned for non-optional '{m_info.name}.{fname}'",
                                    description=f"Field '{fname}' on '{m_info.name}' is not Optional, but endpoint returns None.",
                                    severity="high",
                                    category="fastapi-pydantic",
                                    line_start=sub.lineno,
                                    line_end=sub.lineno,
                                    column_number=1,
                                    confidence=0.92,
                                    detection_source="Static Analysis",
                                    suggested_resolution=f"Return a valid '{fspec.type_name}' value or mark '{fname}' Optional.",
                                )
                            )


def _analyze_flask_sqlalchemy_lifecycle(
    indices: list[ModuleIndex], findings_by_file: dict[int, list[DetectedFinding]]
) -> None:
    """Phase 14.6: Flask <-> SQLAlchemy lifecycle checks (FSQL001-FSQL005)."""
    for idx in indices:
        if idx.language != "Python" or idx.parsed_tree is None:
            continue
        src = idx.source_code
        if "flask" not in src or "sqlalchemy" not in src:
            continue
        # Respect Flask-SQLAlchemy managed extension (`SQLAlchemy(...)`)
        if re.search(r"\bSQLAlchemy\s*\(", src):
            # Only check AsyncSession misuse in sync Flask routes (FSQL004)
            pass

        tree = idx.parsed_tree
        is_ext_managed = bool(re.search(r"\bSQLAlchemy\s*\(", src))

        # FSQL005: module-level Session() created at import time
        module_sessions: set[str] = set()
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
                fn_n = stmt.value.func.id if isinstance(stmt.value.func, ast.Name) else ""
                if fn_n in ("Session", "SessionLocal"):
                    for t in stmt.targets:
                        if isinstance(t, ast.Name):
                            module_sessions.add(t.id)
                            findings_by_file[idx.file_id].append(
                                DetectedFinding(
                                    rule_id="FSQL005",
                                    title=f"Module-level SQLAlchemy session '{t.id}' shared across Flask requests",
                                    description="Creating a global Session instance at module scope causes cross-request state corruption and thread-safety errors in Flask.",
                                    severity="high",
                                    category="flask-sqlalchemy",
                                    line_start=stmt.lineno,
                                    line_end=stmt.lineno,
                                    column_number=1,
                                    confidence=0.92,
                                    detection_source="Static Analysis",
                                    suggested_resolution="Create a scoped/per-request session or use Flask-SQLAlchemy's `db.session`.",
                                )
                            )

        has_teardown_close = False
        g_session_created_line: Optional[int] = None
        for stmt in tree.body:
            if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            dec_names = [
                d.func.attr
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                else d.attr
                for d in stmt.decorator_list
                if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute))
                or isinstance(d, ast.Attribute)
            ]
            sdump = ast.dump(stmt)
            if "before_request" in dec_names and ("Session" in sdump or "SessionLocal" in sdump) and "g." in (
                ast.unparse(stmt) if hasattr(ast, "unparse") else src
            ):
                g_session_created_line = stmt.lineno
            if any(dn in ("teardown_request", "teardown_appcontext") for dn in dec_names) and ".close(" in (
                ast.unparse(stmt) if hasattr(ast, "unparse") else src
            ):
                has_teardown_close = True

            # FSQL004: AsyncSession inside synchronous Flask route
            if isinstance(stmt, ast.FunctionDef) and any(dn in ("route", "get", "post", "put", "delete") for dn in dec_names):
                if "AsyncSession" in sdump or "async_sessionmaker" in sdump:
                    findings_by_file[idx.file_id].append(
                        DetectedFinding(
                            rule_id="FSQL004",
                            title=f"AsyncSession used inside synchronous Flask route '{stmt.name}'",
                            description="Synchronous Flask routes cannot await AsyncSession coroutines.",
                            severity="high",
                            category="flask-sqlalchemy",
                            line_start=stmt.lineno,
                            line_end=stmt.lineno,
                            column_number=1,
                            confidence=0.92,
                            detection_source="Static Analysis",
                            suggested_resolution="Use synchronous `Session` in sync Flask routes or convert to `async def` with Flask[async].",
                        )
                    )

            # FSQL001 / FSQL003 on manual sessions inside route handlers
            if not is_ext_managed and any(dn in ("route", "get", "post", "put", "delete") for dn in dec_names):
                closed = False
                mutated = False
                committed = False
                manual_s: set[str] = set()
                for sub in ast.walk(stmt):
                    if isinstance(sub, ast.Assign) and isinstance(sub.value, ast.Call):
                        fn_n = sub.value.func.id if isinstance(sub.value.func, ast.Name) else ""
                        if fn_n in ("Session", "SessionLocal"):
                            for t in sub.targets:
                                if isinstance(t, ast.Name):
                                    manual_s.add(t.id)
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and isinstance(sub.func.value, ast.Name):
                        if sub.func.value.id in manual_s:
                            if sub.func.attr == "close":
                                closed = True
                            elif closed and sub.func.attr in ("query", "execute", "commit", "add"):
                                findings_by_file[idx.file_id].append(
                                    DetectedFinding(
                                        rule_id="FSQL001",
                                        title=f"SQLAlchemy session '{sub.func.value.id}' used after close() in Flask route",
                                        description="Session operation occurs after `.close()` inside Flask route.",
                                        severity="high",
                                        category="flask-sqlalchemy",
                                        line_start=sub.lineno,
                                        line_end=sub.lineno,
                                        column_number=1,
                                        confidence=0.9,
                                        detection_source="Static Analysis",
                                        suggested_resolution="Perform all session queries/commits before closing.",
                                    )
                                )
                            if sub.func.attr in ("add", "delete"):
                                mutated = True
                            elif sub.func.attr in ("commit", "rollback"):
                                committed = True
                if manual_s and mutated and not committed:
                    findings_by_file[idx.file_id].append(
                        DetectedFinding(
                            rule_id="FSQL003",
                            title=f"Flask route '{stmt.name}' mutates manual session without commit/rollback",
                            description="Manual session mutation lacks `commit()` or `rollback()`.",
                            severity="medium",
                            category="flask-sqlalchemy",
                            line_start=stmt.lineno,
                            line_end=stmt.lineno,
                            column_number=1,
                            confidence=0.88,
                            detection_source="Static Analysis",
                            suggested_resolution="Call `session.commit()` on success and `session.rollback()` on failure.",
                        )
                    )

        # FSQL002: before_request stores manual session on g without teardown_request/appcontext close
        if g_session_created_line is not None and not has_teardown_close and not is_ext_managed:
            findings_by_file[idx.file_id].append(
                DetectedFinding(
                    rule_id="FSQL002",
                    title="Flask before_request creates manual session on 'g' without teardown close()",
                    description="Manual SQLAlchemy session stored on `flask.g` requires a `@app.teardown_appcontext` or `@app.teardown_request` handler to call `.close()`.",
                    severity="high",
                    category="flask-sqlalchemy",
                    line_start=g_session_created_line,
                    line_end=g_session_created_line,
                    column_number=1,
                    confidence=0.92,
                    detection_source="Static Analysis",
                    suggested_resolution="Add `@app.teardown_appcontext` that closes `g.db`.",
                )
            )


def analyze_fullstack_integration(
    indices: list[ModuleIndex],
    target_file_ids: Optional[set[int]] = None,
) -> dict[int, list[DetectedFinding]]:
    """Run Phase 14 cross-framework & full-stack integration analysis across indexed modules."""
    findings_by_file: dict[int, list[DetectedFinding]] = {}

    def _emit(fid: int, finding: DetectedFinding) -> None:
        if target_file_ids is not None and fid not in target_file_ids:
            return
        findings_by_file.setdefault(fid, []).append(finding)

    models = _extract_pydantic_models(indices)
    routes, _auth_deps, route_findings = _extract_backend_routes(indices, models)
    for rf in route_findings:
        # Find route file_id by matching line? Already attached to BackendRoute during extraction? Let's re-emit via file_id in _extract_backend_routes?
        # Note: API003 findings were created without file_id wrapper; let's attach via matching route
        for rt in routes:
            if rt.line == rf.line_start and rt.norm_path in rf.title:
                _emit(rt.file_id, rf)
                break

    internal_findings: dict[int, list[DetectedFinding]] = {idx.file_id: [] for idx in indices}
    _analyze_fastapi_pydantic_contracts(routes, models, internal_findings)
    _analyze_flask_sqlalchemy_lifecycle(indices, internal_findings)
    for fid, items in internal_findings.items():
        for item in items:
            _emit(fid, item)

    calls, ts_interfaces, auth_env = _extract_frontend_info(indices)
    if not routes or not calls:
        return findings_by_file

    by_path: dict[str, list[BackendRoute]] = {}
    for rt in routes:
        by_path.setdefault(rt.norm_path, []).append(rt)
    has_django_routes = any(rt.framework == "Django" for rt in routes)
    has_non_django_routes = any(rt.framework != "Django" for rt in routes)

    for call in calls:
        # API004: GET/HEAD with request body
        if call.method in ("GET", "HEAD") and call.has_body:
            _emit(
                call.file_id,
                DetectedFinding(
                    rule_id="API004",
                    title=f"HTTP {call.method} request to '{call.raw_url}' includes a body",
                    description=f"{call.method} requests should not send a request body.",
                    severity="medium",
                    category="api-contract",
                    line_start=call.line,
                    line_end=call.line,
                    column_number=1,
                    confidence=0.92,
                    detection_source="Static Analysis",
                    suggested_resolution="Use query parameters for GET or change the HTTP method to POST/PUT/PATCH.",
                ),
            )

        # API009: uninterpolated literal `{param}` in frontend URL
        if re.search(r"(?<!\$)\{[A-Za-z_]\w*\}", call.raw_url):
            _emit(
                call.file_id,
                DetectedFinding(
                    rule_id="API009",
                    title=f"Uninterpolated path placeholder in '{call.raw_url}'",
                    description="Frontend URL contains literal `{param}` braces instead of template interpolation `${...}`.",
                    severity="high",
                    category="api-contract",
                    line_start=call.line,
                    line_end=call.line,
                    column_number=1,
                    confidence=0.95,
                    detection_source="Static Analysis",
                    suggested_resolution="Use backtick template interpolation `${param}`.",
                ),
            )

        matched_path = by_path.get(call.norm_path, [])
        if not matched_path:
            # Check Django <int:...> converter mismatch when a literal non-int segment prevented exact path match
            if has_django_routes:
                call_segs = [s for s in call.norm_path.split("/") if s]
                conv_mismatch = False
                for drt in routes:
                    if drt.framework != "Django" or not drt.django_converters:
                        continue
                    r_segs = [s for s in drt.norm_path.split("/") if s]
                    if len(r_segs) != len(call_segs):
                        continue
                    if all(rs == "{param}" or rs == cs for rs, cs in zip(r_segs, call_segs)):
                        for conv_type, conv_name in drt.django_converters:
                            if conv_type == "int":
                                for rs, cs in zip(r_segs, call_segs):
                                    if rs == "{param}" and "$" not in cs and not cs.isdigit():
                                        conv_mismatch = True
                                        _emit(
                                            call.file_id,
                                            DetectedFinding(
                                                rule_id="DREACT003",
                                                title=f"Non-integer parameter '{cs}' passed to Django <int:{conv_name}>",
                                                description=f"Django URL expects an integer for '{conv_name}', but React passes '{cs}'.",
                                                severity="high",
                                                category="django-react",
                                                line_start=call.line,
                                                line_end=call.line,
                                                column_number=1,
                                                confidence=0.92,
                                                detection_source="Static Analysis",
                                                suggested_resolution=f"Pass a numeric value for '{conv_name}'.",
                                            ),
                                        )
                if conv_mismatch:
                    continue

            call_segs = [s for s in call.norm_path.split("/") if s]
            if call_segs:
                param_matched: list[BackendRoute] = []
                for rt in routes:
                    if "{param}" not in rt.norm_path:
                        continue
                    r_segs = [s for s in rt.norm_path.split("/") if s]
                    if len(r_segs) == len(call_segs) and all(rs == "{param}" or rs == cs for rs, cs in zip(r_segs, call_segs)):
                        param_matched.append(rt)
                if param_matched:
                    matched_path = param_matched

        if not matched_path:
            # Check prefix mismatch (API005)
            prefix_match = next(
                (rt for rt in routes if rt.norm_path.endswith(call.norm_path) and rt.norm_path != call.norm_path),
                None,
            )
            if prefix_match is not None:
                _emit(
                    call.file_id,
                    DetectedFinding(
                        rule_id="API005",
                        title=f"Route prefix mismatch for '{call.raw_url}'",
                        description=f"Frontend calls '{call.norm_path}', while backend mounts '{prefix_match.norm_path}'.",
                        severity="high",
                        category="api-contract",
                        line_start=call.line,
                        line_end=call.line,
                        column_number=1,
                        confidence=0.88,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Update the frontend URL or baseURL to match '{prefix_match.norm_path}'.",
                    ),
                )
            else:
                if call.is_refresh:
                    _emit(
                        call.file_id,
                        DetectedFinding(
                            rule_id="AUTH005",
                            title=f"Auth refresh endpoint '{call.raw_url}' missing on backend",
                            description="Frontend auth refresh flow calls a refresh endpoint not defined on the backend.",
                            severity="high",
                            category="auth-integration",
                            line_start=call.line,
                            line_end=call.line,
                            column_number=1,
                            confidence=0.9,
                            detection_source="Static Analysis",
                            suggested_resolution="Ensure the backend exposes the auth refresh route.",
                        ),
                    )
                else:
                    rid = "DREACT001" if (has_django_routes and not has_non_django_routes) else "API001"
                    _emit(
                        call.file_id,
                        DetectedFinding(
                            rule_id=rid,
                            title=f"Frontend endpoint '{call.raw_url}' has no matching backend route",
                            description=f"No backend route matches '{call.norm_path}'.",
                            severity="high",
                            category="api-contract",
                            line_start=call.line,
                            line_end=call.line,
                            column_number=1,
                            confidence=0.85,
                            detection_source="Static Analysis",
                            suggested_resolution="Verify the endpoint path or implement the backend route.",
                        ),
                    )
            continue

        rt = next((r for r in matched_path if r.method == call.method), None)
        if rt is None:
            expected_methods = ", ".join(sorted({r.method for r in matched_path}))
            rid = "DREACT002" if matched_path[0].framework == "Django" else "API002"
            _emit(
                call.file_id,
                DetectedFinding(
                    rule_id=rid,
                    title=f"HTTP method mismatch for '{call.norm_path}'",
                    description=f"Frontend sends {call.method}, but backend registers {expected_methods}.",
                    severity="high",
                    category="api-contract",
                    line_start=call.line,
                    line_end=call.line,
                    column_number=1,
                    confidence=0.95,
                    detection_source="Static Analysis",
                    suggested_resolution=f"Use {expected_methods} to match the backend route.",
                ),
            )
            continue

        # Django converter & payload & JsonResponse checks (DREACT003-DREACT005)
        if rt.framework == "Django":
            if rt.django_converters:
                raw_segs = [s for s in call.norm_path.split("/") if s]
                orig_segs = [s for s in call.raw_segments]
                for conv_type, conv_name in rt.django_converters:
                    if conv_type == "int":
                        for ns, os in zip(raw_segs, orig_segs):
                            if ns == "{param}" and "$" not in os and not os.isdigit():
                                _emit(
                                    call.file_id,
                                    DetectedFinding(
                                        rule_id="DREACT003",
                                        title=f"Non-integer parameter '{os}' passed to Django <int:{conv_name}>",
                                        description=f"Django URL expects an integer for '{conv_name}', but React passes '{os}'.",
                                        severity="high",
                                        category="django-react",
                                        line_start=call.line,
                                        line_end=call.line,
                                        column_number=1,
                                        confidence=0.92,
                                        detection_source="Static Analysis",
                                        suggested_resolution=f"Pass a numeric value for '{conv_name}'.",
                                    ),
                                )
            if rt.django_post_fields and call.body_fields:
                missing_dp = rt.django_post_fields - set(call.body_fields.keys())
                if missing_dp:
                    _emit(
                        call.file_id,
                        DetectedFinding(
                            rule_id="DREACT004",
                            title=f"Frontend payload missing Django field(s): {', '.join(sorted(missing_dp))}",
                            description=f"Django view reads {', '.join(sorted(missing_dp))} from request.POST, which is absent from the frontend payload.",
                            severity="high",
                            category="django-react",
                            line_start=call.line,
                            line_end=call.line,
                            column_number=1,
                            confidence=0.9,
                            detection_source="Static Analysis",
                            suggested_resolution="Include the expected field(s) in the request payload.",
                        ),
                    )
            if rt.json_keys and call.response_type and call.response_type in ts_interfaces:
                ts_fields = ts_interfaces[call.response_type]
                missing_jk = set(ts_fields.keys()) - rt.json_keys
                if missing_jk:
                    _emit(
                        call.file_id,
                        DetectedFinding(
                            rule_id="DREACT005",
                            title=f"TypeScript '{call.response_type}' expects key(s) absent from Django JsonResponse",
                            description=f"Frontend interface '{call.response_type}' expects {', '.join(sorted(missing_jk))}, not returned by JsonResponse.",
                            severity="medium",
                            category="django-react",
                            line_start=call.line,
                            line_end=call.line,
                            column_number=1,
                            confidence=0.88,
                            detection_source="Static Analysis",
                            suggested_resolution="Align Django JsonResponse keys with the TypeScript interface.",
                        ),
                    )

        # API006: Missing required backend query parameter
        if rt.required_query and call.query_params is not None and (call.query_params or "?" in call.raw_url or rt.required_query):
            # Only flag when frontend explicitly passed a query/params object OR route requires query params not in URL
            if rt.required_query - call.query_params and ("params" in call.query_params or call.query_params or rt.method == "GET"):
                missing_q = sorted(rt.required_query - call.query_params)
                if missing_q:
                    _emit(
                        call.file_id,
                        DetectedFinding(
                            rule_id="API006",
                            title=f"Missing required query parameter(s) '{', '.join(missing_q)}' for '{rt.norm_path}'",
                            description=f"Backend route '{rt.norm_path}' requires query parameter(s): {', '.join(missing_q)}.",
                            severity="high",
                            category="api-contract",
                            line_start=call.line,
                            line_end=call.line,
                            column_number=1,
                            confidence=0.88,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Pass required query parameter(s) ({', '.join(missing_q)}).",
                        ),
                    )

        # API007, API008, API010, FPC001: Request body model vs frontend static payload
        if rt.body_model and rt.body_model in models and call.body_fields:
            bmod = models[rt.body_model]
            expected_keys = {f.alias or f.name for f in bmod.fields.values()}
            for fname, fspec in bmod.fields.items():
                exp_k = fspec.alias or fname
                if fspec.required and exp_k not in call.body_fields and (not bmod.populate_by_name or fname not in call.body_fields):
                    _emit(
                        call.file_id,
                        DetectedFinding(
                            rule_id="API007",
                            title=f"Missing required request body field '{exp_k}' for '{bmod.name}'",
                            description=f"Backend model '{bmod.name}' requires '{exp_k}', omitted from frontend payload.",
                            severity="high",
                            category="api-contract",
                            line_start=call.line,
                            line_end=call.line,
                            column_number=1,
                            confidence=0.92,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Include '{exp_k}' in the request payload.",
                        ),
                    )
                elif exp_k in call.body_fields:
                    js_t = call.body_fields[exp_k]
                    if not _types_compatible(fspec.type_name, js_t):
                        _emit(
                            call.file_id,
                            DetectedFinding(
                                rule_id="API010",
                                title=f"Request field '{exp_k}' type mismatch ({js_t} vs {fspec.type_name})",
                                description=f"Frontend sends '{js_t}' for '{exp_k}', while '{bmod.name}.{fname}' expects '{fspec.type_name}'.",
                                severity="medium",
                                category="api-contract",
                                line_start=call.line,
                                line_end=call.line,
                                column_number=1,
                                confidence=0.88,
                                detection_source="Static Analysis",
                                suggested_resolution=f"Send a '{fspec.type_name}' value for '{exp_k}'.",
                            ),
                        )

            unknown_sent = set(call.body_fields.keys()) - expected_keys
            if bmod.populate_by_name:
                unknown_sent -= set(bmod.fields.keys())
            if unknown_sent and (bmod.extra_forbid or len(unknown_sent) == len(call.body_fields)):
                _emit(
                    call.file_id,
                    DetectedFinding(
                        rule_id="API008",
                        title=f"Unknown request field(s) '{', '.join(sorted(unknown_sent))}' for '{bmod.name}'",
                        description=f"Frontend sends field(s) not declared on '{bmod.name}'.",
                        severity="medium",
                        category="api-contract",
                        line_start=call.line,
                        line_end=call.line,
                        column_number=1,
                        confidence=0.88,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Align payload keys with '{bmod.name}' fields.",
                    ),
                )

            # FPC001: FastAPI/Pydantic endpoint mismatch when extra=forbid or required field missing
            if rt.framework == "FastAPI" and (
                any(f.required and (f.alias or n) not in call.body_fields for n, f in bmod.fields.items())
            ):
                _emit(
                    call.file_id,
                    DetectedFinding(
                        rule_id="FPC001",
                        title=f"FastAPI/Pydantic request contract mismatch with '{bmod.name}'",
                        description=f"Frontend payload does not satisfy FastAPI endpoint '{rt.norm_path}' model '{bmod.name}'.",
                        severity="high",
                        category="fastapi-pydantic",
                        line_start=call.line,
                        line_end=call.line,
                        column_number=1,
                        confidence=0.9,
                        detection_source="Static Analysis",
                        suggested_resolution=f"Update payload to match '{bmod.name}'.",
                    ),
                )

        # API011-API015: Response model vs TypeScript interface / property access
        if rt.response_model and rt.response_model in models:
            rmod = models[rt.response_model]
            valid_resp_keys = {f.alias or f.name for f in rmod.fields.values()}
            if rmod.populate_by_name:
                valid_resp_keys |= set(rmod.fields.keys())

            # API013: list response accessed via .items / .data envelope
            if rt.response_is_list and ({"items", "results"} & call.accessed_props):
                _emit(
                    call.file_id,
                    DetectedFinding(
                        rule_id="API013",
                        title=f"Envelope property accessed on list response from '{rt.norm_path}'",
                        description=f"Backend returns a raw list (`list[{rmod.name}]`), not an object envelope.",
                        severity="medium",
                        category="api-contract",
                        line_start=call.line,
                        line_end=call.line,
                        column_number=1,
                        confidence=0.88,
                        detection_source="Static Analysis",
                        suggested_resolution="Consume the response array directly instead of `.items` / `.results`.",
                    ),
                )

            # API015: Pydantic alias vs Python field name accessed in frontend
            for fname, fspec in rmod.fields.items():
                if fspec.alias and not rmod.populate_by_name and fname in call.accessed_props and fspec.alias not in call.accessed_props:
                    _emit(
                        call.file_id,
                        DetectedFinding(
                            rule_id="API015",
                            title=f"Frontend accesses '{fname}' instead of serialized alias '{fspec.alias}'",
                            description=f"Response model '{rmod.name}' serializes '{fname}' as '{fspec.alias}'.",
                            severity="medium",
                            category="api-contract",
                            line_start=call.line,
                            line_end=call.line,
                            column_number=1,
                            confidence=0.9,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Read `response.{fspec.alias}` instead of `response.{fname}`.",
                        ),
                    )

            # API014: Optional response field dereferenced without optional chaining
            for fname, fspec in rmod.fields.items():
                key_n = fspec.alias or fname
                if fspec.optional and key_n in call.non_optional_props:
                    _emit(
                        call.file_id,
                        DetectedFinding(
                            rule_id="API014",
                            title=f"Optional response field '{key_n}' dereferenced without null check",
                            description=f"'{rmod.name}.{fname}' is Optional/nullable, but frontend calls a method on it directly.",
                            severity="medium",
                            category="api-contract",
                            line_start=call.line,
                            line_end=call.line,
                            column_number=1,
                            confidence=0.88,
                            detection_source="Static Analysis",
                            suggested_resolution=f"Use optional chaining (`?.`) or guard '{key_n}' before calling methods.",
                        ),
                    )

            if call.response_type and call.response_type in ts_interfaces:
                ts_fields = ts_interfaces[call.response_type]
                for ts_fname, (ts_t, _ts_opt) in ts_fields.items():
                    if ts_fname not in valid_resp_keys:
                        _emit(
                            call.file_id,
                            DetectedFinding(
                                rule_id="API011",
                                title=f"Frontend '{call.response_type}.{ts_fname}' absent from '{rmod.name}'",
                                description=f"TypeScript interface '{call.response_type}' declares '{ts_fname}', which is not in backend '{rmod.name}'.",
                                severity="high",
                                category="api-contract",
                                line_start=call.line,
                                line_end=call.line,
                                column_number=1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution=f"Add '{ts_fname}' to '{rmod.name}' or remove it from '{call.response_type}'.",
                            ),
                        )
                    else:
                        fspec = next(
                            (fs for fn, fs in rmod.fields.items() if (fs.alias or fn) == ts_fname or fn == ts_fname),
                            None,
                        )
                        if fspec is not None and not _types_compatible(fspec.type_name, ts_t):
                            _emit(
                                call.file_id,
                                DetectedFinding(
                                    rule_id="API012",
                                    title=f"Response field '{ts_fname}' type mismatch ({ts_t} vs {fspec.type_name})",
                                    description=f"'{call.response_type}.{ts_fname}' is '{ts_t}', while '{rmod.name}.{fspec.name}' is '{fspec.type_name}'.",
                                    severity="medium",
                                    category="api-contract",
                                    line_start=call.line,
                                    line_end=call.line,
                                    column_number=1,
                                    confidence=0.9,
                                    detection_source="Static Analysis",
                                    suggested_resolution=f"Align '{call.response_type}.{ts_fname}' with '{fspec.type_name}'.",
                                ),
                            )

        # AUTH001-AUTH005: Authentication contract checks
        if rt.auth_required:
            if rt.auth_scheme == "cookie" and call.credentials_mode == "omit":
                _emit(
                    call.file_id,
                    DetectedFinding(
                        rule_id="AUTH003",
                        title="Cookie-authenticated route called with credentials: 'omit'",
                        description=f"Backend '{rt.norm_path}' relies on cookie auth, but frontend explicitly omits credentials.",
                        severity="high",
                        category="auth-integration",
                        line_start=call.line,
                        line_end=call.line,
                        column_number=1,
                        confidence=0.92,
                        detection_source="Static Analysis",
                        suggested_resolution="Set `credentials: 'include'` (or `'same-origin'`).",
                    ),
                )
                continue
            has_proj_auth = bool(
                auth_env["has_auth_interceptor"]
                or auth_env["credentials_mode"] == "include"
                or call.auth_header is not None
                or call.credentials_mode == "include"
            )
            if not has_proj_auth:
                _emit(
                    call.file_id,
                    DetectedFinding(
                        rule_id="AUTH001",
                        title=f"Protected route '{rt.norm_path}' called without identifiable auth mechanism",
                        description="Backend route requires authentication, and neither the call nor shared API interceptors/cookies supply credentials.",
                        severity="high",
                        category="auth-integration",
                        line_start=call.line,
                        line_end=call.line,
                        column_number=1,
                        confidence=0.88,
                        detection_source="Static Analysis",
                        suggested_resolution="Attach an Authorization header, configure an auth interceptor, or enable `credentials: 'include'`.",
                    ),
                )
            elif call.auth_header is not None:
                hdr_l = call.auth_header.lower()
                if rt.auth_scheme == "bearer":
                    if "basic " in hdr_l or "token " in hdr_l:
                        _emit(
                            call.file_id,
                            DetectedFinding(
                                rule_id="AUTH004",
                                title="Incorrect Authorization scheme for Bearer backend",
                                description=f"Backend '{rt.norm_path}' expects Bearer authentication, but frontend sends a different scheme.",
                                severity="high",
                                category="auth-integration",
                                line_start=call.line,
                                line_end=call.line,
                                column_number=1,
                                confidence=0.92,
                                detection_source="Static Analysis",
                                suggested_resolution="Use `Authorization: Bearer <token>`.",
                            ),
                        )
                    elif "bearer" not in hdr_l:
                        _emit(
                            call.file_id,
                            DetectedFinding(
                                rule_id="AUTH002",
                                title="Authorization header missing 'Bearer ' prefix",
                                description=f"Backend '{rt.norm_path}' uses Bearer token auth, but frontend Authorization header omits 'Bearer '.",
                                severity="high",
                                category="auth-integration",
                                line_start=call.line,
                                line_end=call.line,
                                column_number=1,
                                confidence=0.9,
                                detection_source="Static Analysis",
                                suggested_resolution="Format header as `` `Bearer ${token}` ``.",
                            ),
                        )
        elif call.is_refresh and not matched_path:
            _emit(
                call.file_id,
                DetectedFinding(
                    rule_id="AUTH005",
                    title=f"Auth refresh call '{call.raw_url}' has no matching backend endpoint",
                    description="Frontend auth refresh flow targets a missing backend route.",
                    severity="high",
                    category="auth-integration",
                    line_start=call.line,
                    line_end=call.line,
                    column_number=1,
                    confidence=0.9,
                    detection_source="Static Analysis",
                    suggested_resolution="Align the refresh URL with the backend auth router.",
                ),
            )

    return findings_by_file

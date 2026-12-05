"""Phase 17.1: JS/TS arrow function & class method semantic analysis tests."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.runtime_analysis_service import iter_js_function_blocks
from app.services.static_analysis_service import StaticAnalysisService
from app.services.symbol_index_service import ModuleIndex, SymbolIndexService


def _make_pf(fid: int, path: str, lang: str = "TypeScript") -> ProjectFile:
    return ProjectFile(
        id=fid,
        project_id=1,
        relative_path=path,
        language=lang,
        size_bytes=256,
        status="active",
    )


def _run_js_ts_project(files: list[tuple[str, str, str]]) -> dict[str, list[str]]:
    indexer = SymbolIndexService()
    graph = ProjectGraphService(symbol_index=indexer)
    pfs = [_make_pf(i + 1, p, lang) for i, (p, lang, _) in enumerate(files)]
    srcs = {pf.id: files[i][2] for i, pf in enumerate(pfs)}
    cache: dict[int, ModuleIndex] = {}
    findings_map, _ = graph.analyze_dependencies(
        pfs, srcs, is_full_project=True, precomputed_indices=cache
    )
    static_svc = StaticAnalysisService()
    out: dict[str, list[str]] = {}
    for pf in pfs:
        f_list, _ = static_svc.analyze_file(pf.language, srcs[pf.id])
        rules = [f.rule_id for f in f_list]
        rules.extend(f.rule_id for f in findings_map.get(pf.id, []))
        out[pf.relative_path] = rules
    return out


def test_iter_js_function_blocks_extracts_arrows_and_class_methods() -> None:
    src = (
        "const add = (a, b) => {\n"
        "  return a + b;\n"
        "};\n"
        "class UserService {\n"
        "  constructor(db) {\n"
        "    this.db = db;\n"
        "  }\n"
        "  async loadUser(id) {\n"
        "    return await this.db.find(id);\n"
        "  }\n"
        "}\n"
    )
    blocks = iter_js_function_blocks(src)
    names = [b[0] for b in blocks]
    assert "add" in names
    assert "constructor" in names
    assert "loadUser" in names


def test_phase17_js_ts_positive_cases() -> None:
    # 1. Arrow function missing return on one branch (W020)
    res_w020 = _run_js_ts_project([
        (
            "src/calc.ts",
            "TypeScript",
            "export const computeScore = (flag: boolean): number => {\n"
            "  if (flag) {\n"
            "    return 10;\n"
            "  }\n"
            "  const x = 5;\n"
            "};\n",
        ),
    ])
    assert "TS-W020" in res_w020["src/calc.ts"]

    # 2. Class method missing return on one branch (W020)
    res_cls = _run_js_ts_project([
        (
            "src/svc.ts",
            "TypeScript",
            "export class AuthSvc {\n"
            "  verify(token: string) {\n"
            "    if (token) {\n"
            "      return true;\n"
            "    }\n"
            "    const fallback = false;\n"
            "  }\n"
            "}\n",
        ),
    ])
    assert "TS-W020" in res_cls["src/svc.ts"]

    # 3. Cross-file arrow function nullable return dereferenced without guard (TS-DF004)
    res_df = _run_js_ts_project([
        (
            "src/repo.ts",
            "TypeScript",
            "export const findUser = (id: string) => {\n"
            "  if (!id) {\n"
            "    return null;\n"
            "  }\n"
            "  return { name: id };\n"
            "};\n",
        ),
        (
            "src/handler.ts",
            "TypeScript",
            "import { findUser } from './repo';\n"
            "export const handle = (id: string) => {\n"
            "  const u = findUser(id);\n"
            "  return u.name;\n"
            "};\n",
        ),
    ])
    assert "TS-DF004" in res_df["src/handler.ts"]


def test_phase17_js_ts_negative_cases() -> None:
    # 1. Class constructor should NOT trigger W020
    res_ctor = _run_js_ts_project([
        (
            "src/repo.ts",
            "TypeScript",
            "export class Repo {\n"
            "  private url: string;\n"
            "  constructor(url: string) {\n"
            "    if (!url) {\n"
            "      throw new Error('missing');\n"
            "    }\n"
            "    this.url = url;\n"
            "  }\n"
            "}\n",
        ),
    ])
    assert "TS-W020" not in res_ctor["src/repo.ts"]

    # 2. Arrow function returning in all branches should NOT trigger W020
    res_ok_arrow = _run_js_ts_project([
        (
            "src/ok.ts",
            "TypeScript",
            "export const pick = (ok: boolean): string => {\n"
            "  if (ok) {\n"
            "    return 'yes';\n"
            "  }\n"
            "  return 'no';\n"
            "};\n",
        ),
    ])
    assert "TS-W020" not in res_ok_arrow["src/ok.ts"]

    # 3. Cross-file arrow function with sanitized input should NOT trigger taint
    res_clean = _run_js_ts_project([
        (
            "src/fmt.ts",
            "TypeScript",
            "export const formatId = (n: number): string => {\n"
            "  return String(n);\n"
            "};\n",
        ),
        (
            "src/ctrl.ts",
            "TypeScript",
            "import { formatId } from './fmt';\n"
            "export const getLabel = (req: any): string => {\n"
            "  const id = parseInt(req.query.id, 10);\n"
            "  return formatId(id);\n"
            "};\n",
        ),
    ])
    assert not any(r.startswith("TAINT") for r in res_clean["src/ctrl.ts"])

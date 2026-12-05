"""Phase 17.2 & 17.3 & 17.6: Python match/case, alias propagation, nested async, class methods & multi-hop re-exports."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService
from app.services.symbol_index_service import ModuleIndex, SymbolIndexService


def _make_pf(fid: int, path: str) -> ProjectFile:
    return ProjectFile(
        id=fid,
        project_id=1,
        relative_path=path,
        language="Python",
        size_bytes=256,
        status="active",
    )


def _run_py_project(files: list[tuple[str, str]]) -> dict[str, list[str]]:
    indexer = SymbolIndexService()
    graph = ProjectGraphService(symbol_index=indexer)
    pfs = [_make_pf(i + 1, p) for i, (p, _) in enumerate(files)]
    srcs = {pf.id: files[i][1] for i, pf in enumerate(pfs)}
    cache: dict[int, ModuleIndex] = {}
    findings_map, _ = graph.analyze_dependencies(
        pfs, srcs, is_full_project=True, precomputed_indices=cache
    )
    static_svc = StaticAnalysisService()
    out: dict[str, list[str]] = {}
    for pf in pfs:
        f_list, _ = static_svc.analyze_file("Python", srcs[pf.id])
        rules = [f.rule_id for f in f_list]
        rules.extend(f.rule_id for f in findings_map.get(pf.id, []))
        out[pf.relative_path] = rules
    return out


def test_phase17_python_positive_cases() -> None:
    # 1. Nested blocking call inside async def (ASYNC005)
    res_async = _run_py_project([
        (
            "app/worker.py",
            "import time\n"
            "async def poll(flag: bool) -> None:\n"
            "    if flag:\n"
            "        time.sleep(1)\n",
        ),
    ])
    assert "ASYNC005" in res_async["app/worker.py"]

    # 2. Local variable alias constant propagation -> PY024
    res_alias = _run_py_project([
        (
            "app/alias_bug.py",
            "def f() -> int:\n"
            "    a = None\n"
            "    b = a\n"
            "    if b is not None:\n"
            "        return 1\n"
            "    return 0\n",
        ),
    ])
    assert "PY024" in res_alias["app/alias_bug.py"]

    # 3. Non-exhaustive match/case without fallback still flags W020
    res_match_bug = _run_py_project([
        (
            "app/matcher.py",
            "def classify(x: int) -> str:\n"
            "    match x:\n"
            "        case 1:\n"
            "            return 'one'\n"
            "        case 2:\n"
            "            y = 'two'\n",
        ),
    ])
    assert "PY018" in res_match_bug["app/matcher.py"]

    # 4. Cross-file class method interprocedural data-flow (DF001 / DF003)
    res_cls_df = _run_py_project([
        (
            "app/db.py",
            "class Repo:\n"
            "    def find_name(self, uid: int):\n"
            "        if uid <= 0:\n"
            "            return None\n"
            "        return 'alice'\n",
        ),
        (
            "app/api.py",
            "from app.db import Repo\n"
            "def endpoint(uid: int) -> str:\n"
            "    repo = Repo()\n"
            "    name = repo.find_name(uid)\n"
            "    return name.upper()\n",
        ),
    ])
    assert "DF001" in res_cls_df["app/api.py"]

    # 5. Multi-hop re-export chain (a -> b -> c)
    res_reexport = _run_py_project([
        (
            "pkg/core.py",
            "def find_user(uid: int):\n"
            "    if uid <= 0:\n"
            "        return None\n"
            "    return 'alice'\n",
        ),
        (
            "pkg/mid.py",
            "from pkg.core import find_user\n",
        ),
        (
            "pkg/entry.py",
            "from pkg.mid import find_user\n"
            "def view(uid: int) -> str:\n"
            "    u = find_user(uid)\n"
            "    return u.upper()\n",
        ),
    ])
    assert "DF001" in res_reexport["pkg/entry.py"]


def test_phase17_python_negative_cases() -> None:
    # 1. Exhaustive match/case with wildcard returning in all arms should NOT flag W020 or UNDEF001
    res_match_ok = _run_py_project([
        (
            "app/match_ok.py",
            "def classify(x: int) -> str:\n"
            "    match x:\n"
            "        case 1:\n"
            "            label = 'one'\n"
            "            return label\n"
            "        case _:\n"
            "            label = 'other'\n"
            "            return label\n",
        ),
    ])
    assert "W020" not in res_match_ok["app/match_ok.py"]
    assert "UNDEF001" not in res_match_ok["app/match_ok.py"]

    # 2. Match/case assigning variable in all arms including wildcard
    res_assign_ok = _run_py_project([
        (
            "app/assign_ok.py",
            "def pick(x: int) -> str:\n"
            "    match x:\n"
            "        case 1:\n"
            "            out = 'a'\n"
            "        case _:\n"
            "            out = 'b'\n"
            "    return out\n",
        ),
    ])
    assert "UNDEF001" not in res_assign_ok["app/assign_ok.py"]

    # 3. Non-blocking asyncio.sleep inside nested if in async def should NOT flag ASYNC004
    res_async_ok = _run_py_project([
        (
            "app/async_ok.py",
            "import asyncio\n"
            "async def poll(flag: bool) -> None:\n"
            "    if flag:\n"
            "        await asyncio.sleep(0.1)\n",
        ),
    ])
    assert "ASYNC005" not in res_async_ok["app/async_ok.py"]

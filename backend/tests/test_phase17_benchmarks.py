"""Phase 17.8 & 17.10: Phase 17 accuracy benchmark & 100/250/500/1000-file performance scaling suite."""

import statistics
import time
import tracemalloc
from typing import Any

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService
from app.services.symbol_index_service import ModuleIndex, SymbolIndexService
from tests.test_detection_benchmarks import _compute_metrics_dict


def _make_pf(fid: int, path: str, lang: str, size_bytes: int = 256) -> ProjectFile:
    return ProjectFile(
        id=fid,
        project_id=1,
        relative_path=path,
        language=lang,
        size_bytes=size_bytes,
        status="active",
    )


_PHASE17_CASES: list[tuple[str, list[tuple[str, str, str]], dict[str, list[str]]]] = [
    (
        "p17_js_arrow_w020",
        [
            (
                "src/calc.ts",
                "TypeScript",
                "export const calc = (flag: boolean): number => {\n"
                "  if (flag) { return 1; }\n"
                "  const n = 2;\n"
                "};\n",
            )
        ],
        {"src/calc.ts": ["TS-W020"]},
    ),
    (
        "p17_js_ctor_clean",
        [
            (
                "src/repo.ts",
                "TypeScript",
                "export class Repo {\n"
                "  constructor(x: string) {\n"
                "    if (!x) { throw new Error('x'); }\n"
                "  }\n"
                "}\n",
            )
        ],
        {"src/repo.ts": []},
    ),
    (
        "p17_py_nested_async",
        [
            (
                "app/worker.py",
                "Python",
                "import time\n"
                "async def poll(flag: bool) -> None:\n"
                "    if flag:\n"
                "        time.sleep(1)\n",
            )
        ],
        {"app/worker.py": ["ASYNC005"]},
    ),
    (
        "p17_py_match_ok",
        [
            (
                "app/match_ok.py",
                "Python",
                "def classify(x: int) -> str:\n"
                "    match x:\n"
                "        case 1:\n"
                "            return 'one'\n"
                "        case _:\n"
                "            return 'other'\n",
            )
        ],
        {"app/match_ok.py": []},
    ),
    (
        "p17_py_alias_none",
        [
            (
                "app/alias.py",
                "Python",
                "def f() -> int:\n"
                "    a = None\n"
                "    b = a\n"
                "    if b is not None:\n"
                "        return 1\n"
                "    return 0\n",
            )
        ],
        {"app/alias.py": ["PY024"]},
    ),
    (
        "p17_py_class_method_df",
        [
            (
                "app/db.py",
                "Python",
                "class Repo:\n"
                "    def find_name(self, uid: int):\n"
                "        if uid <= 0:\n"
                "            return None\n"
                "        return 'alice'\n",
            ),
            (
                "app/api.py",
                "Python",
                "from app.db import Repo\n"
                "def endpoint(uid: int) -> str:\n"
                "    r = Repo()\n"
                "    name = r.find_name(uid)\n"
                "    return name.upper()\n",
            ),
        ],
        {"app/api.py": ["DF001"]},
    ),
    (
        "p17_django_006_cross_file",
        [
            (
                "shop/views.py",
                "Python",
                "from django.http import HttpResponse\n"
                "def detail(request):\n"
                "    return HttpResponse('ok')\n",
            ),
            (
                "shop/urls.py",
                "Python",
                "from django.urls import path\n"
                "from shop.views import detail\n"
                "urlpatterns = [path('items/<int:pk>/', detail)]\n",
            ),
        ],
        {"shop/urls.py": ["DJANGO006"]},
    ),
    (
        "p17_django_include_repath_clean",
        [
            (
                "proj/urls.py",
                "Python",
                "from django.urls import path, include\n"
                "urlpatterns = [path('api/', include('orders.urls'))]\n",
            ),
            (
                "orders/urls.py",
                "Python",
                "from django.urls import re_path\n"
                "from orders.views import get_order\n"
                "urlpatterns = [re_path(r'^orders/(?P<oid>\\d+)/$', get_order)]\n",
            ),
            (
                "orders/views.py",
                "Python",
                "from django.http import JsonResponse\n"
                "def get_order(request, oid):\n"
                "    return JsonResponse({'id': oid})\n",
            ),
            (
                "frontend/orders.ts",
                "TypeScript",
                "export async function fetchOrder() {\n"
                "  return fetch('/api/orders/42');\n"
                "}\n",
            ),
        ],
        {"frontend/orders.ts": []},
    ),
    (
        "p17_axios_cookie_omit",
        [
            (
                "backend/app.py",
                "Python",
                "from fastapi import FastAPI, Depends, Cookie\n"
                "app = FastAPI()\n"
                "def get_current_user(session: str = Cookie(None)):\n"
                "    return session\n"
                "@app.get('/api/profile')\n"
                "def profile(user=Depends(get_current_user)):\n"
                "    return {'id': 1}\n",
            ),
            (
                "frontend/api.ts",
                "TypeScript",
                "import axios from 'axios';\n"
                "export async function loadProfile() {\n"
                "  return axios.get('/api/profile', { withCredentials: false });\n"
                "}\n",
            ),
        ],
        {"frontend/api.ts": ["AUTH003"]},
    ),
    (
        "p17_axios_cookie_include_clean",
        [
            (
                "backend/app.py",
                "Python",
                "from fastapi import FastAPI, Depends, Cookie\n"
                "app = FastAPI()\n"
                "def get_current_user(session: str = Cookie(None)):\n"
                "    return session\n"
                "@app.get('/api/profile')\n"
                "def profile(user=Depends(get_current_user)):\n"
                "    return {'id': 1}\n",
            ),
            (
                "frontend/api.ts",
                "TypeScript",
                "import axios from 'axios';\n"
                "export async function loadProfile() {\n"
                "  return axios.get('/api/profile', { withCredentials: true });\n"
                "}\n",
            ),
        ],
        {"frontend/api.ts": []},
    ),
]


def run_phase17_benchmark() -> dict[str, Any]:
    static_svc = StaticAnalysisService()
    indexer = SymbolIndexService()
    graph = ProjectGraphService(symbol_index=indexer)

    tp = fp = fn = tn = 0
    case_tp = case_fp = case_fn = case_tn = 0
    case_details: list[dict[str, Any]] = []

    for cid, files, expected_by_path in _PHASE17_CASES:
        pfs = [_make_pf(i + 1, p, lang) for i, (p, lang, _) in enumerate(files)]
        srcs = {pf.id: files[i][2] for i, pf in enumerate(pfs)}
        cache: dict[int, ModuleIndex] = {}
        findings_map, _ = graph.analyze_dependencies(
            pfs, srcs, is_full_project=True, precomputed_indices=cache
        )

        expected_all: list[str] = []
        actual_all: list[str] = []
        for pf in pfs:
            if pf.relative_path not in expected_by_path:
                continue
            exp = sorted(expected_by_path[pf.relative_path])
            f_list, _ = static_svc.analyze_file(pf.language, srcs[pf.id])
            act = [f.rule_id for f in f_list]
            act.extend(f.rule_id for f in findings_map.get(pf.id, []))
            act_filtered = sorted(r for r in act if r in set(exp) or not exp)
            expected_all.extend(exp)
            actual_all.extend(act_filtered)

        exp_set = list(expected_all)
        act_copy = list(actual_all)
        matched = 0
        for r in exp_set:
            if r in act_copy:
                act_copy.remove(r)
                matched += 1
        c_tp = matched
        c_fn = len(exp_set) - matched
        c_fp = len(act_copy)
        tp += c_tp
        fn += c_fn
        fp += c_fp
        if not exp_set and not actual_all:
            tn += 1
            case_tn += 1
        elif exp_set and c_fn == 0 and c_fp == 0:
            case_tp += 1
        elif not exp_set and c_fp > 0:
            case_fp += 1
        else:
            case_fn += 1

        case_details.append({"case_id": cid, "expected": exp_set, "actual": actual_all})

    return {
        "total_cases": len(_PHASE17_CASES),
        "rule_instance_metrics": _compute_metrics_dict(tp, fp, tn, fn),
        "case_level_metrics": _compute_metrics_dict(case_tp, case_fp, case_tn, case_fn),
        "cases": case_details,
    }


def run_phase17_performance_suite(runs: int = 3) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for total_files in (100, 250, 500, 1000):
        pfs: list[ProjectFile] = []
        srcs: dict[int, str] = {}
        for i in range(total_files):
            fid = i + 1
            if i % 4 == 0:
                path = f"frontend/mod_{i}.ts"
                lang = "TypeScript"
                src = (
                    f"export const fn_{i} = (x: number): number => {{\n"
                    f"  return x + {i % 7};\n"
                    f"}};\n"
                )
            else:
                path = f"pkg/mod_{i}.py"
                lang = "Python"
                imp = f"from pkg.mod_{i - 1} import helper_{i - 1}\n" if i > 4 and (i - 1) % 4 != 0 else ""
                src = (
                    f"{imp}"
                    f"def helper_{i}(x: int) -> int:\n"
                    f"    return x + {i % 5}\n"
                )
            pfs.append(_make_pf(fid, path, lang, len(src)))
            srcs[fid] = src

        graph_runtimes: list[float] = []
        full_runtimes: list[float] = []
        memories: list[float] = []
        last_builds = 0
        static_svc = StaticAnalysisService()

        for _ in range(runs):
            build_count = 0
            orig_build = SymbolIndexService.build_module_index
            indexer = SymbolIndexService()

            def counted_build(pf: ProjectFile, s: str) -> ModuleIndex:
                nonlocal build_count
                build_count += 1
                return orig_build(indexer, pf, s)

            indexer.build_module_index = counted_build  # type: ignore[method-assign]
            graph_svc = ProjectGraphService(symbol_index=indexer)

            # Graph/semantic pipeline timing without tracemalloc overhead
            t_g0 = time.perf_counter()
            req_cache: dict[int, ModuleIndex] = {}
            graph_svc.analyze_dependencies(pfs, srcs, is_full_project=True, precomputed_indices=req_cache)
            graph_ms = (time.perf_counter() - t_g0) * 1000
            graph_runtimes.append(graph_ms)

            # Full pipeline (static + graph) with memory measurement
            tracemalloc.start()
            t0 = time.perf_counter()
            for pf in pfs:
                static_svc.analyze_file(pf.language, srcs[pf.id])
            req_cache_full: dict[int, ModuleIndex] = {}
            graph_svc.analyze_dependencies(pfs, srcs, is_full_project=True, precomputed_indices=req_cache_full)
            full_ms = (time.perf_counter() - t0) * 1000
            _cur, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            full_runtimes.append(full_ms)
            memories.append(peak / 1024)
            last_builds = build_count

        results.append(
            {
                "files": total_files,
                "runs": runs,
                "median_graph_runtime_ms": round(statistics.median(graph_runtimes), 2),
                "median_full_runtime_ms": round(statistics.median(full_runtimes), 2),
                "median_peak_memory_kib": round(statistics.median(memories), 2),
                "module_index_builds": last_builds,
                "duplicate_index_builds": last_builds - (total_files * 2),
            }
        )
    return results


def test_phase17_benchmarks_and_performance() -> None:
    r1 = run_phase17_benchmark()
    r2 = run_phase17_benchmark()
    assert r1 == r2
    assert r1["rule_instance_metrics"]["precision"] >= 0.95
    assert r1["rule_instance_metrics"]["recall"] >= 0.95
    assert r1["case_level_metrics"]["precision"] >= 0.95

    perf = run_phase17_performance_suite(runs=3)
    assert [row["files"] for row in perf] == [100, 250, 500, 1000]
    for row in perf:
        assert row["duplicate_index_builds"] == 0
        assert row["median_full_runtime_ms"] < 15000
    assert perf[-1]["median_graph_runtime_ms"] < 5000

"""Phase 16.4: JavaScript & TypeScript interprocedural data-flow tests (JS-DF001..004, TS-DF001..004)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def test_jsts_interprocedural_positive() -> None:
    ts_mod = ProjectFile(id=1, project_id=1, relative_path="src/users.ts", language="TypeScript", size_bytes=200, status="active")
    ts_caller = ProjectFile(id=2, project_id=1, relative_path="src/page.ts", language="TypeScript", size_bytes=400, status="active")
    js_single = ProjectFile(id=3, project_id=1, relative_path="src/legacy.js", language="JavaScript", size_bytes=400, status="active")

    srcs = {
        1: (
            "export function findRemote(id: number): { name: string } | null {\n"
            "  if (id < 0) return null;\n"
            "  return { name: 'a' };\n"
            "}\n"
        ),
        2: (
            "import { findRemote } from './users';\n"
            "function findLocal(id: number) {\n  if (id < 0) return null;\n  return { name: 'b' };\n}\n"
            "function readName(obj: { name: string }): string {\n  return obj.name;\n}\n"
            "async function loadItems() {\n  return { count: 1 };\n}\n"
            "export function badTs() {\n"
            "  const l = findLocal(1);\n"
            "  const n1 = l.name;\n"
            "  readName(null);\n"
            "  const p = loadItems();\n"
            "  const n2 = p.count;\n"
            "  const r = findRemote(1);\n"
            "  return r.name + n1 + n2;\n"
            "}\n"
        ),
        3: (
            "import { findRemote } from './users';\n"
            "function findLocalJs(id) {\n  if (id < 0) return null;\n  return { name: 'b' };\n}\n"
            "function readNameJs(obj) {\n  return obj.name;\n}\n"
            "async function loadItemsJs() {\n  return { count: 1 };\n}\n"
            "export function badJs() {\n"
            "  const l = findLocalJs(1);\n"
            "  const n1 = l.name;\n"
            "  readNameJs(undefined);\n"
            "  const p = loadItemsJs();\n"
            "  const n2 = p.count;\n"
            "  const r = findRemote(1);\n"
            "  return r.name + n1 + n2;\n"
            "}\n"
        ),
    }
    res, _ = ProjectGraphService().analyze_dependencies([ts_mod, ts_caller, js_single], srcs, is_full_project=True)
    ts_rids = [f.rule_id or "" for f in res.get(2, [])]
    js_rids = [f.rule_id or "" for f in res.get(3, [])]
    for code in ("TS-DF001", "TS-DF002", "TS-DF003", "TS-DF004"):
        assert code in ts_rids, f"Missing {code} in {ts_rids}"
    for code in ("JS-DF001", "JS-DF002", "JS-DF003", "JS-DF004"):
        assert code in js_rids, f"Missing {code} in {js_rids}"


def test_jsts_interprocedural_negative() -> None:
    ts_mod = ProjectFile(id=1, project_id=1, relative_path="src/users.ts", language="TypeScript", size_bytes=200, status="active")
    ts_clean = ProjectFile(id=2, project_id=1, relative_path="src/clean.ts", language="TypeScript", size_bytes=400, status="active")
    srcs = {
        1: "export function findRemote(id: number): { name: string } | null {\n  if (id < 0) return null;\n  return { name: 'a' };\n}\n",
        2: (
            "import { findRemote } from './users';\n"
            "function readSafe(obj: { name: string } | null): string {\n  if (!obj) return '';\n  return obj.name;\n}\n"
            "async function loadItems() {\n  return { count: 1 };\n}\n"
            "export async function goodTs() {\n"
            "  const r = findRemote(1);\n"
            "  const n1 = r?.name ?? '';\n"
            "  readSafe(null);\n"
            "  const p = await loadItems();\n"
            "  return n1 + String(p.count);\n"
            "}\n"
        ),
    }
    res, _ = ProjectGraphService().analyze_dependencies([ts_mod, ts_clean], srcs, is_full_project=True)
    rids = [f.rule_id or "" for f in res.get(2, [])]
    for code in ("TS-DF001", "TS-DF002", "TS-DF003", "TS-DF004"):
        assert code not in rids

"""Phase 14.1: API endpoint and HTTP method contract tests (API001-API005)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _pf(fid: int, path: str, lang: str) -> ProjectFile:
    return ProjectFile(id=fid, project_id=1, relative_path=path, language=lang, size_bytes=200, status="active")


def test_api001_api002_api004_api005_positive_and_negative() -> None:
    graph = ProjectGraphService()
    pfs = [
        _pf(1, "backend/routes.py", "Python"),
        _pf(2, "frontend/client.ts", "TypeScript"),
    ]
    srcs = {
        1: (
            "from fastapi import APIRouter, FastAPI\n"
            "app = FastAPI()\n"
            "router = APIRouter(prefix='/api/v1')\n"
            "@router.get('/users')\n"
            "def list_users():\n    return []\n"
            "app.include_router(router, prefix='/api/v1')\n"
        ),
        2: (
            "export async function calls() {\n"
            "  await fetch('/api/v1/missing');\n"
            "  await fetch('/api/v1/users', { method: 'POST' });\n"
            "  await fetch('/api/v1/users', { method: 'GET', body: JSON.stringify({ a: 1 }) });\n"
            "  await fetch('/users');\n"
            "  await fetch('https://external.example.com/health');\n"
            "}\n"
        ),
    }
    findings, _ = graph.analyze_dependencies(pfs, srcs, is_full_project=True)
    rules = [f.rule_id for f in findings.get(2, []) if f.rule_id and f.rule_id.startswith("API")]
    assert "API001" in rules
    assert "API002" in rules
    assert "API004" in rules
    assert "API005" in rules

    # Valid matching contract + external URL ignored
    clean_srcs = {
        1: srcs[1],
        2: (
            "export async function ok() {\n"
            "  await fetch('/api/v1/users');\n"
            "  await fetch('https://external.example.com/other');\n"
            "}\n"
        ),
    }
    clean_findings, _ = graph.analyze_dependencies(pfs, clean_srcs, is_full_project=True)
    assert [f for f in clean_findings.get(2, []) if f.rule_id and f.rule_id.startswith("API")] == []


def test_api003_conflicting_backend_routes_across_files() -> None:
    graph = ProjectGraphService()
    pfs = [
        _pf(1, "backend/a.py", "Python"),
        _pf(2, "backend/b.py", "Python"),
        _pf(3, "frontend/app.ts", "TypeScript"),
    ]
    srcs = {
        1: "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/items')\ndef a(): return []\n",
        2: "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/items')\ndef b(): return []\n",
        3: "export const load = () => fetch('/items');\n",
    }
    findings, _ = graph.analyze_dependencies(pfs, srcs, is_full_project=True)
    all_rules = [f.rule_id for items in findings.values() for f in items]
    assert "API003" in all_rules

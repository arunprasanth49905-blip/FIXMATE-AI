"""Phase 14.5: FastAPI <-> Pydantic contract tests (FPC001-FPC005)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _pf(fid: int, path: str, lang: str) -> ProjectFile:
    return ProjectFile(id=fid, project_id=1, relative_path=path, language=lang, size_bytes=250, status="active")


def test_fastapi_pydantic_contracts_positive_and_negative() -> None:
    graph = ProjectGraphService()
    pfs = [
        _pf(1, "backend/app.py", "Python"),
        _pf(2, "frontend/client.ts", "TypeScript"),
    ]
    srcs = {
        1: (
            "from fastapi import FastAPI\n"
            "from pydantic import BaseModel, Field\n"
            "class ItemIn(BaseModel):\n"
            "    name: str\n"
            "class UserOut(BaseModel):\n"
            "    id: int\n"
            "    user_name: str = Field(alias='userName')\n"
            "app = FastAPI()\n"
            "@app.post('/items')\n"
            "def create_item(body: ItemIn): return body\n"
            "@app.get('/u1', response_model=UserOut)\n"
            "def u1(): return {'id': 1}\n"
            "@app.get('/u2', response_model=UserOut)\n"
            "def u2(): return {'id': None, 'userName': 'a'}\n"
            "@app.get('/u3', response_model=UserOut)\n"
            "def u3(): return {'id': 1, 'user_name': 'a'}\n"
            "@app.delete('/u4', status_code=204)\n"
            "def u4(): return {'deleted': True}\n"
        ),
        2: "export const send = () => fetch('/items', { method: 'POST', body: JSON.stringify({ wrong: 1 }) });\n",
    }
    findings, _ = graph.analyze_dependencies(pfs, srcs, is_full_project=True)
    all_rules = {f.rule_id for items in findings.values() for f in items}
    assert {"FPC001", "FPC002", "FPC003", "FPC004", "FPC005"} <= all_rules

    clean_srcs = {
        1: (
            "from fastapi import FastAPI\n"
            "from pydantic import BaseModel, ConfigDict, Field\n"
            "class ItemIn(BaseModel):\n"
            "    name: str\n"
            "class UserOut(BaseModel):\n"
            "    model_config = ConfigDict(populate_by_name=True)\n"
            "    id: int\n"
            "    user_name: str = Field(alias='userName')\n"
            "app = FastAPI()\n"
            "@app.post('/items')\n"
            "def create_item(body: ItemIn): return body\n"
            "@app.get('/u1', response_model=UserOut)\n"
            "def u1(): return {'id': 1, 'user_name': 'a'}\n"
            "@app.delete('/u4', status_code=204)\n"
            "def u4(): return None\n"
        ),
        2: "export const send = () => fetch('/items', { method: 'POST', body: JSON.stringify({ name: 'ok' }) });\n",
    }
    clean_findings, _ = graph.analyze_dependencies(pfs, clean_srcs, is_full_project=True)
    assert [f for items in clean_findings.values() for f in items if f.rule_id and f.rule_id.startswith("FPC")] == []

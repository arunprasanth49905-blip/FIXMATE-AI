"""Phase 14.2 & 14.3: Request/response contract tests (API006-API015)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _pf(fid: int, path: str, lang: str) -> ProjectFile:
    return ProjectFile(id=fid, project_id=1, relative_path=path, language=lang, size_bytes=300, status="active")


def test_request_and_response_contracts_api006_to_api015() -> None:
    graph = ProjectGraphService()
    pfs = [
        _pf(1, "backend/schemas.py", "Python"),
        _pf(2, "backend/api.py", "Python"),
        _pf(3, "frontend/api.ts", "TypeScript"),
    ]
    srcs = {
        1: (
            "from typing import Optional\n"
            "from pydantic import BaseModel, ConfigDict, Field\n"
            "class ItemIn(BaseModel):\n"
            "    model_config = ConfigDict(extra='forbid')\n"
            "    title: str\n"
            "    count: int\n"
            "class UserOut(BaseModel):\n"
            "    id: int\n"
            "    bio: Optional[str] = None\n"
            "    user_name: str = Field(alias='userName')\n"
        ),
        2: (
            "from fastapi import FastAPI\n"
            "from schemas import ItemIn, UserOut\n"
            "app = FastAPI()\n"
            "@app.get('/search')\n"
            "def search(q: str): return []\n"
            "@app.post('/items')\n"
            "def create_item(payload: ItemIn): return payload\n"
            "@app.get('/users/{uid}', response_model=UserOut)\n"
            "def get_user(uid: int): return {'id': uid, 'userName': 'a'}\n"
            "@app.get('/users', response_model=list[UserOut])\n"
            "def list_users(): return []\n"
        ),
        3: (
            "interface UserResp {\n"
            "  id: string;\n"
            "  missingProp: string;\n"
            "}\n"
            "export async function run() {\n"
            "  await fetch('/search?page=1');\n"
            "  await fetch('/items', { method: 'POST', body: JSON.stringify({ count: 'bad', extraKey: 1 }) });\n"
            "  await fetch('/users/{uid}');\n"
            "  const resp: UserResp = await fetch('/users/1');\n"
            "  console.log(resp.bio.toUpperCase(), resp.user_name);\n"
            "  const list = await fetch('/users');\n"
            "  return list.items;\n"
            "}\n"
        ),
    }
    # Note: let's also ensure `list` variable is in accessed_props (`res`/`data`/`resp`/`result`)
    srcs[3] = srcs[3].replace("const list = await fetch('/users');\n  return list.items;", "const res = await fetch('/users');\n  return res.items;")
    findings, _ = graph.analyze_dependencies(pfs, srcs, is_full_project=True)
    rules = {f.rule_id for f in findings.get(3, [])}
    assert {"API006", "API007", "API008", "API009", "API010", "API011", "API012", "API013", "API014", "API015"} <= rules


def test_valid_request_response_contracts_negative() -> None:
    graph = ProjectGraphService()
    pfs = [
        _pf(1, "backend/api.py", "Python"),
        _pf(2, "frontend/api.ts", "TypeScript"),
    ]
    srcs = {
        1: (
            "from typing import Optional\n"
            "from fastapi import FastAPI\n"
            "from pydantic import BaseModel\n"
            "class ItemIn(BaseModel):\n"
            "    title: str\n"
            "    count: int\n"
            "class UserOut(BaseModel):\n"
            "    id: int\n"
            "    bio: Optional[str] = None\n"
            "app = FastAPI()\n"
            "@app.post('/items')\n"
            "def create(payload: ItemIn): return payload\n"
            "@app.get('/users/{uid}', response_model=UserOut)\n"
            "def get_user(uid: int): return {'id': uid, 'bio': None}\n"
        ),
        2: (
            "interface UserResp {\n"
            "  id: number;\n"
            "  bio?: string;\n"
            "}\n"
            "export async function ok(uid: number) {\n"
            "  await fetch('/items', { method: 'POST', body: JSON.stringify({ title: 'a', count: 2 }) });\n"
            "  const resp: UserResp = await fetch(`/users/${uid}`);\n"
            "  return resp.bio?.toUpperCase() ?? String(resp.id);\n"
            "}\n"
        ),
    }
    findings, _ = graph.analyze_dependencies(pfs, srcs, is_full_project=True)
    assert [f for f in findings.get(2, []) if f.rule_id and f.rule_id.startswith("API")] == []

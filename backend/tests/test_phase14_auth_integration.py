"""Phase 14.4: React <-> Backend authentication integration tests (AUTH001-AUTH005)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _pf(fid: int, path: str, lang: str) -> ProjectFile:
    return ProjectFile(id=fid, project_id=1, relative_path=path, language=lang, size_bytes=250, status="active")


def test_auth_integration_rules_positive() -> None:
    graph = ProjectGraphService()
    pfs = [
        _pf(1, "backend/auth_routes.py", "Python"),
        _pf(2, "frontend/auth.ts", "TypeScript"),
    ]
    srcs = {
        1: (
            "from fastapi import Cookie, Depends, FastAPI\n"
            "from fastapi.security import HTTPBearer\n"
            "app = FastAPI()\n"
            "security = HTTPBearer()\n"
            "def get_current_user(cred=Depends(security)): return cred\n"
            "@app.get('/me')\n"
            "def me(u=Depends(get_current_user)): return u\n"
            "@app.get('/session')\n"
            "def sess(session_token: str = Cookie(...)): return {'ok': True}\n"
        ),
        2: (
            "export async function badAuth(token: string) {\n"
            "  await fetch('/me', { headers: { Authorization: token } });\n"
            "  await fetch('/me', { headers: { Authorization: 'Basic abc' } });\n"
            "  await fetch('/session', { credentials: 'omit' });\n"
            "  await fetch('/auth/refresh', { method: 'POST' });\n"
            "}\n"
        ),
    }
    findings, _ = graph.analyze_dependencies(pfs, srcs, is_full_project=True)
    rules = {f.rule_id for f in findings.get(2, [])}
    assert {"AUTH002", "AUTH003", "AUTH004", "AUTH005"} <= rules

    # Missing auth mechanism completely -> AUTH001
    srcs_no_auth = {
        1: srcs[1],
        2: "export const callMe = () => fetch('/me');\n",
    }
    f_no_auth, _ = graph.analyze_dependencies(pfs, srcs_no_auth, is_full_project=True)
    assert "AUTH001" in {f.rule_id for f in f_no_auth.get(2, [])}


def test_centralized_interceptor_and_cookie_auth_negative() -> None:
    graph = ProjectGraphService()
    pfs = [
        _pf(1, "backend/routes.py", "Python"),
        _pf(2, "frontend/axiosClient.ts", "TypeScript"),
        _pf(3, "frontend/Profile.tsx", "TypeScript"),
    ]
    srcs = {
        1: (
            "from fastapi import Depends, FastAPI\n"
            "from fastapi.security import HTTPBearer\n"
            "app = FastAPI()\n"
            "bearer = HTTPBearer()\n"
            "def get_current_user(c=Depends(bearer)): return c\n"
            "@app.get('/profile')\n"
            "def profile(u=Depends(get_current_user)): return u\n"
        ),
        2: (
            "import axios from 'axios';\n"
            "export const apiClient = axios.create({ baseURL: '/' });\n"
            "apiClient.interceptors.request.use((cfg) => {\n"
            "  cfg.headers.Authorization = `Bearer ${localStorage.getItem('t')}`;\n"
            "  return cfg;\n"
            "});\n"
        ),
        3: "import { apiClient } from './axiosClient';\nexport const loadProfile = () => apiClient.get('/profile');\n",
    }
    findings, _ = graph.analyze_dependencies(pfs, srcs, is_full_project=True)
    assert [f for f in findings.get(3, []) if f.rule_id and f.rule_id.startswith("AUTH")] == []

"""Phase 14.7: Django <-> React integration tests (DREACT001-DREACT005)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _pf(fid: int, path: str, lang: str) -> ProjectFile:
    return ProjectFile(id=fid, project_id=1, relative_path=path, language=lang, size_bytes=300, status="active")


def test_django_react_integration_positive_and_negative() -> None:
    graph = ProjectGraphService()
    pfs = [
        _pf(1, "backend/views.py", "Python"),
        _pf(2, "backend/urls.py", "Python"),
        _pf(3, "frontend/Orders.tsx", "TypeScript"),
    ]
    srcs = {
        1: (
            "from django.http import JsonResponse\n"
            "from django.views.decorators.http import require_POST\n"
            "@require_POST\n"
            "def create_order(request):\n"
            "    title = request.POST['title']\n"
            "    return JsonResponse({'id': 1, 'title': title})\n"
            "def order_detail(request, oid: int):\n"
            "    return JsonResponse({'id': oid})\n"
        ),
        2: (
            "from django.urls import path\n"
            "from views import create_order, order_detail\n"
            "urlpatterns = [\n"
            "    path('api/orders', create_order),\n"
            "    path('api/orders/<int:oid>', order_detail),\n"
            "]\n"
        ),
        3: (
            "interface OrderResp {\n"
            "  id: number;\n"
            "  total: number;\n"
            "}\n"
            "export async function run() {\n"
            "  await fetch('/api/unknown');\n"
            "  await fetch('/api/orders');\n"
            "  await fetch('/api/orders/abc');\n"
            "  const resp: OrderResp = await fetch('/api/orders', { method: 'POST', body: JSON.stringify({ wrong: 1 }) });\n"
            "  return resp;\n"
            "}\n"
        ),
    }
    findings, _ = graph.analyze_dependencies(pfs, srcs, is_full_project=True)
    rules = {f.rule_id for f in findings.get(3, [])}
    assert {"DREACT001", "DREACT002", "DREACT003", "DREACT004", "DREACT005"} <= rules

    clean_srcs = {
        1: srcs[1],
        2: srcs[2],
        3: (
            "interface OrderOk {\n"
            "  id: number;\n"
            "  title: string;\n"
            "}\n"
            "export async function ok(oid: number) {\n"
            "  const resp: OrderOk = await fetch('/api/orders', { method: 'POST', body: JSON.stringify({ title: 'Book' }) });\n"
            "  await fetch(`/api/orders/${oid}`);\n"
            "  return resp;\n"
            "}\n"
        ),
    }
    clean_findings, _ = graph.analyze_dependencies(pfs, clean_srcs, is_full_project=True)
    assert [f for f in clean_findings.get(3, []) if f.rule_id and f.rule_id.startswith("DREACT")] == []

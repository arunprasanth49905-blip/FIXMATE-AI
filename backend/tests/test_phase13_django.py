"""Phase 13.3: Django static analysis and cross-file URL-to-view tests."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService


def test_django_rules_positive_and_aliases() -> None:
    svc = StaticAnalysisService()

    src = (
        "from django.db import connection, models as dj_models\n"
        "from django.http import HttpResponse\n"
        "from django.urls import path as dj_path\n"
        "class Item(dj_models.Model):\n"
        "    title = dj_models.CharField()\n"
        "    owner = dj_models.ForeignKey('auth.User')\n"
        "    tags = dj_models.JSONField(default=[])\n"
        "def bad_sql(uid):\n"
        "    with connection.cursor() as cur:\n"
        "        cur.execute(f'SELECT * FROM t WHERE id = {uid}')\n"
        "    return Item.objects.raw('SELECT * FROM t WHERE id = ' + str(uid))\n"
        "def broken_view(request):\n"
        "    x = 1\n"
        "urlpatterns = [\n"
        "    dj_path('items/', broken_view),\n"
        "    dj_path('items/', broken_view),\n"
        "]\n"
    )
    findings, parse_failed = svc.analyze_file("Python", src)
    assert parse_failed is False
    rules = [f.rule_id for f in findings]
    assert rules.count("DJANGO001") == 2
    assert rules.count("DJANGO002") == 2
    assert rules.count("DJANGO003") == 1
    assert rules.count("DJANGO004") == 1
    assert rules.count("DJANGO005") == 1


def test_django_valid_patterns_negative() -> None:
    svc = StaticAnalysisService()

    clean = (
        "from django.db import models\n"
        "from django.http import HttpResponse\n"
        "from django.urls import path\n"
        "class Item(models.Model):\n"
        "    title = models.CharField(max_length=100)\n"
        "    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n"
        "    tags = models.JSONField(default=list)\n"
        "def list_items(request):\n"
        "    rows = Item.objects.raw('SELECT * FROM item WHERE id = %s', [1])\n"
        "    return HttpResponse(str(len(list(rows))))\n"
        "urlpatterns = [path('items/', list_items), path('other/', list_items)]\n"
    )
    findings, parse_failed = svc.analyze_file("Python", clean)
    assert parse_failed is False
    assert [f for f in findings if f.rule_id and f.rule_id.startswith("DJANGO")] == []


def test_django_cross_file_url_view_param_check_and_kwargs_safe() -> None:
    graph = ProjectGraphService()
    pf_views = ProjectFile(id=1, project_id=1, relative_path="views.py", language="Python", size_bytes=200, status="active")
    pf_urls = ProjectFile(id=2, project_id=1, relative_path="urls.py", language="Python", size_bytes=200, status="active")

    bad_srcs = {
        1: (
            "from django.http import HttpResponse\n"
            "def detail(request):\n    return HttpResponse('ok')\n"
            "def flex(request, **kwargs):\n    return HttpResponse('ok')\n"
        ),
        2: (
            "from django.urls import path\n"
            "from views import detail, flex\n"
            "urlpatterns = [\n"
            "    path('items/<int:pk>/', detail),\n"
            "    path('flex/<int:pk>/', flex),\n"
            "]\n"
        ),
    }
    g_findings, _ = graph.analyze_dependencies([pf_views, pf_urls], bad_srcs, is_full_project=True)
    dj = [f for f in g_findings.get(2, []) if f.rule_id == "DJANGO006"]
    assert len(dj) == 1
    assert "pk" in dj[0].title

    good_srcs = {
        1: (
            "from django.http import HttpResponse\n"
            "def detail(request, pk: int):\n    return HttpResponse(str(pk))\n"
        ),
        2: (
            "from django.urls import path\n"
            "from views import detail\n"
            "urlpatterns = [path('items/<int:pk>/', detail)]\n"
        ),
    }
    g_clean, _ = graph.analyze_dependencies([pf_views, pf_urls], good_srcs, is_full_project=True)
    assert [f for f in g_clean.get(2, []) if f.rule_id == "DJANGO006"] == []

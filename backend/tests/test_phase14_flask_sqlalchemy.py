"""Phase 14.6: Flask <-> SQLAlchemy lifecycle tests (FSQL001-FSQL005)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _pf(fid: int, path: str, lang: str) -> ProjectFile:
    return ProjectFile(id=fid, project_id=1, relative_path=path, language=lang, size_bytes=300, status="active")


def test_flask_sqlalchemy_lifecycle_positive() -> None:
    graph = ProjectGraphService()
    pfs = [_pf(1, "app.py", "Python")]
    srcs = {
        1: (
            "from flask import Flask, g\n"
            "from sqlalchemy.orm import Session\n"
            "from sqlalchemy.ext.asyncio import AsyncSession\n"
            "app = Flask(__name__)\n"
            "global_sess = Session()\n"
            "@app.before_request\n"
            "def open_db():\n"
            "    g.db = Session()\n"
            "@app.get('/a')\n"
            "def route_a():\n"
            "    s = Session()\n"
            "    s.close()\n"
            "    s.commit()\n"
            "@app.post('/b')\n"
            "def route_b():\n"
            "    s = Session()\n"
            "    s.add(object())\n"
            "@app.get('/c')\n"
            "def route_c(db: AsyncSession):\n"
            "    return 'ok'\n"
        )
    }
    findings, _ = graph.analyze_dependencies(pfs, srcs, is_full_project=True)
    rules = {f.rule_id for f in findings.get(1, [])}
    assert {"FSQL001", "FSQL002", "FSQL003", "FSQL004", "FSQL005"} <= rules


def test_flask_sqlalchemy_extension_managed_and_teardown_negative() -> None:
    graph = ProjectGraphService()
    pfs = [_pf(1, "ext_app.py", "Python"), _pf(2, "manual_app.py", "Python")]
    srcs = {
        1: (
            "from flask import Flask\n"
            "from flask_sqlalchemy import SQLAlchemy\n"
            "app = Flask(__name__)\n"
            "db = SQLAlchemy(app)\n"
            "@app.post('/u')\n"
            "def add_u():\n"
            "    db.session.add(object())\n"
            "    db.session.commit()\n"
            "    return 'ok'\n"
        ),
        2: (
            "from flask import Flask, g\n"
            "from sqlalchemy.orm import Session\n"
            "app = Flask(__name__)\n"
            "@app.before_request\n"
            "def open_db():\n"
            "    g.db = Session()\n"
            "@app.teardown_appcontext\n"
            "def close_db(err=None):\n"
            "    g.db.close()\n"
        ),
    }
    findings, _ = graph.analyze_dependencies(pfs, srcs, is_full_project=True)
    assert [f for items in findings.values() for f in items if f.rule_id and f.rule_id.startswith("FSQL")] == []

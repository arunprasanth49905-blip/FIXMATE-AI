"""Phase 16.5: Cross-file data-flow, re-export, circular import, and ambiguous suffix tests."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def test_cross_file_reexport_and_target_scoping() -> None:
    impl = ProjectFile(id=1, project_id=1, relative_path="pkg/impl.py", language="Python", size_bytes=120, status="active")
    pkg_init = ProjectFile(id=2, project_id=1, relative_path="pkg/__init__.py", language="Python", size_bytes=80, status="active")
    caller = ProjectFile(id=3, project_id=1, relative_path="app/main.py", language="Python", size_bytes=150, status="active")
    srcs = {
        1: "def maybe_user(uid: int):\n    return None if uid <= 0 else 'ok'\n",
        2: "from pkg.impl import maybe_user\n",
        3: "from pkg import maybe_user\ndef run():\n    u = maybe_user(1)\n    return u.upper()\n",
    }
    res, _ = ProjectGraphService().analyze_dependencies([impl, pkg_init, caller], srcs, is_full_project=True)
    assert "DF001" in [f.rule_id for f in res.get(3, [])]

    scoped, _ = ProjectGraphService().analyze_dependencies([impl, pkg_init, caller], srcs, target_file_ids={1}, is_full_project=False)
    assert 3 not in scoped


def test_circular_imports_and_ambiguous_suffix_conservatism() -> None:
    # Circular imports must terminate cleanly without RecursionError; ambiguous suffix `.helpers` skipped conservatively
    a = ProjectFile(id=1, project_id=1, relative_path="mod_a.py", language="Python", size_bytes=120, status="active")
    b = ProjectFile(id=2, project_id=1, relative_path="mod_b.py", language="Python", size_bytes=120, status="active")
    h1 = ProjectFile(id=3, project_id=1, relative_path="p1/helpers.py", language="Python", size_bytes=100, status="active")
    h2 = ProjectFile(id=4, project_id=1, relative_path="p2/helpers.py", language="Python", size_bytes=100, status="active")
    c = ProjectFile(id=5, project_id=1, relative_path="consumer.py", language="Python", size_bytes=100, status="active")
    srcs = {
        1: "from mod_b import fb\ndef fa(x):\n    return fb(x)\n",
        2: "from mod_a import fa\ndef fb(x):\n    return fa(x)\n",
        3: "def op(x):\n    return None\n",
        4: "def op(x):\n    return 'ok'\n",
        5: "from .helpers import op\ndef go():\n    v = op(1)\n    return v.upper()\n",
    }
    res, _ = ProjectGraphService().analyze_dependencies([a, b, h1, h2, c], srcs, is_full_project=True)
    # Ambiguous `.helpers` must NOT emit speculative DF001
    assert "DF001" not in [f.rule_id for f in res.get(5, [])]

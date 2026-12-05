"""Phase 15.8: Cross-file runtime flow & target_file_ids scoping tests (XRT001-XRT004)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def test_cross_file_runtime_positive_and_target_scoping() -> None:
    f1 = ProjectFile(id=1, project_id=1, relative_path="app/helpers.py", language="Python", size_bytes=200, status="active")
    f2 = ProjectFile(id=2, project_id=1, relative_path="app/caller.py", language="Python", size_bytes=200, status="active")
    srcs = {
        1: (
            "shared_cache = []\n"
            "async def sync_job():\n    return 1\n"
            "def find_user(uid: int):\n    if uid < 0:\n        return None\n    return {'id': uid}\n"
            "def open_log():\n    return open('app.log', 'r')\n"
        ),
        2: (
            "from app.helpers import sync_job, find_user, open_log, shared_cache\n"
            "async def run_bad():\n"
            "    sync_job()\n"
            "    shared_cache.append(1)\n"
            "    name = find_user(1).upper()\n"
            "    fh = open_log()\n"
            "    return name\n"
        ),
    }
    res_full, _ = ProjectGraphService().analyze_dependencies([f1, f2], srcs, is_full_project=True)
    caller_rids = [f.rule_id or "" for f in res_full.get(2, [])]
    for code in ("XRT001", "XRT002", "XRT003", "XRT004"):
        assert code in caller_rids, f"Expected {code} in {caller_rids}"

    # Verify target_file_ids scoping excludes caller when only file 1 is targeted
    res_scoped, _ = ProjectGraphService().analyze_dependencies(
        [f1, f2], srcs, target_file_ids={1}, is_full_project=False
    )
    assert 2 not in res_scoped


def test_cross_file_runtime_negative() -> None:
    f1 = ProjectFile(id=1, project_id=1, relative_path="app/helpers.py", language="Python", size_bytes=200, status="active")
    f2 = ProjectFile(id=2, project_id=1, relative_path="app/caller.py", language="Python", size_bytes=200, status="active")
    srcs = {
        1: (
            "async def sync_job():\n    return 1\n"
            "def find_user(uid: int):\n    if uid < 0:\n        return None\n    return 'alice'\n"
            "def open_log():\n    return open('app.log', 'r')\n"
        ),
        2: (
            "from app.helpers import sync_job, find_user, open_log\n"
            "async def run_good():\n"
            "    await sync_job()\n"
            "    user = find_user(1)\n"
            "    with open_log() as fh:\n        _ = fh.read()\n"
            "    return user.upper() if user is not None else ''\n"
        ),
    }
    res, _ = ProjectGraphService().analyze_dependencies([f1, f2], srcs, is_full_project=True)
    caller_rids = [f.rule_id or "" for f in res.get(2, [])]
    for code in ("XRT001", "XRT002", "XRT003", "XRT004"):
        assert code not in caller_rids


def test_ambiguous_module_suffix_resolution_positive_and_negative() -> None:
    # Two modules share the same tail name (`utils`); exact import must resolve unambiguously
    u_a = ProjectFile(id=1, project_id=1, relative_path="pkg_a/utils.py", language="Python", size_bytes=120, status="active")
    u_b = ProjectFile(id=2, project_id=1, relative_path="pkg_b/utils.py", language="Python", size_bytes=120, status="active")
    caller_pos = ProjectFile(id=3, project_id=1, relative_path="pkg_b/views.py", language="Python", size_bytes=150, status="active")
    caller_neg = ProjectFile(id=4, project_id=1, relative_path="pkg_a/views.py", language="Python", size_bytes=150, status="active")
    srcs = {
        1: "def fetch_item(x: int) -> str:\n    return str(x)\n",
        2: "def fetch_item(x: int):\n    return None if x < 0 else str(x)\n",
        3: "from pkg_b.utils import fetch_item\ndef render_bad():\n    return fetch_item(1).upper()\n",
        4: "from pkg_a.utils import fetch_item\ndef render_ok():\n    return fetch_item(1).upper()\n",
    }
    res, _ = ProjectGraphService().analyze_dependencies([u_a, u_b, caller_pos, caller_neg], srcs, is_full_project=True)
    pos_rids = [f.rule_id or "" for f in res.get(3, [])]
    neg_rids = [f.rule_id or "" for f in res.get(4, [])]
    assert "XRT002" in pos_rids
    assert "XRT002" not in neg_rids

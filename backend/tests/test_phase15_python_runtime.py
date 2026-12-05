"""Phase 15.8: Python runtime flow tests (PY017-PY024)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _run_py(src: str) -> list[str]:
    pf = ProjectFile(id=1, project_id=1, relative_path="app/mod.py", language="Python", size_bytes=len(src), status="active")
    res, _ = ProjectGraphService().analyze_dependencies([pf], {1: src}, is_full_project=True)
    return [f.rule_id or "" for f in res.get(1, [])]


def test_python_runtime_rules_positive() -> None:
    src = """
import asyncio

async def worker():
    return 1

def bad_flow(flag: bool):
    if flag:
        val = 10
    return val

def missing_ret(x: int):
    if x > 0:
        return x

def dead_code(x: int):
    return x
    y = x + 1

def swallow():
    try:
        1 / 0
    except ZeroDivisionError:
        pass

def leaked_file():
    f = open("data.txt", "r")
    return f.read()

def bad_defaults(items=[]):
    items.append(1)
    return items

def unawaited_coro():
    worker()

def dead_branch():
    ready = False
    if ready:
        return 1
    return 0
"""
    rids = _run_py(src)
    for expected in ("PY017", "PY018", "PY019", "PY020", "PY021", "PY022", "PY023", "PY024"):
        assert expected in rids, f"Expected {expected} in {rids}"


def test_python_runtime_rules_negative_and_edge_cases() -> None:
    clean = """
from pydantic import BaseModel

class SafeModel(BaseModel):
    tags: list[str] = []

async def worker():
    return 1

def guarded_flow(flag: bool) -> int:
    if flag:
        val = 10
    else:
        val = 20
    return val

def safe_file() -> str:
    with open("data.txt", "r") as f:
        return f.read()

def safe_default(items=None):
    if items is None:
        items = []
    items.append(1)
    return items

async def awaited_coro():
    return await worker()

def safe_except():
    try:
        return int("42")
    except ValueError:
        return 0
"""
    rids = _run_py(clean)
    for unwanted in ("PY017", "PY018", "PY019", "PY020", "PY021", "PY022", "PY023", "PY024"):
        assert unwanted not in rids, f"Unexpected {unwanted} in {rids}"

    # Edge cases: empty file & syntax error must not crash
    assert _run_py("") == []
    _run_py("def broken(:\n")

"""Phase 16.3 & 16.6: Python interprocedural & framework boundary data-flow tests (DF001-DF006)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _run_py(src: str) -> list[str]:
    pf = ProjectFile(id=1, project_id=1, relative_path="app/df.py", language="Python", size_bytes=len(src), status="active")
    res, _ = ProjectGraphService().analyze_dependencies([pf], {1: src}, is_full_project=True)
    return [f.rule_id or "" for f in res.get(1, [])]


def test_python_interprocedural_and_framework_positive() -> None:
    src = """
from typing import Optional
from pydantic import BaseModel

class Profile(BaseModel):
    bio: Optional[str] = None

def lookup(uid: int):
    if uid < 0:
        return None
    return "alice"

def wrap_lookup(uid: int):
    return lookup(uid)

def format_text(txt: str) -> str:
    return txt.upper()

def div_ratio(total: int, count: int) -> float:
    return total / count

def make_handle():
    return open("data.txt", "r")

async def fetch_async():
    return [1, 2]

def caller_bad(raw_count: int, p: Profile):
    user = wrap_lookup(1)
    a = user.upper()
    b = format_text(None)
    c = div_ratio(10, raw_count)
    fh = make_handle()
    coro = fetch_async()
    items = coro.append
    d = format_text(p.bio)
    return a, b, c, d, items
"""
    rids = _run_py(src)
    for code in ("DF001", "DF002", "DF003", "DF004", "DF005", "DF006"):
        assert code in rids, f"Expected {code} in {rids}"


def test_python_interprocedural_and_framework_negative() -> None:
    clean = """
from typing import Optional
from pydantic import BaseModel

class Profile(BaseModel):
    bio: Optional[str] = None

def lookup(uid: int):
    if uid < 0:
        return None
    return "alice"

def safe_format(txt: Optional[str]) -> str:
    if txt is None:
        return ""
    return txt.upper()

def safe_div(total: int, count: int) -> float:
    if not count:
        return 0.0
    return total / count

def make_handle():
    return open("data.txt", "r")

async def fetch_async():
    return [1, 2]

async def caller_good(raw_count: int, p: Profile):
    user = lookup(1)
    a = user.upper() if user is not None else ""
    b = safe_format(None)
    c = safe_div(10, raw_count)
    with make_handle() as fh:
        _ = fh.read()
    coro = await fetch_async()
    if p.bio is not None:
        _ = safe_format(p.bio)
    return a, b, c, coro
"""
    rids = _run_py(clean)
    for code in ("DF001", "DF002", "DF003", "DF004", "DF005", "DF006"):
        assert code not in rids, f"Unexpected {code} in {rids}"

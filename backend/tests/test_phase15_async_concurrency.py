"""Phase 15.8: Async and concurrency reliability tests (ASYNC001-ASYNC005)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _run(src: str, lang: str = "Python") -> list[str]:
    ext = "py" if lang == "Python" else "ts"
    pf = ProjectFile(id=1, project_id=1, relative_path=f"src/mod.{ext}", language=lang, size_bytes=len(src), status="active")
    res, _ = ProjectGraphService().analyze_dependencies([pf], {1: src}, is_full_project=True)
    return [f.rule_id or "" for f in res.get(1, [])]


def test_async_concurrency_positive() -> None:
    py_src = """
import asyncio
import time

async def bg():
    return 1

async def bad_async(state):
    asyncio.create_task(bg())
    time.sleep(0.1)
    try:
        await bg()
    except Exception:
        pass
    if not state.ready:
        await bg()
        state.ready = True
"""
    rids = _run(py_src, "Python")
    for code in ("ASYNC001", "ASYNC002", "ASYNC004", "ASYNC005"):
        assert code in rids, f"Expected {code} in {rids}"

    ts_src = """
function fetchChain(url: string) {
  return fetch(url).then((r) => r.json());
}
"""
    assert "ASYNC003" in _run(ts_src, "TypeScript")


def test_async_concurrency_negative() -> None:
    py_clean = """
import asyncio

async def bg():
    await asyncio.sleep(0.01)
    return 1

async def good_async():
    task = asyncio.create_task(bg())
    try:
        return await task
    except asyncio.CancelledError:
        raise
"""
    rids = _run(py_clean, "Python")
    for code in ("ASYNC001", "ASYNC002", "ASYNC004", "ASYNC005"):
        assert code not in rids

    ts_clean = """
function fetchChain(url: string) {
  return fetch(url).then((r) => r.json()).catch(() => null);
}
"""
    assert "ASYNC003" not in _run(ts_clean, "TypeScript")

"""Phase 15.8: Resource & lifecycle analysis tests (RES001-RES004)."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService


def _run(src: str, lang: str = "Python") -> list[str]:
    ext = "py" if lang == "Python" else "ts"
    pf = ProjectFile(id=1, project_id=1, relative_path=f"src/res.{ext}", language=lang, size_bytes=len(src), status="active")
    res, _ = ProjectGraphService().analyze_dependencies([pf], {1: src}, is_full_project=True)
    return [f.rule_id or "" for f in res.get(1, [])]


def test_resource_lifecycle_positive() -> None:
    py_src = """
import tempfile
import threading

def bad_lock():
    lk = threading.Lock()
    lk.acquire()
    return 1

def bad_temp():
    fd, path = tempfile.mkstemp() if False else (None, None)
    tmp = tempfile.mkdtemp()
    return 0

def double_close():
    f = open("a.txt", "r")
    f.close()
    f.close()
"""
    rids = _run(py_src, "Python")
    for code in ("RES001", "RES002", "RES004"):
        assert code in rids, f"Expected {code} in {rids}"

    ts_src = """
function makeCtrl() {
  const c = new AbortController();
  return c.signal;
}
"""
    assert "RES003" in _run(ts_src, "TypeScript")


def test_resource_lifecycle_negative() -> None:
    py_clean = """
import tempfile
import threading

def good_lock():
    lk = threading.Lock()
    with lk:
        return 1

def good_temp():
    with tempfile.TemporaryDirectory() as d:
        return d

def single_close():
    with open("a.txt", "r") as f:
        return f.read()
"""
    rids = _run(py_clean, "Python")
    for code in ("RES001", "RES002", "RES004"):
        assert code not in rids

    ts_clean = """
function makeCtrl() {
  const c = new AbortController();
  c.abort();
  return c.signal;
}
"""
    assert "RES003" not in _run(ts_clean, "TypeScript")

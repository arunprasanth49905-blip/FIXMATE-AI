"""Phase 7.3 tests: Python method arity (PY013), path-aware PY014, PY015, and PY016."""

from app.models.project_file import ProjectFile
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService


def test_py013_methods_static_class_inherited_and_decorator_bailout() -> None:
    graph_svc = ProjectGraphService()
    pf_base = ProjectFile(
        id=1, project_id=1, relative_path="base.py", language="Python", size_bytes=100, status="active"
    )
    pf_use = ProjectFile(
        id=2, project_id=1, relative_path="use.py", language="Python", size_bytes=100, status="active"
    )
    base_src = (
        "def custom_dec(fn):\n    return fn\n\n"
        "class Base:\n"
        "    def __init__(self, x: int) -> None:\n        self.x = x\n"
        "    def base_method(self, a: int, b: int) -> int:\n        return a + b + self.x\n\n"
        "class Service(Base):\n"
        "    @staticmethod\n"
        "    def add(a: int, b: int) -> int:\n        return a + b\n"
        "    @classmethod\n"
        "    def build(cls, name: str) -> 'Service':\n        return cls(1)\n"
        "    @custom_dec\n"
        "    def wrapped(self, a: int) -> int:\n        return a\n"
    )
    use_src = (
        "from base import Service\n"
        "def run() -> int:\n"
        "    svc = Service(1)\n"
        "    _ = svc.base_method(1, 2)        # ok\n"
        "    _ = Service.add(1, 2)            # ok\n"
        "    _ = Service.build('ok')          # ok\n"
        "    _ = svc.wrapped(1, 2, 3)         # custom decorator -> skipped\n"
        "    _ = svc.base_method(1)           # PY013 missing b\n"
        "    _ = Service.add(1)               # PY013 missing b\n"
        "    _ = Service.build()              # PY013 missing name\n"
        "    return 0\n"
    )
    findings_by_id, _ = graph_svc.analyze_dependencies(
        [pf_base, pf_use], {1: base_src, 2: use_src}, is_full_project=True
    )
    py013 = [f for f in findings_by_id.get(2, []) if f.rule_id == "PY013"]
    assert len(py013) == 3
    assert [f.line_start for f in py013] == [8, 9, 10]


def test_py014_path_aware_branches_early_returns_and_loops() -> None:
    svc = StaticAnalysisService()

    # Positive: assigned in one branch only -> PY014; assigned only inside loop -> PY014
    bug_src = (
        "def cond_missing(flag: bool) -> int:\n"
        "    if flag:\n"
        "        x = 1\n"
        "    return x\n\n"
        "def loop_missing(items: list[int]) -> int:\n"
        "    for it in items:\n"
        "        last = it\n"
        "    return last\n"
    )
    findings, parse_failed = svc.analyze_file("Python", bug_src)
    assert parse_failed is False
    py014 = [f for f in findings if f.rule_id == "PY014"]
    assert len(py014) == 2

    # Negative: early return in one branch, both branches assign, try/except both assign
    clean_src = (
        "def early_ret(flag: bool) -> int:\n"
        "    if flag:\n"
        "        return 0\n"
        "    else:\n"
        "        val = 5\n"
        "    return val\n\n"
        "def both_assign(flag: bool) -> int:\n"
        "    if flag:\n"
        "        res = 1\n"
        "    else:\n"
        "        res = 2\n"
        "    return res\n\n"
        "def try_assign() -> int:\n"
        "    try:\n"
        "        out = 10\n"
        "    except ValueError:\n"
        "        out = 20\n"
        "    return out\n"
    )
    clean_findings, parse_failed2 = svc.analyze_file("Python", clean_src)
    assert parse_failed2 is False
    assert not any(f.rule_id == "PY014" for f in clean_findings)


def test_py011_unreachable_code_positive_and_negative() -> None:
    svc = StaticAnalysisService()
    bug_src = (
        "def after_ret() -> int:\n"
        "    return 1\n"
        "    x = 2\n"
        "    return x\n\n"
        "def after_exhaustive_if(flag: bool) -> int:\n"
        "    if flag:\n"
        "        return 1\n"
        "    else:\n"
        "        raise ValueError('bad')\n"
        "    return 0\n\n"
        "def after_break(items: list[int]) -> int:\n"
        "    for i in items:\n"
        "        break\n"
        "        _ = i\n"
        "    return 0\n"
    )
    findings, _ = svc.analyze_file("Python", bug_src)
    py011 = [f for f in findings if f.rule_id == "PY011"]
    assert len(py011) == 3

    clean_src = (
        "def valid_if(flag: bool) -> int:\n"
        "    if flag:\n"
        "        return 1\n"
        "    return 2\n"
    )
    clean_findings, _ = svc.analyze_file("Python", clean_src)
    assert not any(f.rule_id == "PY011" for f in clean_findings)


def test_py015_unawaited_coroutines_positive_and_negative() -> None:
    svc = StaticAnalysisService()
    bug_src = (
        "async def work() -> int:\n    return 1\n\n"
        "class Runner:\n"
        "    async def step(self) -> int:\n        return 2\n"
        "    async def go(self) -> int:\n"
        "        work()\n"
        "        self.step()\n"
        "        return await self.step()\n"
    )
    findings, _ = svc.analyze_file("Python", bug_src)
    py015 = [f for f in findings if f.rule_id == "PY015"]
    assert len(py015) == 2

    clean_src = (
        "import asyncio\n"
        "async def work() -> int:\n    return 1\n\n"
        "def factory():\n"
        "    return work()\n\n"
        "async def ok() -> int:\n"
        "    t = asyncio.create_task(work())\n"
        "    _ = t\n"
        "    return await work()\n"
    )
    clean_findings, _ = svc.analyze_file("Python", clean_src)
    assert not any(f.rule_id == "PY015" for f in clean_findings)

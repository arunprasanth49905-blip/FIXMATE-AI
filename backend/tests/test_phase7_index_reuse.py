"""Phase 7.1.1 tests: request-scoped ModuleIndex reuse, isolation, and compatibility."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.services.symbol_index_service import SymbolIndexService


def test_selected_file_analysis_indexes_each_target_and_neighbor_once(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "p711_reuse"
    proj_dir.mkdir()
    (proj_dir / "n1.py").write_text("def f1(a: int) -> int:\n    return a + 1\n", encoding="utf-8")
    (proj_dir / "n2.py").write_text("def f2(a: int) -> int:\n    return a + 2\n", encoding="utf-8")
    (proj_dir / "unused_other.py").write_text("def other():\n    return 0\n", encoding="utf-8")
    (proj_dir / "t1.py").write_text("from n1 import f1\ndef r1() -> int:\n    return f1(1)\n", encoding="utf-8")
    (proj_dir / "t2.py").write_text("from n2 import f2\ndef r2() -> int:\n    return f2()\n", encoding="utf-8")
    (proj_dir / "t3.py").write_text(
        "from n1 import f1\nfrom n2 import f2\ndef r3() -> int:\n    return f1(1) + f2(2)\n",
        encoding="utf-8",
    )

    pid = client.post(
        "/api/v1/projects", json={"name": "p711-reuse", "root_path": str(proj_dir)}
    ).json()["id"]
    client.post(f"/api/v1/projects/{pid}/scan-files")
    files = {f["relative_path"]: f["id"] for f in client.get(f"/api/v1/projects/{pid}/files").json()}

    orig_build = SymbolIndexService.build_module_index
    indexed_paths: list[str] = []

    def tracked_build(self: SymbolIndexService, pf, src: str):
        indexed_paths.append(pf.relative_path)
        return orig_build(self, pf, src)

    with patch.object(SymbolIndexService, "build_module_index", tracked_build):
        res = client.post(
            f"/api/v1/projects/{pid}/analyze",
            json={"use_gemini": False, "file_ids": [files["t1.py"], files["t2.py"], files["t3.py"]]},
        )

    assert res.status_code == 201
    run = res.json()
    assert run["status"] == "completed"
    # 3 targets + 2 direct neighbors = 5 distinct files, each indexed exactly once (not 8)
    assert len(indexed_paths) == 5
    assert sorted(indexed_paths) == ["n1.py", "n2.py", "t1.py", "t2.py", "t3.py"]

    findings = client.get(f"/api/v1/analyses/{run['id']}/findings").json()
    assert len(findings) == 1
    assert findings[0]["rule_id"] == "PY013"
    assert findings[0]["relative_path"] == "t2.py"


def test_repeated_requests_and_cross_project_isolation_no_stale_cache(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_a = workspace_dir / "p711_proj_a"
    proj_b = workspace_dir / "p711_proj_b"
    proj_a.mkdir()
    proj_b.mkdir()

    (proj_a / "mod.py").write_text("def calc(a: int) -> int:\n    return a\n", encoding="utf-8")
    (proj_a / "app.py").write_text("from mod import calc\ndef go() -> int:\n    return calc()\n", encoding="utf-8")

    (proj_b / "mod.py").write_text("def calc() -> int:\n    return 1\n", encoding="utf-8")
    (proj_b / "app.py").write_text("from mod import calc\ndef go() -> int:\n    return calc()\n", encoding="utf-8")

    pid_a = client.post("/api/v1/projects", json={"name": "p711-a", "root_path": str(proj_a)}).json()["id"]
    pid_b = client.post("/api/v1/projects", json={"name": "p711-b", "root_path": str(proj_b)}).json()["id"]
    client.post(f"/api/v1/projects/{pid_a}/scan-files")
    client.post(f"/api/v1/projects/{pid_b}/scan-files")

    files_a = {f["relative_path"]: f["id"] for f in client.get(f"/api/v1/projects/{pid_a}/files").json()}
    files_b = {f["relative_path"]: f["id"] for f in client.get(f"/api/v1/projects/{pid_b}/files").json()}

    # Project A has PY013; Project B with identical filenames has 0 findings (no cross-project leakage)
    run_a1 = client.post(
        f"/api/v1/projects/{pid_a}/analyze", json={"use_gemini": False, "file_ids": [files_a["app.py"]]}
    ).json()
    run_b1 = client.post(
        f"/api/v1/projects/{pid_b}/analyze", json={"use_gemini": False, "file_ids": [files_b["app.py"]]}
    ).json()
    assert [f["rule_id"] for f in client.get(f"/api/v1/analyses/{run_a1['id']}/findings").json()] == ["PY013"]
    assert client.get(f"/api/v1/analyses/{run_b1['id']}/findings").json() == []

    # Modify Project A mod.py so calc() takes 0 args; next request must not use stale cached index
    (proj_a / "mod.py").write_text("def calc() -> int:\n    return 2\n", encoding="utf-8")
    client.post(f"/api/v1/projects/{pid_a}/scan-files")
    run_a2 = client.post(
        f"/api/v1/projects/{pid_a}/analyze", json={"use_gemini": False, "file_ids": [files_a["app.py"]]}
    ).json()
    assert client.get(f"/api/v1/analyses/{run_a2['id']}/findings").json() == []


def test_full_project_and_unreadable_neighbor_partial_status_preserved(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "p711_partial"
    proj_dir.mkdir()
    (proj_dir / "dep.py").write_text("def ok_sym() -> int:\n    return 1\n", encoding="utf-8")
    (proj_dir / "entry.py").write_text(
        "from dep import missing_sym\ndef run():\n    return missing_sym\n", encoding="utf-8"
    )

    pid = client.post(
        "/api/v1/projects", json={"name": "p711-partial", "root_path": str(proj_dir)}
    ).json()["id"]
    client.post(f"/api/v1/projects/{pid}/scan-files")
    files = {f["relative_path"]: f["id"] for f in client.get(f"/api/v1/projects/{pid}/files").json()}

    # Make indexed neighbor unreadable (binary) before selected-file analysis
    (proj_dir / "dep.py").write_bytes(b"\x00\x01\x02")
    sel_run = client.post(
        f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False, "file_ids": [files["entry.py"]]}
    ).json()
    assert sel_run["status"] == "partial"
    assert "dep.py" in (sel_run["error_message"] or "")

    # Restore valid dep.py; full-project analysis indexes each readable file at most once
    (proj_dir / "dep.py").write_text("def ok_sym() -> int:\n    return 1\n", encoding="utf-8")
    client.post(f"/api/v1/projects/{pid}/scan-files")

    orig_build = SymbolIndexService.build_module_index
    full_indexed: list[str] = []

    def tracked_full(self: SymbolIndexService, pf, src: str):
        full_indexed.append(pf.relative_path)
        return orig_build(self, pf, src)

    with patch.object(SymbolIndexService, "build_module_index", tracked_full):
        full_run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()

    assert full_run["status"] == "completed"
    assert sorted(full_indexed) == ["dep.py", "entry.py"]
    assert sorted(
        f["rule_id"] for f in client.get(f"/api/v1/analyses/{full_run['id']}/findings").json()
    ) == ["GRAPH003", "GRAPH004"]

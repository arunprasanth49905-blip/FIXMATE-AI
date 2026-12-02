"""API tests for Phase 2 database-backed Projects, Analyses, Findings, and Repairs."""

from pathlib import Path
from fastapi.testclient import TestClient


def test_project_crud_and_constraints(client: TestClient, workspace_dir: Path) -> None:
    proj_dir = workspace_dir / "sample-api"
    proj_dir.mkdir(parents=True, exist_ok=True)
    other_dir = workspace_dir / "another-path"
    other_dir.mkdir(parents=True, exist_ok=True)

    # Create
    create_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "sample-api",
            "root_path": str(proj_dir),
            "language": "Python",
            "description": "Test project",
        },
    )
    assert create_resp.status_code == 201
    project = create_resp.json()
    project_id = project["id"]
    assert project["name"] == "sample-api"
    assert project["status"] == "active"

    # Duplicate name -> 409
    dup_resp = client.post(
        "/api/v1/projects",
        json={"name": "sample-api", "root_path": str(other_dir)},
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["error"]["code"] == "CONFLICT"

    # Invalid empty name -> 422
    invalid_resp = client.post(
        "/api/v1/projects",
        json={"name": "", "root_path": "D:/repos/bad"},
    )
    assert invalid_resp.status_code == 422

    # List & Get
    list_resp = client.get("/api/v1/projects")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    get_resp = client.get(f"/api/v1/projects/{project_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == project_id

    # Update
    patch_resp = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"status": "archived", "description": "Updated"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "archived"

    # Delete
    del_resp = client.delete(f"/api/v1/projects/{project_id}")
    assert del_resp.status_code == 204

    # Missing -> 404
    missing_resp = client.get(f"/api/v1/projects/{project_id}")
    assert missing_resp.status_code == 404


def test_analysis_finding_repair_workflow_and_overview(
    client: TestClient, workspace_dir: Path
) -> None:
    target_dir = workspace_dir / "repair-target"
    target_dir.mkdir(parents=True, exist_ok=True)

    project = client.post(
        "/api/v1/projects",
        json={"name": "repair-target", "root_path": str(target_dir)},
    ).json()
    project_id = project["id"]

    # Register file metadata
    file_resp = client.post(
        f"/api/v1/projects/{project_id}/files",
        json={"relative_path": "src/app.py", "language": "Python", "size_bytes": 420},
    )
    assert file_resp.status_code == 201
    file_id = file_resp.json()["id"]

    # Duplicate file path -> 409
    dup_file = client.post(
        f"/api/v1/projects/{project_id}/files",
        json={"relative_path": "src/app.py", "size_bytes": 100},
    )
    assert dup_file.status_code == 409

    # Create & update analysis
    analysis_resp = client.post(
        "/api/v1/analyses",
        json={"project_id": project_id, "trigger_source": "manual"},
    )
    assert analysis_resp.status_code == 201
    analysis_id = analysis_resp.json()["id"]

    upd_analysis = client.patch(
        f"/api/v1/analyses/{analysis_id}",
        json={"status": "completed", "total_files_scanned": 1, "summary": "Scan done"},
    )
    assert upd_analysis.status_code == 200
    assert upd_analysis.json()["completed_at"] is not None

    # Create finding
    finding_resp = client.post(
        f"/api/v1/analyses/{analysis_id}/findings",
        json={
            "project_file_id": file_id,
            "title": "Division by zero risk",
            "description": "Denominator may be zero.",
            "severity": "high",
            "line_start": 42,
            "line_end": 44,
        },
    )
    assert finding_resp.status_code == 201
    finding_id = finding_resp.json()["id"]

    # Create repair -> creates initial repair_history
    repair_resp = client.post(
        f"/api/v1/findings/{finding_id}/repairs",
        json={
            "summary": "Guard denominator != 0",
            "patch_diff": "--- a/src/app.py\n+++ b/src/app.py",
            "notes": "Initial proposal",
        },
    )
    assert repair_resp.status_code == 201
    repair_id = repair_resp.json()["id"]

    # Update repair status -> appends repair_history
    upd_repair = client.patch(
        f"/api/v1/repairs/{repair_id}",
        json={"status": "applied", "verified_by_tests": True, "notes": "Tests passed"},
    )
    assert upd_repair.status_code == 200
    assert upd_repair.json()["status"] == "applied"

    history_resp = client.get(f"/api/v1/repairs/{repair_id}/history")
    assert history_resp.status_code == 200
    history = history_resp.json()
    assert len(history) == 2
    assert history[0]["new_status"] == "proposed"
    assert history[1]["previous_status"] == "proposed"
    assert history[1]["new_status"] == "applied"

    # Overview reflects real DB counts
    overview_resp = client.get("/api/v1/system/overview")
    assert overview_resp.status_code == 200
    overview = overview_resp.json()
    assert overview["total_projects"] == 1
    assert overview["total_analyses"] == 1
    assert overview["total_open_findings"] == 1
    assert overview["total_repairs"] == 1
    assert len(overview["recent_analyses"]) == 1

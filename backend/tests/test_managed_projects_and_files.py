"""Tests for managed workspace allocation, file creation, and source file upload."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.exceptions import AppException


def test_create_project_without_root_path_allocates_unique_managed_workspace(
    client: TestClient, workspace_dir: Path
) -> None:
    resp1 = client.post(
        "/api/v1/projects",
        json={"name": "Alpha Service", "language": "Python", "description": "Managed 1"},
    )
    resp2 = client.post(
        "/api/v1/projects",
        json={"name": "Beta Service", "language": "TypeScript", "description": "Managed 2"},
    )
    assert resp1.status_code == 201
    assert resp2.status_code == 201

    p1 = resp1.json()
    p2 = resp2.json()
    assert p1["root_path"] != p2["root_path"]
    assert Path(p1["root_path"]).is_dir()
    assert Path(p2["root_path"]).is_dir()
    assert Path(p1["root_path"]).is_relative_to(workspace_dir.resolve())
    assert Path(p2["root_path"]).is_relative_to(workspace_dir.resolve())
    assert p1["file_count"] == 0


def test_managed_file_creation_security_and_analysis_integration(
    client: TestClient,
) -> None:
    p1 = client.post(
        "/api/v1/projects",
        json={"name": "Managed App", "language": "Python"},
    ).json()
    p2 = client.post(
        "/api/v1/projects",
        json={"name": "Isolated App", "language": "Python"},
    ).json()

    # Create valid nested file
    c1 = client.post(
        f"/api/v1/projects/{p1['id']}/files/create",
        json={"relative_path": "utils/helper.py", "content": "def f(x=[]):\n    return x\n"},
    )
    assert c1.status_code == 201
    f1 = c1.json()
    assert f1["relative_path"] == "utils/helper.py"
    assert f1["language"] == "Python"
    assert Path(p1["root_path"], "utils", "helper.py").is_file()

    # Duplicate file rejected (409)
    dup = client.post(
        f"/api/v1/projects/{p1['id']}/files/create",
        json={"relative_path": "utils/helper.py", "content": "x = 1"},
    )
    assert dup.status_code == 409

    # Traversal rejected (400)
    trav = client.post(
        f"/api/v1/projects/{p1['id']}/files/create",
        json={"relative_path": "../escape.py", "content": "x = 1"},
    )
    assert trav.status_code == 400

    # Protected file rejected (403)
    prot = client.post(
        f"/api/v1/projects/{p1['id']}/files/create",
        json={"relative_path": ".env", "content": "SECRET=1"},
    )
    assert prot.status_code == 403

    # Unsupported extension rejected (400)
    bad_ext = client.post(
        f"/api/v1/projects/{p1['id']}/files/create",
        json={"relative_path": "binary.exe", "content": "abc"},
    )
    assert bad_ext.status_code == 400

    # Project isolation: cannot read or delete p1's file via p2
    iso_read = client.get(f"/api/v1/projects/{p2['id']}/files/{f1['id']}/content")
    assert iso_read.status_code == 404
    iso_del = client.delete(f"/api/v1/projects/{p2['id']}/files/{f1['id']}")
    assert iso_del.status_code == 404

    # Project list reflects real file_count
    projects = {p["id"]: p for p in client.get("/api/v1/projects").json()}
    assert projects[p1["id"]]["file_count"] == 1
    assert projects[p2["id"]]["file_count"] == 0

    # Existing Code Analysis works directly on created file
    analysis = client.post(
        f"/api/v1/projects/{p1['id']}/analyze",
        json={"use_gemini": False},
    )
    assert analysis.status_code == 201
    assert analysis.json()["total_files_scanned"] == 1
    assert analysis.json()["total_findings"] >= 1


def test_managed_file_upload_validation_and_refresh(client: TestClient) -> None:
    proj = client.post(
        "/api/v1/projects",
        json={"name": "Upload Target", "language": "TypeScript"},
    ).json()
    pid = proj["id"]

    upload_resp = client.post(
        f"/api/v1/projects/{pid}/files/upload",
        json={
            "files": [
                {"relative_path": "src/index.ts", "content": "export const x = 1;\n"},
                {"relative_path": "README.md", "content": "# Upload Target\n"},
                {"relative_path": "../evil.ts", "content": "bad"},
                {"relative_path": ".env", "content": "KEY=123"},
            ]
        },
    )
    assert upload_resp.status_code == 201
    data = upload_resp.json()
    assert data["uploaded_count"] == 2
    assert data["skipped_count"] == 2
    assert len(data["errors"]) == 2

    files = client.get(f"/api/v1/projects/{pid}/files").json()
    assert {f["relative_path"] for f in files} == {"src/index.ts", "README.md"}

    content_resp = client.get(f"/api/v1/projects/{pid}/files/{files[0]['id']}/content")
    assert content_resp.status_code == 200


def test_workspace_cleanup_on_project_db_failure(
    client: TestClient, workspace_dir: Path
) -> None:
    resp1 = client.post("/api/v1/projects", json={"name": "dup-name"})
    assert resp1.status_code == 201
    existing_dirs = {p.name for p in workspace_dir.iterdir()}

    # Duplicate project name -> DB 409 -> newly created managed dir must be cleaned up
    resp2 = client.post("/api/v1/projects", json={"name": "dup-name"})
    assert resp2.status_code == 409
    after_dirs = {p.name for p in workspace_dir.iterdir()}
    assert after_dirs == existing_dirs


def test_file_and_upload_cleanup_on_db_failure_preserves_existing(
    client: TestClient,
) -> None:
    proj = client.post("/api/v1/projects", json={"name": "cleanup-proj"}).json()
    pid = proj["id"]
    root = Path(proj["root_path"])

    # Pre-existing file must NEVER be deleted during failed upload cleanup
    pre_resp = client.post(
        f"/api/v1/projects/{pid}/files/create",
        json={"relative_path": "keep.py", "content": "x = 1\n"},
    )
    assert pre_resp.status_code == 201
    assert (root / "keep.py").is_file()

    # Simulate DB commit failure during create_managed_file
    with patch(
        "app.services.domain_service._commit_or_raise",
        side_effect=AppException("DB fail", code="DATABASE_ERROR", status_code=500),
    ):
        fail_create = client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "orphan.py", "content": "y = 2\n"},
        )
    assert fail_create.status_code == 500
    assert not (root / "orphan.py").exists()
    assert (root / "keep.py").is_file()

    # Simulate DB commit failure during multi-file upload
    with patch(
        "app.services.domain_service._commit_or_raise",
        side_effect=AppException("DB fail", code="DATABASE_ERROR", status_code=500),
    ):
        fail_upload = client.post(
            f"/api/v1/projects/{pid}/files/upload",
            json={
                "files": [
                    {"relative_path": "u1.py", "content": "a = 1\n"},
                    {"relative_path": "u2.py", "content": "b = 2\n"},
                ]
            },
        )
    assert fail_upload.status_code == 500
    assert not (root / "u1.py").exists()
    assert not (root / "u2.py").exists()
    assert (root / "keep.py").is_file()


def test_delete_file_success_and_rollback_on_unlink_error(client: TestClient) -> None:
    proj = client.post("/api/v1/projects", json={"name": "del-proj"}).json()
    pid = proj["id"]

    f_resp = client.post(
        f"/api/v1/projects/{pid}/files/create",
        json={"relative_path": "temp.py", "content": "z = 3\n"},
    ).json()
    fid = f_resp["id"]

    # If unlink fails with OSError, DB record must remain active
    with patch.object(Path, "unlink", side_effect=OSError("Locked")):
        fail_del = client.delete(f"/api/v1/projects/{pid}/files/{fid}")
    assert fail_del.status_code == 500
    assert client.get(f"/api/v1/projects/{pid}/files/{fid}/content").status_code == 200

    # Normal delete succeeds
    ok_del = client.delete(f"/api/v1/projects/{pid}/files/{fid}")
    assert ok_del.status_code == 204
    assert client.get(f"/api/v1/projects/{pid}/files/{fid}/content").status_code == 404


def test_upload_utf8_byte_and_aggregate_limits(client: TestClient) -> None:
    proj = client.post("/api/v1/projects", json={"name": "limits-proj"}).json()
    pid = proj["id"]

    # Multi-byte UTF-8 string whose char count < max_file_size_bytes (512KB) but UTF-8 bytes > 512KB
    # 'é' is 2 bytes in UTF-8: 270_000 chars = 540_000 bytes > 524_288
    oversized_utf8 = "é" * 270000
    per_file_resp = client.post(
        f"/api/v1/projects/{pid}/files/upload",
        json={"files": [{"relative_path": "big.py", "content": oversized_utf8}]},
    )
    assert per_file_resp.status_code == 201
    assert per_file_resp.json()["uploaded_count"] == 0
    assert per_file_resp.json()["skipped_count"] == 1

    # Aggregate upload > max_upload_total_bytes (2 MB) rejected with 400 UPLOAD_TOO_LARGE
    chunk = "a" * 450000
    agg_resp = client.post(
        f"/api/v1/projects/{pid}/files/upload",
        json={
            "files": [
                {"relative_path": f"f{i}.py", "content": chunk}
                for i in range(6)
            ]
        },
    )
    assert agg_resp.status_code == 400
    assert agg_resp.json()["error"]["code"] == "UPLOAD_TOO_LARGE"

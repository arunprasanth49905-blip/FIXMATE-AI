"""Tests for PUT /api/v1/projects/{id}/files/{fid}/content (Project Code Editor Save API)."""

import hashlib
from pathlib import Path
from types import SimpleNamespace
import stat
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.exceptions import AppException


def test_update_python_js_ts_files_and_sha256_metadata(client: TestClient) -> None:
    proj = client.post(
        "/api/v1/projects",
        json={"name": "editor-proj", "language": "Python"},
    ).json()
    pid = proj["id"]

    for fname, initial, updated, lang in [
        ("main.py", "print(1)\n", "print(2)\n", "Python"),
        ("app.js", "const a = 1;\n", "const a = 2;\n", "JavaScript"),
        ("program.ts", "export const x: number = 1;\n", "export const x: number = 2;\n", "TypeScript"),
    ]:
        created = client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": fname, "content": initial},
        ).json()
        fid = created["id"]

        loaded = client.get(f"/api/v1/projects/{pid}/files/{fid}/content").json()
        expected_hash = hashlib.sha256(initial.encode("utf-8")).hexdigest()
        assert loaded["sha256_hash"] == expected_hash

        saved = client.put(
            f"/api/v1/projects/{pid}/files/{fid}/content",
            json={"content": updated, "expected_sha256": expected_hash},
        )
        assert saved.status_code == 200
        body = saved.json()
        assert body["id"] == fid
        assert body["language"] == lang
        assert body["content"] == updated
        assert body["sha256_hash"] == hashlib.sha256(updated.encode("utf-8")).hexdigest()
        assert body["size_bytes"] == len(updated.encode("utf-8"))

    # No duplicate ProjectFile records created
    assert len(client.get(f"/api/v1/projects/{pid}/files").json()) == 3


def test_update_file_validation_security_and_isolation(client: TestClient) -> None:
    p1 = client.post("/api/v1/projects", json={"name": "ed-p1"}).json()
    p2 = client.post("/api/v1/projects", json={"name": "ed-p2"}).json()

    f1 = client.post(
        f"/api/v1/projects/{p1['id']}/files/create",
        json={"relative_path": "code.py", "content": "x = 1\n"},
    ).json()

    # Cross-project update rejected (404)
    cross = client.put(
        f"/api/v1/projects/{p2['id']}/files/{f1['id']}/content",
        json={"content": "x = 2\n", "expected_sha256": f1["sha256_hash"]},
    )
    assert cross.status_code == 404

    # Binary / null-byte content rejected (400)
    null_resp = client.put(
        f"/api/v1/projects/{p1['id']}/files/{f1['id']}/content",
        json={"content": "x = 1\x00", "expected_sha256": f1["sha256_hash"]},
    )
    assert null_resp.status_code == 400
    assert null_resp.json()["error"]["code"] == "BINARY_FILE_FORBIDDEN"

    # Oversized content (> 512 KB) rejected (400)
    big_resp = client.put(
        f"/api/v1/projects/{p1['id']}/files/{f1['id']}/content",
        json={"content": "a" * 600000, "expected_sha256": f1["sha256_hash"]},
    )
    assert big_resp.status_code == 400
    assert big_resp.json()["error"]["code"] == "FILE_TOO_LARGE"

    # Symlink/reparse-point protection during update
    target_path = Path(p1["root_path"]) / "code.py"
    real_lstat = __import__("os").lstat

    def fake_lstat(path_arg, *args, **kwargs):
        if str(path_arg).lower() == str(target_path).lower():
            return SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_file_attributes=0)
        return real_lstat(path_arg, *args, **kwargs)

    with patch("app.services.path_security.os.lstat", side_effect=fake_lstat):
        sym_resp = client.put(
            f"/api/v1/projects/{p1['id']}/files/{f1['id']}/content",
            json={"content": "x = 9\n", "expected_sha256": f1["sha256_hash"]},
        )
    assert sym_resp.status_code == 403
    assert sym_resp.json()["error"]["code"] == "SYMLINK_FORBIDDEN"


def test_stale_edit_conflict_and_db_failure_rollback(client: TestClient) -> None:
    proj = client.post("/api/v1/projects", json={"name": "cas-proj"}).json()
    pid = proj["id"]
    f = client.post(
        f"/api/v1/projects/{pid}/files/create",
        json={"relative_path": "app.py", "content": "v1\n"},
    ).json()
    fid = f["id"]

    # Stale expected_sha256 -> 409 STALE_FILE_CONFLICT
    stale = client.put(
        f"/api/v1/projects/{pid}/files/{fid}/content",
        json={"content": "v2\n", "expected_sha256": "0" * 64},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "STALE_FILE_CONFLICT"

    # DB commit failure restores previous file bytes on disk
    loaded = client.get(f"/api/v1/projects/{pid}/files/{fid}/content").json()
    with patch(
        "app.services.domain_service._commit_or_raise",
        side_effect=AppException("DB fail", code="DATABASE_ERROR", status_code=500),
    ):
        db_fail = client.put(
            f"/api/v1/projects/{pid}/files/{fid}/content",
            json={"content": "corrupted_unsaved\n", "expected_sha256": loaded["sha256_hash"]},
        )
    assert db_fail.status_code == 500

    reloaded = client.get(f"/api/v1/projects/{pid}/files/{fid}/content").json()
    assert reloaded["content"] == "v1\n"


def test_mandatory_expected_sha256_concurrency_validation(client: TestClient) -> None:
    proj = client.post("/api/v1/projects", json={"name": "mandatory-sha-proj"}).json()
    pid = proj["id"]
    created = client.post(
        f"/api/v1/projects/{pid}/files/create",
        json={"relative_path": "main.py", "content": "count = 1\n"},
    ).json()
    fid = created["id"]
    initial_hash = created["sha256_hash"]

    # 1. Missing expected_sha256 (omitted or null) -> 422
    missing_resp = client.put(
        f"/api/v1/projects/{pid}/files/{fid}/content",
        json={"content": "count = 2\n"},
    )
    assert missing_resp.status_code == 422

    null_hash_resp = client.put(
        f"/api/v1/projects/{pid}/files/{fid}/content",
        json={"content": "count = 2\n", "expected_sha256": None},
    )
    assert null_hash_resp.status_code == 422

    # 2. Invalid SHA256 format -> 422
    for bad_hash in ["abc123", "z" * 64, " " * 64, f"{initial_hash}0"]:
        bad_resp = client.put(
            f"/api/v1/projects/{pid}/files/{fid}/content",
            json={"content": "count = 2\n", "expected_sha256": bad_hash},
        )
        assert bad_resp.status_code == 422

    # 3. Direct service call with missing/invalid hash -> AppException 422 INVALID_SHA256
    from app.services.domain_service import DomainService

    with client.app.state.session_factory() as db:
        for invalid_hash in [None, "", "not-a-sha256", "g" * 64]:
            try:
                DomainService.update_project_file_content(
                    db,
                    pid,
                    fid,
                    SimpleNamespace(content="count = 2\n", expected_sha256=invalid_hash),
                    settings=client.app.state.settings,
                    path_security=client.app.state.path_security,
                )
                raise AssertionError("Expected AppException for invalid expected_sha256")
            except AppException as exc:
                assert exc.status_code == 422
                assert exc.code == "INVALID_SHA256"

    # 4. Correct SHA256 (case-insensitive hex) saves in place without changing file ID
    saved = client.put(
        f"/api/v1/projects/{pid}/files/{fid}/content",
        json={"content": "count = 2\n", "expected_sha256": initial_hash.upper()},
    )
    assert saved.status_code == 200
    saved_body = saved.json()
    assert saved_body["id"] == fid
    assert saved_body["content"] == "count = 2\n"
    expected_new_hash = hashlib.sha256(b"count = 2\n").hexdigest()
    assert saved_body["sha256_hash"] == expected_new_hash

    # 5. Using the now-stale initial hash returns 409 STALE_FILE_CONFLICT and preserves saved content & ID
    stale_resp = client.put(
        f"/api/v1/projects/{pid}/files/{fid}/content",
        json={"content": "count = 3\n", "expected_sha256": initial_hash},
    )
    assert stale_resp.status_code == 409
    assert stale_resp.json()["error"]["code"] == "STALE_FILE_CONFLICT"

    after_stale = client.get(f"/api/v1/projects/{pid}/files/{fid}/content").json()
    assert after_stale["id"] == fid
    assert after_stale["content"] == "count = 2\n"
    assert after_stale["sha256_hash"] == expected_new_hash

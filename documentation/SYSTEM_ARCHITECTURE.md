# FIXMATE AI — System Architecture (Phase 2)

## High-Level Architecture

```
+-----------------------------------+     HTTP/JSON (CORS: localhost:5173)     +---------------------------------------+
|   Frontend (React 19 + Vite)      | ---------------------------------------> |   Backend (FastAPI, Port 8001)        |
|   - Dashboard, Projects, Settings | <--------------------------------------- |   - /api/v1/{health,system,projects,  |
|   - Typed API Client              |                                          |     analyses,findings,repairs}        |
+-----------------------------------+                                          +-------------------+-------------------+
                                                                                                   |
                                                      +--------------------------------------------+--------------------+
                                                      |                                                                 |
                                                      v                                                                 v
                                       +------------------------------+                                  +------------------------------+
                                       | SQLAlchemy 2.0 + Alembic     |                                  | GeminiService                |
                                       | - Engine + SessionLocal      |                                  | (google-genai SDK)           |
                                       | - backend/fixmate.db         |                                  +------------------------------+
                                       +------------------------------+
```

## SQLAlchemy 2.0 & Session Lifecycle
- **Engine (`create_db_engine`)**: Configured for `sqlite:///D:/FIXMATE-AI/backend/fixmate.db` with `check_same_thread=False`, `timeout=15.0`, and `PRAGMA foreign_keys=ON` enforced on every connection.
- **Session Factory (`create_session_factory`)**: `sessionmaker(autoflush=False, autocommit=False, expire_on_commit=False)`.
- **FastAPI Dependency (`get_db`)**: Yields one `Session` per HTTP request, rolls back on unhandled exceptions, and closes the session in `finally`.

## Domain Model Relationships
- `Project` `1 -> N` `ProjectFile` (unique `(project_id, relative_path)`, cascade delete)
- `Project` `1 -> N` `CodeAnalysis` (cascade delete)
- `CodeAnalysis` `1 -> N` `BugFinding` (cascade delete; optional `SET NULL` link to `ProjectFile`)
- `BugFinding` `1 -> N` `Repair` (cascade delete)
- `Repair` `1 -> N` `RepairHistory` (cascade delete, automatic audit entries on creation and status changes)
- `SystemMetadata` (key-value table preserving Phase 1 `schema_version`)

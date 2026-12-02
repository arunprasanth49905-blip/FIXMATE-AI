# FIXMATE AI — System Architecture (Phase 1)

## High-Level Architecture

```
+-----------------------------------+        HTTP/JSON (CORS: localhost:5173)        +-----------------------------------+
|   Frontend (React 19 + Vite)      |  ------------------------------------------->  |   Backend (FastAPI, Port 8001)    |
|   Port 5173                       |  <-------------------------------------------  |   /api/v1                         |
|   - Typed API Client              |                                                |   - Health & System Routers       |
|   - Dashboard & Settings Views    |                                                |   - Centralized Exception Handler |
+-----------------------------------+                                                |   - Secret-Redacting Logger       |
                                                                                     +-----------------+-----------------+
                                                                                                       |
                                                                              +------------------------+------------------------+
                                                                              |                                                 |
                                                                              v                                                 v
                                                                 +-------------------------+                       +-------------------------+
                                                                 |  SQLite Database        |                       |  GeminiService          |
                                                                 |  (fixmate.db)           |                       |  (google-genai SDK)     |
                                                                 +-------------------------+                       +-------------------------+
```

## Backend Structure (`backend/app/`)
- `main.py`: FastAPI app factory (`create_app`), lifespan management, CORS middleware, and router mounting.
- `core/config.py`: `Settings` via `pydantic-settings`, loading `backend/.env` with safe defaults.
- `core/logging.py`: Centralized stdout logger with `SecretRedactionFilter` to mask API keys.
- `core/exceptions.py`: Global handlers for `AppException`, `HTTPException`, `RequestValidationError`, and unhandled exceptions.
- `core/database.py`: SQLite initialization (`init_db`) and health check (`check_db_health`).
- `services/gemini_service.py`: `GeminiService` wrapping `google-genai` for configuration reporting (`get_status`) and explicit connectivity testing (`test_connection`).
- `api/v1/health.py`: `GET /api/v1/health`.
- `api/v1/system.py`: `GET /api/v1/system/info`, `GET /api/v1/system/ai-status`, `POST /api/v1/system/ai-test`.

## Frontend Structure (`frontend/src/`)
- `api/client.ts`: Typed fetch client using `VITE_API_BASE_URL` (defaulting to `http://localhost:8001/api/v1`).
- `types/api.ts`: TypeScript interfaces matching backend Pydantic schemas.
- `components/`: `Sidebar`, `TopBar`, `DashboardView`, `SettingsView`, `ComingSoonView`.
- `App.tsx`: Top-level state management for health, system info, AI status, AI test execution, and navigation.

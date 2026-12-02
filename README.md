# FIXMATE AI

**AI-Based Software Bug Detection and Autonomous Code Repair — Phase 1 & Phase 2**

FIXMATE AI is a modular developer platform built with FastAPI, SQLAlchemy 2.0, Alembic, SQLite, Google Gemini (`google-genai` SDK), and a React 19 + TypeScript + Vite developer dashboard.

## Implemented Capabilities

### Phase 1 (Foundation)
- Modular FastAPI backend (`backend/`) with Pydantic Settings, secret-redacting logging, structured exception handling, and CORS restricted to `http://localhost:5173`
- Google Gemini integration (`backend/app/services/gemini_service.py`) with server-side `GEMINI_API_KEY` and on-demand connectivity testing
- Light-themed React 19 + TypeScript + Vite developer dashboard (`frontend/`)

### Phase 2 (Database Architecture, Domain Models & API Integration)
- **SQLAlchemy 2.0 & Alembic (`backend/app/db/`, `backend/alembic/`)**: Typed ORM engine, `sessionmaker`, per-request `get_db` dependency, `PRAGMA foreign_keys=ON`, and non-destructive Alembic migrations on canonical `backend/fixmate.db`
- **Domain Models (`backend/app/models/`)**: `SystemMetadata`, `Project`, `ProjectFile`, `CodeAnalysis`, `BugFinding`, `Repair`, `RepairHistory`
- **Database-Backed APIs (`backend/app/api/v1/`)**: Full CRUD and relational endpoints for `/api/v1/projects`, `/api/v1/analyses`, `/api/v1/findings`, `/api/v1/repairs`, and `/api/v1/system/overview`
- **Frontend Integration**: Live Projects management view (`ProjectsView.tsx`) and real database overview counts on the Dashboard

## Quick Start

See [documentation/SETUP_GUIDE.md](documentation/SETUP_GUIDE.md) for setup, Alembic migrations, SQLite backup/recovery, and test commands.

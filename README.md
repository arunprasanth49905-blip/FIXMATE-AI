# FIXMATE AI

**AI-Based Software Bug Detection and Autonomous Code Repair — Phase 1 (Foundation)**

FIXMATE AI is a modular developer platform built with a FastAPI backend, SQLite persistence foundation, Google Gemini (`google-genai` SDK) integration, and a React 19 + TypeScript + Vite developer dashboard.

## Phase 1 Implemented Features

- **FastAPI Backend (`backend/`)**:
  - Pydantic Settings configuration (`backend/app/core/config.py`)
  - Centralized logging with secret redaction (`backend/app/core/logging.py`)
  - Structured exception handling (`backend/app/core/exceptions.py`)
  - SQLite initialization and health checks (`backend/app/core/database.py`)
  - CORS restricted to `http://localhost:5173`
  - Versioned API endpoints (`/api/v1/health`, `/api/v1/system/info`, `/api/v1/system/ai-status`, `/api/v1/system/ai-test`)
- **Google Gemini Service (`backend/app/services/gemini_service.py`)**:
  - Uses the official `google-genai` SDK
  - Server-side `GEMINI_API_KEY` only (never exposed in responses or logs)
  - Configurable `GEMINI_MODEL`
  - Graceful startup without an API key
  - On-demand connectivity testing with structured error classification
- **Developer Dashboard (`frontend/`)**:
  - Light-themed React 19 + TypeScript + Vite dashboard
  - Live backend connectivity indicator, system info, and SQLite status
  - Gemini status display and interactive connectivity test button
  - Honest empty states for Phase 2 modules (Projects, Code Analysis, Bug Detection, Code Repairs, Analytics, History)
  - Loading, error, and retry states

## Quick Start

See [documentation/SETUP_GUIDE.md](documentation/SETUP_GUIDE.md) for full setup, run, and testing instructions.

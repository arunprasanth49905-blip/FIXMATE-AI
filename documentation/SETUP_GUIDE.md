# FIXMATE AI — Setup Guide

## Prerequisites
- **Python**: 3.13.7+
- **Node.js**: 20+ and npm

## 1. Backend Setup & Database Migrations

```powershell
cd D:\FIXMATE-AI\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Run Alembic migrations (safe and non-destructive on existing `fixmate.db`):

```powershell
cd D:\FIXMATE-AI\backend
.\.venv\Scripts\alembic.exe upgrade head
```

Start the backend server on port `8001`:

```powershell
cd D:\FIXMATE-AI\backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

## 2. Frontend Setup

```powershell
cd D:\FIXMATE-AI\frontend
npm.cmd install
copy .env.example .env
npm.cmd run dev
```

Frontend runs at `http://localhost:5173`.

## 3. SQLite Backup & Recovery Procedure

**Create a consistent online backup (Python):**
```powershell
cd D:\FIXMATE-AI
backend\.venv\Scripts\python.exe -c "import sqlite3; s=sqlite3.connect('backend/fixmate.db'); d=sqlite3.connect('backups/fixmate_manual_backup.db'); s.backup(d); d.close(); s.close()"
```

**Restore from backup (with backend stopped):**
1. Stop `uvicorn`.
2. Copy the verified backup file over `backend/fixmate.db`.
3. Run `alembic upgrade head` if needed and restart `uvicorn`.

## 4. Automated Testing & Build Commands

**Backend (`pytest`):**
```powershell
$env:PYTHONPATH="backend"; backend\.venv\Scripts\python.exe -m pytest backend\tests -v
```

**Frontend (`vitest`, TypeScript, production build):**
```powershell
cd D:\FIXMATE-AI\frontend
npm.cmd test
.\node_modules\.bin\tsc.cmd -b
npm.cmd run build
```

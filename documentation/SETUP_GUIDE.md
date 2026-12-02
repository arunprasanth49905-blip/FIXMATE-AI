# FIXMATE AI — Setup Guide

## Prerequisites
- **Python**: 3.13.7+
- **Node.js**: 20+ (verified on v24.19.0) and npm

## 1. Backend Setup

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Optional: Edit `backend/.env` and set `GEMINI_API_KEY` and `GEMINI_MODEL` if you want to run live Gemini connectivity tests. The backend starts and passes health checks even when `GEMINI_API_KEY` is empty.

Run the backend server on port `8001`:

```powershell
.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload
```

## 2. Frontend Setup

```powershell
cd frontend
npm install
copy .env.example .env
npm run dev
```

The frontend runs on `http://localhost:5173`.

## 3. Running Automated Tests

**Backend tests:**
```powershell
backend\.venv\Scripts\python.exe -m pytest backend/tests -v
```

**Frontend tests:**
```powershell
npm --prefix frontend test
```

**Frontend production build:**
```powershell
npm --prefix frontend run build
```

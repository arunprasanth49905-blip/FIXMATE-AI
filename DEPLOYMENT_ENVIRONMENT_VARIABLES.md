# FIXMATE AI — Deployment Environment Variables

## 1. Backend Environment Variables (Render Web Service)

All backend variables are server-side only. Never expose them via `VITE_` variables or commit `.env` files to Git.

| Variable | Local Development | Production (Render) | Secret? | Notes |
| --- | --- | --- | --- | --- |
| `APP_ENV` | `development` | `production` | No | Controls runtime environment label |
| `DEBUG` | `false` | `false` | No | Keep `false` in production |
| `HOST` | `0.0.0.0` | `0.0.0.0` | No | Bind address |
| `PORT` | `8001` | Injected by Render (`$PORT`) | No | Do not hardcode in Render start command |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | `["https://<your-vercel-app>.vercel.app"]` | No | Restrict to exact Vercel origin(s) |
| `LOG_LEVEL` | `INFO` | `INFO` | No | Logging verbosity |
| `DATABASE_URL` | `sqlite:///./fixmate.db` | `sqlite:///./fixmate.db` *(or disk path)* | No* | Free Render disk is ephemeral |
| `GEMINI_API_KEY` | Optional local key | Set in Render Dashboard | **Yes** | Server-only secret (`sync: false`) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | `gemini-2.5-flash` | No | Default Gemini model |
| `GEMINI_TIMEOUT_SECONDS` | `15` | `15` | No | Bounded 1–120s |
| `ALLOWED_WORKSPACE_ROOTS` | `["./workspaces"]` | `["/opt/render/project/src/workspaces"]` | No | Workspace containment roots |
| `MAX_SCAN_FILES` | `2000` | `2000` | No | Scan file cap |
| `MAX_FILE_SIZE_BYTES` | `524288` | `524288` | No | `512 KiB` per-file limit |
| `MAX_ANALYSIS_TOTAL_BYTES` | `4194304` | `4194304` | No | `4 MiB` aggregate analysis limit |

## 2. Frontend Environment Variables (Vercel)

Variables prefixed with `VITE_` are embedded into the public client bundle at build time. Never place `GEMINI_API_KEY`, database URLs, or private keys here.

| Variable | Local Development | Production (Vercel) | Secret? | Notes |
| --- | --- | --- | --- | --- |
| `VITE_API_BASE_URL` | `http://localhost:8001/api/v1` | `https://<your-render-service>.onrender.com/api/v1` | No | Must include `/api/v1` suffix |

# FIXMATE AI — Deployment Environment Variables

## 1. Backend Environment Variables (Render Web Service)

All backend variables are server-side only. Never expose them via `VITE_` variables or commit `.env` files to Git. Changing any environment variable on Render requires a service restart/redeploy.

| Variable | Required | Secret? | Local Development | Cloud Demo (Render Free + Supabase Free) | Purpose & Notes |
| --- | --- | --- | --- | --- | --- |
| `APP_ENV` | Required | No | `development` | `production` | Enables production cookie (`Secure`), CORS, JWT secret, and Swagger restrictions |
| `DEBUG` | Required | No | `false` | `false` | Keep `false` in production |
| `HOST` | Optional | No | `0.0.0.0` | `0.0.0.0` | Bind address |
| `PORT` | Optional | No | `8001` | Injected by Render (`$PORT`) | Do not hardcode in Render start command |
| `CORS_ORIGINS` | Required | No | `["http://localhost:5173"]` | `["https://<your-vercel-app>.vercel.app"]` | Explicit frontend origin(s); `*` is rejected in production |
| `LOG_LEVEL` | Optional | No | `INFO` | `INFO` | Logging verbosity |
| `DATABASE_URL` | Required | **Yes** | `sqlite:///./fixmate.db` | `postgresql://postgres.<ref>:<pw>@aws-0-<region>.pooler.supabase.com:5432/postgres` | Supabase **Session Pooler** URI (port `5432`, `*.pooler.supabase.com`, IPv4-compatible for Render Free & Alembic); TLS (`sslmode=require`) enforced (`sync: false`) |
| `STORAGE_BACKEND` | Required | No | `local` | `supabase` | `local` uses local `workspaces/`; `supabase` syncs project files to private Supabase Storage |
| `SUPABASE_URL` | Required (`supabase`) | No | Leave unset | `https://<your-project-ref>.supabase.co` | Supabase project URL (`sync: false`) |
| `SUPABASE_SERVICE_ROLE_KEY` | Required (`supabase`) | **Yes** | Leave unset | Set in Render Dashboard (`sync: false`) | Server-only Supabase service-role key; never expose to browser |
| `SUPABASE_STORAGE_BUCKET` | Optional | No | `fixmate-workspaces` | `fixmate-workspaces` | Private Supabase Storage bucket name |
| `JWT_SECRET_KEY` | **Required (prod)** | **Yes** | Optional (ephemeral dev key) | Set in Render Dashboard (`sync: false`) | 32+ byte random HS256 signing secret; startup fails in `production` if unset |
| `JWT_ALGORITHM` | Optional | No | `HS256` | `HS256` | JWT signing algorithm |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | Optional | No | `60` | `60` | Access token lifetime (5–1440 min) |
| `GEMINI_API_KEY` | Optional (for AI) | **Yes** | Optional local key | Set in Render Dashboard (`sync: false`) | Server-only Gemini API key; static analysis works if unset |
| `GEMINI_MODEL` | Optional | No | `gemini-2.5-flash` | `gemini-2.5-flash` | Default Gemini model |
| `GEMINI_TIMEOUT_SECONDS` | Optional | No | `15` | `15` | Bounded 1–120s |
| `ALLOWED_WORKSPACE_ROOTS` | Required (prod) | No | Leave unset (`<repo>/workspaces`) | `["/opt/render/project/src/workspaces"]` | Ephemeral local hydration workspace root on Render |
| `ADMIN_EMAIL` | Optional | No | `admin@fixmate.local` | `admin@fixmate.local` | Single-administrator bootstrap email |
| `ADMIN_PASSWORD` | Optional | **Yes** | Leave unset; use CLI | Optional initial bootstrap only | Use `python -m app.cli.reset_admin_password` for interactive password setup |
| `ADMIN_FULL_NAME` | Optional | No | `System Administrator` | `System Administrator` | Bootstrap administrator display name |
| `MAX_SCAN_FILES` | Optional | No | `2000` | `2000` | Scan file cap |
| `MAX_FILE_SIZE_BYTES` | Optional | No | `524288` | `524288` | `512 KiB` per-file limit |
| `MAX_ANALYSIS_TOTAL_BYTES` | Optional | No | `4194304` | `4194304` | `4 MiB` aggregate analysis limit |

## 2. Frontend & Proxy Environment Variables (Vercel Hobby)

Changing Vercel environment variables requires a Vercel redeploy. Never place `GEMINI_API_KEY`, `JWT_SECRET_KEY`, `DATABASE_URL`, or `SUPABASE_SERVICE_ROLE_KEY` in `VITE_*` variables.

| Variable | Required | Secret? | Local Development | Cloud Demo (Vercel) | Purpose & Notes |
| --- | --- | --- | --- | --- | --- |
| `RENDER_API_URL` | **Required (Vercel)** | No | Not used locally | `https://<your-render-service>.onrender.com` | Server-side target for Vercel same-origin `/api/v1/*` proxy (`api/proxy.js`) |
| `VITE_API_BASE_URL` | Optional | No | Optional (`http://localhost:8001/api/v1` default) | Leave unset (defaults to `/api/v1`) | Browser API base; production rejects `localhost` URLs |

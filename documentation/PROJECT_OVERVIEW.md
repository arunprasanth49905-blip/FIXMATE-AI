# FIXMATE AI — Project Overview

## Vision
FIXMATE AI is designed to automate software bug detection, root-cause diagnostics, and test-verified autonomous code repair using Google Gemini models.

## Phased Delivery Plan

### Phase 1: Foundation (Current)
Phase 1 establishes the core platform infrastructure and diagnostic visibility:
- Modular FastAPI backend on port `8001` with API versioning (`/api/v1`)
- Pydantic Settings environment management and centralized logging with secret redaction
- SQLite database foundation (`system_metadata` table and health verification)
- Dedicated Google Gemini integration service using the official `google-genai` SDK
- Light-themed React 19 + TypeScript + Vite developer dashboard on port `5173`
- Real-time backend health monitoring and on-demand Gemini connectivity testing
- Automated backend (`pytest`) and frontend (`vitest`) test suites

### Phase 2+: Planned Future Modules (Not Yet Implemented)
The following modules appear in the dashboard navigation as **Coming Soon** and are reserved for future phases:
- **Projects**: Repository registration and workspace indexing
- **Code Analysis**: Static and AI-assisted code inspection
- **Bug Detection**: Automated defect localization and severity classification
- **Code Repairs**: Autonomous patch generation and diff review
- **Analytics**: Real metrics computed from completed scans and repairs
- **History**: Audit logs of past analyses and applied patches

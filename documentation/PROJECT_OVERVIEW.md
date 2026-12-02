# FIXMATE AI — Project Overview

## Vision
FIXMATE AI automates software bug detection, root-cause diagnostics, and test-verified autonomous code repair using Google Gemini models.

## Phased Delivery Plan

### Phase 1: Foundation (Complete)
- Modular FastAPI backend on port `8001` (`/api/v1`)
- Pydantic Settings environment management and centralized secret-redacting logging
- Google Gemini `google-genai` SDK integration and explicit connectivity diagnostics
- React 19 + TypeScript + Vite developer dashboard on port `5173`

### Phase 2: Database Architecture, Domain Models & API Integration (Complete)
- SQLAlchemy 2.0 typed ORM foundation (`backend/app/db/base.py`, `backend/app/db/session.py`)
- Alembic migration pipeline (`backend/alembic/`) preserving existing Phase 1 `system_metadata`
- 7 normalized domain models: `SystemMetadata`, `Project`, `ProjectFile`, `CodeAnalysis`, `BugFinding`, `Repair`, `RepairHistory`
- Service-layer CRUD (`backend/app/services/domain_service.py`) and REST endpoints for Projects, ProjectFiles, CodeAnalyses, BugFindings, Repairs, RepairHistory, and System Overview
- Frontend `Projects` management view and live database overview integration

### Phase 3+: Planned Future Modules (Not Yet Implemented)
- **Code Analysis & Bug Detection Engines**: Automated AST/static + Gemini-powered defect scanning
- **Autonomous Code Repair Engine**: Automated patch generation and test-verified diff application
- **Analytics & History Views**: Historical trend visualizations and repair audit dashboards

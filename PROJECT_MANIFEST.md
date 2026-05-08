# Project Manifest

## Application

Customer Voice Analytics is a local VOC analysis system built with FastAPI, SQLite, SSE, and Streamlit.

## Startup Files

- `start_project.cmd` starts backend and frontend in separate cmd windows.
- `start_backend.cmd` starts FastAPI at `http://127.0.0.1:8000`.
- `start_frontend.cmd` starts Streamlit at `http://127.0.0.1:8501`.

## Main Entrypoints

- Backend app: `backend/app/main.py`
- Frontend home: `frontend/Home.py`
- Import page: `frontend/pages/01_import.py`
- Dashboard page: `frontend/pages/02_dashboard.py`
- Report page: `frontend/pages/03_report.py`

## Core Services

- Import and cleaning pipeline: `backend/app/services/import_pipeline_service.py`
- Classification rules: `backend/app/services/classification_rules.py`
- Classification dictionary: `backend/app/services/classification_rules.json`
- Dashboard API service: `backend/app/services/dashboard_service.py`
- Report metrics service: `backend/app/services/report_service.py`
- Report insight service: `backend/app/services/report_insight_service.py`
- Report export service: `backend/app/services/report_export_service.py`

## Frontend Utilities

- API client: `frontend/utils/api_client.py`
- Page theme and shared CSS: `frontend/utils/page_style.py`
- Notification center: `frontend/utils/notification_center.py`
- Field catalog: `frontend/utils/field_catalog.py`

## Data and Output Paths

- SQLite database: `data/voc_analytics.db`
- Import uploads: `output/import_uploads`
- Import state: `output/import_state`
- Import results: `output/import_results`
- Report exports: `exports/report_exports`

## Source Tree

```text
backend/
  __init__.py
  app/
    main.py
    __init__.py
    api/
      __init__.py
      v1/
        api.py
        __init__.py
        endpoints/
          dashboard.py
          data.py
          health.py
          imports.py
          report.py
          __init__.py
    core/
      config.py
      import_task_store.py
      progress_store.py
      __init__.py
    db/
      field_catalog.py
      init_db.py
      models.py
      session.py
      __init__.py
    schemas/
      report.py
    services/
      classification_rules.json
      classification_rules.py
      dashboard_service.py
      data_service.py
      import_pipeline_service.py
      import_service.py
      notification_service.py
      report_export_service.py
      report_insight_service.py
      report_service.py
      text_ai_service.py
      __init__.py
frontend/
  Home.py
  __init__.py
  pages/
    01_import.py
    02_dashboard.py
    03_report.py
    __init__.py
  utils/
    api_client.py
    config.py
    field_catalog.py
    notification_center.py
    page_style.py
    __init__.py
docs/
  manual_smoke_checklist.md
tests/
  test_backend_smoke.py
  test_task_services.py
```

## Current UI Notes

- Report heatmap tables use pure HTML/CSS and do not require `matplotlib`.
- Shared page styling follows the Verdana Health design system in `DESIGN.md` and `frontend/utils/page_style.py`.
- Streamlit extra components are declared in `requirements.txt`.

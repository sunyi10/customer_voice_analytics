from fastapi import APIRouter

from backend.app.api.v1.endpoints import dashboard, data, health, imports, report

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(health.router)
api_router.include_router(imports.router)
api_router.include_router(data.router)
api_router.include_router(dashboard.router)
api_router.include_router(report.router)

from __future__ import annotations

from importlib import import_module

import pytest


APP_IMPORT_CANDIDATES = [("backend.app.main", "app"), ("backend.main", "app"), ("app.main", "app"), ("main", "app")]


def load_app():
    last_error = None
    for module_name, attr_name in APP_IMPORT_CANDIDATES:
        try:
            module = import_module(module_name)
            return getattr(module, attr_name)
        except Exception as exc:  # pragma: no cover
            last_error = exc
    raise RuntimeError(f"Unable to import FastAPI app from candidates: {APP_IMPORT_CANDIDATES}") from last_error


@pytest.fixture(scope="session")
def app():
    return load_app()


def test_openapi_contains_core_routes(app):
    schema = app.openapi()
    paths = schema.get("paths", {})
    expected_paths = [
        "/api/v1/import/upload",
        "/api/v1/import/confirm",
        "/api/v1/import/progress/{task_id}",
        "/api/v1/data/raw",
        "/api/v1/data/cleaned",
        "/api/v1/data/sentiment-compare",
        "/api/v1/import/tasks",
        "/api/v1/dashboard/filter-options",
        "/api/v1/dashboard/overview",
        "/api/v1/dashboard/positive",
        "/api/v1/dashboard/negative",
        "/api/v1/dashboard/product-ranking",
        "/api/v1/dashboard/store-detail/{store}",
        "/api/v1/dashboard/category-detail/{cat}",
        "/api/v1/dashboard/product-detail/{product}",
        "/api/v1/dashboard/drilldown/nps-segment",
        "/api/v1/dashboard/drilldown/store-touchpoint/{store}",
        "/api/v1/dashboard/drilldown/supplier/{supplier}",
        "/api/v1/dashboard/analysis/trend",
        "/api/v1/dashboard/analysis/comparison",
        "/api/v1/dashboard/analysis/correlation",
        "/api/v1/dashboard/analysis/cohort",
        "/api/v1/dashboard/analysis/text-deep",
        "/api/v1/report/key-metrics",
        "/api/v1/report/typical-reviews",
        "/api/v1/report/generate-insights",
        "/api/v1/report/insights-progress",
        "/api/v1/report/export",
        "/api/v1/report/download/{task_id}",
        "/api/v1/report/insights-detail",
        "/api/v1/report/notifications/recent",
        "/api/v1/report/notifications/stream",
    ]
    missing = [path for path in expected_paths if path not in paths]
    assert not missing, f"Missing OpenAPI routes: {missing}"


def test_openapi_contains_expected_http_methods(app):
    schema = app.openapi()
    paths = schema.get("paths", {})
    assert "post" in paths["/api/v1/import/upload"]
    assert "get" in paths["/api/v1/dashboard/overview"]
    assert "post" in paths["/api/v1/report/generate-insights"]
    assert "post" in paths["/api/v1/report/export"]
    assert "get" in paths["/api/v1/report/download/{task_id}"]


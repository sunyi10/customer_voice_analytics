from __future__ import annotations

from importlib import import_module


SERVICE_IMPORT_CANDIDATES = {
    "notification_service": ["backend.app.services.notification_service"],
    "report_insight_service": ["backend.app.services.report_insight_service"],
    "report_export_service": ["backend.app.services.report_export_service"],
}


def load_module(name: str):
    last_error = None
    for candidate in SERVICE_IMPORT_CANDIDATES[name]:
        try:
            return import_module(candidate)
        except Exception as exc:  # pragma: no cover
            last_error = exc
    raise RuntimeError(f"Unable to import module for {name}") from last_error


def test_notification_service_records_recent_items():
    module = load_module("notification_service")
    event = module.push_notification("success", "测试通知", "这是一个测试事件", source="tests")
    recent = module.list_recent_notifications(limit=5)
    assert recent
    assert any(item["id"] == event["id"] for item in recent)


def test_insight_task_creation_defaults_are_initialized():
    module = load_module("report_insight_service")
    task_id = module.create_task(start_date=None, end_date=None, channels=None, region=None, store_name=None, business_type=None, member_levels=None, ai_eval_type=None)
    task = module.get_task(task_id)
    assert task is not None
    assert task["task_id"] == task_id
    assert task["total_steps"] == 8


def test_export_task_creation_defaults_are_initialized():
    module = load_module("report_export_service")
    task_id = module.create_export_task(export_format="csv", insight_task_id=None, start_date=None, end_date=None, channels=None, region=None, store_name=None, business_type=None, member_levels=None, ai_eval_type=None)
    task = module.get_export_task(task_id)
    assert task is not None
    assert task["task_id"] == task_id
    assert task["format"] == "csv"


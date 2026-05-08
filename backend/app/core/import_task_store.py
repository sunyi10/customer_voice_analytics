import json
import os
from datetime import date, datetime


def _base_dir() -> str:
    path = os.path.join(os.getcwd(), "output", "import_state")
    os.makedirs(path, exist_ok=True)
    return path


def _task_file(task_id: str) -> str:
    return os.path.join(_base_dir(), f"{task_id}.json")


def _jsonable(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def load_task_state(task_id: str) -> dict:
    path = _task_file(task_id)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def save_task_state(task_id: str, payload: dict) -> dict:
    normalized = {key: _jsonable(value) for key, value in payload.items()}
    normalized["task_id"] = task_id
    with open(_task_file(task_id), "w", encoding="utf-8") as fh:
        json.dump(normalized, fh, ensure_ascii=False, indent=2)
    return normalized


def merge_task_state(task_id: str, payload: dict) -> dict:
    merged = load_task_state(task_id)
    merged.update(payload)
    merged["task_id"] = task_id
    return save_task_state(task_id, merged)


def list_task_states() -> list[dict]:
    items = []
    for name in os.listdir(_base_dir()):
        if not name.endswith(".json"):
            continue
        task_id = name[:-5]
        state = load_task_state(task_id)
        if state:
            items.append(state)
    items.sort(key=lambda item: str(item.get("updated_at") or item.get("created_at") or ""), reverse=True)
    return items

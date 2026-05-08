import importlib
import json
import os
import pkgutil
import re
from threading import Thread
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ....core.import_task_store import list_task_states, load_task_state, merge_task_state
from ....core.progress_store import PROGRESS_STORE

router = APIRouter(prefix="/import", tags=["import"])


def _load_callable(module_names: list[str], func_name: str):
    last_error = None
    for module_name in module_names:
        try:
            module = importlib.import_module(module_name)
            func = getattr(module, func_name, None)
            if callable(func):
                return func
        except Exception as exc:  # pragma: no cover
            last_error = exc
    raise RuntimeError(f"Unable to load {func_name}: {last_error}")


def _load_get_db():
    for module_name in (
        "backend.app.db",
        "backend.app.db.session",
        "backend.app.db.database",
        "backend.app.db.deps",
    ):
        try:
            module = importlib.import_module(module_name)
            func = getattr(module, "get_db", None)
            if callable(func):
                return func
        except Exception:
            continue
    raise ImportError("cannot import get_db from backend.app.db*")


def _load_model(model_name: str):
    checked = set()
    for module_name in (
        "backend.app.models",
        "backend.app.db.models",
        "backend.app.db.model",
        "backend.models",
    ):
        checked.add(module_name)
        try:
            module = importlib.import_module(module_name)
            model = getattr(module, model_name, None)
            if model is not None:
                return model
        except Exception:
            continue

    for package_name in ("backend.app", "backend"):
        try:
            package = importlib.import_module(package_name)
            package_path = getattr(package, "__path__", None)
            if not package_path:
                continue
            for _, module_name, _ in pkgutil.walk_packages(package_path, prefix=package.__name__ + "."):
                if module_name in checked:
                    continue
                checked.add(module_name)
                try:
                    module = importlib.import_module(module_name)
                    model = getattr(module, model_name, None)
                    if model is not None:
                        return model
                except Exception:
                    continue
        except Exception:
            continue
    return None


get_db = _load_get_db()
ImportTask = _load_model("ImportTask")


def _safe_task_attr(task, name: str, default=None):
    value = getattr(task, name, default)
    return default if value is None else value


def _jsonable(value):
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            return str(value)
    return value


def _serialize_import_task(task) -> dict:
    return {
        "task_id": _safe_task_attr(task, "task_id", _safe_task_attr(task, "id", "")),
        "file_name": _safe_task_attr(task, "file_name", ""),
        "status": _safe_task_attr(task, "status", "pending"),
        "created_at": _jsonable(_safe_task_attr(task, "created_at")),
        "updated_at": _jsonable(_safe_task_attr(task, "updated_at")),
        "progress": _safe_task_attr(task, "progress", 0),
        "current_step": _safe_task_attr(task, "current_step", 0),
        "current_step_name": _safe_task_attr(task, "current_step_name", ""),
        "stats": _safe_task_attr(task, "stats", {}),
        "error_message": _safe_task_attr(task, "error_message", ""),
    }


def _read_progress(task_id: str) -> dict:
    persisted = load_task_state(task_id)
    if persisted:
        return persisted

    for method_name in ("get", "get_task"):
        method = getattr(PROGRESS_STORE, method_name, None)
        if callable(method):
            try:
                value = method(task_id)
                if isinstance(value, dict):
                    return value
            except Exception:
                continue
    return {}


def _write_progress(task_id: str, payload: dict) -> None:
    merged_payload = merge_task_state(task_id, payload)

    for method_name in ("set", "publish", "update_task", "update"):
        method = getattr(PROGRESS_STORE, method_name, None)
        if callable(method):
            try:
                method(task_id, merged_payload)
                return
            except TypeError:
                try:
                    method(merged_payload)
                    return
                except Exception:
                    continue
            except Exception:
                continue


async def _parse_confirm_request(request: Request) -> tuple[str, dict]:
    content_type = request.headers.get("content-type", "").lower()
    payload = {}

    if "application/json" in content_type:
        try:
            body = await request.json()
            if isinstance(body, dict):
                payload = body
        except Exception:
            payload = {}
    else:
        try:
            form = await request.form()
            payload = dict(form)
        except Exception:
            raw = (await request.body()).decode("utf-8", errors="ignore")
            payload = {key: values[0] for key, values in parse_qs(raw).items()}

    task_id = payload.get("task_id") or payload.get("id") or payload.get("taskId")
    mapping = payload.get("mapping")
    if mapping is None:
        mapping = payload.get("mapping_json")

    if isinstance(mapping, str):
        try:
            mapping = json.loads(mapping)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail=f"mapping_json 不是合法 JSON: {exc}") from exc

    if mapping is None and isinstance(payload, dict):
        fallback_mapping = {
            key: value
            for key, value in payload.items()
            if key not in {"task_id", "id", "taskId", "mapping", "mapping_json"}
        }
        if fallback_mapping:
            mapping = fallback_mapping

    if not task_id:
        raise HTTPException(status_code=422, detail="缺少 task_id")
    if not isinstance(mapping, dict):
        raise HTTPException(status_code=422, detail="缺少 mapping_json 或 mapping 字典")

    return str(task_id), mapping


def _call_create_upload_task(db: Session, file: UploadFile):
    create_upload_task = _load_callable(
        ["backend.app.services.import_service", "backend.app.services.imports_service"],
        "create_upload_task",
    )

    attempts = [
        lambda: create_upload_task(db, file),
        lambda: create_upload_task(file, db),
        lambda: create_upload_task(db=db, file=file),
    ]
    last_error = None
    for attempt in attempts:
        try:
            return attempt()
        except TypeError as exc:
            last_error = exc
            continue
    raise RuntimeError(f"create_upload_task 调用失败: {last_error}")


def _call_confirm_mapping(db: Session, task_id: str, mapping: dict):
    confirm_mapping = _load_callable(
        ["backend.app.services.import_service", "backend.app.services.imports_service"],
        "confirm_mapping",
    )

    attempts = [
        lambda: confirm_mapping(db, task_id, mapping),
        lambda: confirm_mapping(task_id, mapping, db),
        lambda: confirm_mapping(db=db, task_id=task_id, mapping=mapping),
        lambda: confirm_mapping(db=db, task_id=task_id, mapping_json=mapping),
    ]
    last_error = None
    for attempt in attempts:
        try:
            return attempt()
        except TypeError as exc:
            last_error = exc
            continue
    raise RuntimeError(f"confirm_mapping 调用失败: {last_error}")


def _extract_result_field(result, *names, default=None):
    if isinstance(result, dict):
        for name in names:
            value = result.get(name)
            if value not in (None, ""):
                return value
        return default

    for name in names:
        value = getattr(result, name, None)
        if value not in (None, ""):
            return value
    return default


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "upload.bin")
    return cleaned.strip("._") or "upload.bin"


def _persist_uploaded_file(task_id: str, file_name: str, content: bytes) -> str:
    upload_dir = os.path.join(os.getcwd(), "output", "import_uploads")
    os.makedirs(upload_dir, exist_ok=True)
    stored_name = f"{task_id}_{_safe_filename(file_name)}"
    file_path = os.path.join(upload_dir, stored_name)
    with open(file_path, "wb") as fh:
        fh.write(content)
    return file_path


def _start_pipeline(task_id: str) -> None:
    try:
        runner = _load_callable(["backend.app.services.import_pipeline_service"], "run_import_pipeline")
    except Exception as exc:
        _write_progress(
            task_id,
            {
                "status": "failed",
                "progress": 100,
                "step": 99,
                "step_name": "清洗失败",
                "stats": {},
                "error_message": f"无法启动清洗任务: {exc}",
                "message": f"无法启动清洗任务: {exc}",
                "detail": f"无法启动清洗任务: {exc}",
            },
        )
        raise

    def _run():
        try:
            runner(task_id)
        except Exception as exc:  # pragma: no cover
            _write_progress(
                task_id,
                {
                    "status": "failed",
                    "progress": 100,
                    "step": 99,
                    "step_name": "清洗失败",
                    "stats": {},
                    "error_message": str(exc),
                    "message": str(exc),
                    "detail": str(exc),
                },
            )

    Thread(target=_run, daemon=True).start()


def _build_status_payload(task_id: str, task) -> dict:
    task_payload = _serialize_import_task(task) if task is not None else {"task_id": task_id}
    progress_payload = _read_progress(task_id)

    merged = {
        "task_id": task_payload.get("task_id", task_id) or task_id,
        "status": task_payload.get("status", "pending"),
        "progress": task_payload.get("progress", 0),
        "step": task_payload.get("current_step", 0),
        "step_name": task_payload.get("current_step_name", ""),
        "stats": task_payload.get("stats", {}) or {},
        "error_message": task_payload.get("error_message", ""),
        "message": task_payload.get("error_message", ""),
        "detail": task_payload.get("error_message", ""),
        "file_name": task_payload.get("file_name", ""),
        "created_at": task_payload.get("created_at"),
        "updated_at": task_payload.get("updated_at"),
    }

    if isinstance(progress_payload, dict):
        merged.update({k: v for k, v in progress_payload.items() if v is not None})
        merged.setdefault("message", merged.get("error_message", ""))
        merged.setdefault("detail", merged.get("error_message", ""))

    return merged


def _query_import_task(db: Session, task_id: str):
    if ImportTask is None:
        return None
    task_id_field = getattr(ImportTask, "task_id", None)
    if task_id_field is None:
        return None
    return db.query(ImportTask).filter(task_id_field == task_id).first()


@router.post("/upload")
async def upload_file(file: UploadFile = File(...), db: Session = Depends(get_db)):
    file_bytes = await file.read()
    await file.seek(0)

    try:
        result = _call_create_upload_task(db, file)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"上传失败: {exc}") from exc

    if isinstance(result, dict):
        response = dict(result)
    else:
        response = {
            "task_id": getattr(result, "task_id", ""),
            "status": getattr(result, "status", "uploaded"),
            "file_name": getattr(result, "file_name", getattr(file, "filename", "")),
        }

    task_id = _extract_result_field(response, "task_id", "id", default="")
    file_name = _extract_result_field(response, "file_name", default=getattr(file, "filename", ""))
    file_path = _extract_result_field(
        result,
        "file_path",
        "upload_path",
        "stored_path",
        "temp_file_path",
        "path",
        default=_extract_result_field(
            response,
            "file_path",
            "upload_path",
            "stored_path",
            "temp_file_path",
            "path",
            default="",
        ),
    )

    if task_id:
        if not file_path:
            try:
                file_path = _persist_uploaded_file(task_id, file_name, file_bytes)
            except Exception:
                file_path = ""

        _write_progress(
            task_id,
            {
                "status": response.get("status", "uploaded"),
                "progress": 0,
                "step": 0,
                "step_name": "已上传",
                "stats": {},
                "error_message": "",
                "message": "",
                "detail": "",
                "file_name": file_name,
                "file_path": file_path,
            },
        )

    return response


@router.post("/confirm")
async def confirm_import_mapping(request: Request, db: Session = Depends(get_db)):
    task_id, mapping = await _parse_confirm_request(request)

    try:
        confirmed = _call_confirm_mapping(db, task_id, mapping)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"字段映射确认失败: {exc}") from exc

    _write_progress(
        task_id,
        {
            "status": "processing",
            "progress": 5,
            "step": 1,
            "step_name": "等待清洗",
            "stats": {},
            "error_message": "",
            "message": "",
            "detail": "",
            "mapping_json": mapping,
        },
    )

    try:
        _start_pipeline(task_id)
    except Exception:
        pass

    if isinstance(confirmed, dict):
        response = dict(confirmed)
    else:
        response = {"task_id": task_id, "confirmed": True}

    response.setdefault("task_id", task_id)
    response.setdefault("status", "processing")
    return response


@router.get("/status/{task_id}")
def get_import_status(task_id: str, db: Session = Depends(get_db)):
    task = _query_import_task(db, task_id)
    return _build_status_payload(task_id, task)


@router.get("/progress/{task_id}")
def stream_import_progress(task_id: str):
    def event_stream():
        initial = _read_progress(task_id)
        yield f"data: {json.dumps(initial or {'task_id': task_id}, ensure_ascii=False)}\n\n"
        if initial.get("status") in {"completed", "failed"}:
            return

        # The in-memory queue stores events published before the browser opens
        # the SSE connection. After sending the latest persisted status, replaying
        # that queue would move the UI backwards, e.g. 100% -> step 1.
        streams = getattr(PROGRESS_STORE, "_streams", None)
        if isinstance(streams, dict):
            try:
                streams[task_id].clear()
            except Exception:
                pass

        stream = getattr(PROGRESS_STORE, "stream", None)
        if callable(stream):
            try:
                for item in stream(task_id):
                    yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
                return
            except Exception:
                pass

        subscribe = getattr(PROGRESS_STORE, "subscribe", None)
        if callable(subscribe):
            try:
                for item in subscribe(task_id):
                    yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
            except Exception:
                return

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/tasks")
def get_import_tasks(db: Session = Depends(get_db)):
    if ImportTask is None:
        items = list_task_states()
        return {"items": items, "total": len(items)}

    try:
        query = db.query(ImportTask)
        created_at = getattr(ImportTask, "created_at", None)
        if created_at is not None:
            try:
                query = query.order_by(created_at.desc())
            except Exception:
                pass
        tasks = [_serialize_import_task(task) for task in query.all()]
    except Exception:
        tasks = []

    if tasks:
        for task in tasks:
            task_id = task.get("task_id")
            if task_id:
                task.update(_read_progress(task_id))
        return {"items": tasks, "total": len(tasks)}

    items = list_task_states()
    return {"items": items, "total": len(items)}

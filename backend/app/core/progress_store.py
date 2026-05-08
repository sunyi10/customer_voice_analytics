from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Any, Deque


class ProgressStore:
    def __init__(self) -> None:
        self._latest: dict[str, dict[str, Any]] = {}
        self._streams: dict[str, Deque[dict[str, Any]]] = defaultdict(deque)

    def init_task(self, task_id: str, total_steps: int = 7) -> dict[str, Any]:
        payload = {
            "step": 0,
            "total_steps": total_steps,
            "step_name": "",
            "progress": 0,
            "stats": {},
            "status": "pending",
        }
        self._latest[task_id] = payload
        self._streams[task_id].clear()
        return payload

    def set(self, task_id: str, payload: dict[str, Any]) -> None:
        self._latest[task_id] = payload
        self._streams[task_id].append(payload)

    def publish(self, task_id: str, payload: dict[str, Any]) -> None:
        self.set(task_id, payload)

    def update_task(
        self,
        task_id: str,
        payload: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        current = dict(self.get(task_id))
        if payload:
            current.update(payload)
        if kwargs:
            current.update(kwargs)
        self.set(task_id, current)
        return current

    def update(
        self,
        task_id: str,
        payload: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self.update_task(task_id, payload=payload, **kwargs)

    def get(self, task_id: str) -> dict[str, Any]:
        return self._latest.get(
            task_id,
            {
                "step": 0,
                "total_steps": 7,
                "step_name": "",
                "progress": 0,
                "stats": {},
                "status": "pending",
            },
        )

    def get_task(self, task_id: str) -> dict[str, Any]:
        return self.get(task_id)

    def clear_task(self, task_id: str) -> None:
        self._latest.pop(task_id, None)
        self._streams.pop(task_id, None)

    def stream(self, task_id: str):
        yielded_latest = False
        while True:
            queue = self._streams[task_id]
            if queue:
                payload = queue.popleft()
                yielded_latest = True
                yield payload
                if payload.get("status") in {"completed", "failed"}:
                    break
                continue

            latest = self._latest.get(task_id)
            if latest and not yielded_latest:
                yielded_latest = True
                yield latest
                if latest.get("status") in {"completed", "failed"}:
                    break

            if latest and latest.get("status") in {"completed", "failed"}:
                break

            time.sleep(0.5)

    def subscribe(self, task_id: str):
        return self.stream(task_id)


PROGRESS_STORE = ProgressStore()
progress_store = PROGRESS_STORE

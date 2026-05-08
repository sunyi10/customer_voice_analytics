from __future__ import annotations

import json
import threading
import time
from collections import deque
from datetime import datetime
from typing import Any, Deque, Dict, List, Optional


_LOCK = threading.Lock()
_EVENTS: Deque[Dict[str, Any]] = deque(maxlen=200)
_NEXT_ID = 1


def push_notification(level: str, title: str, message: str, source: str = "system", extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    global _NEXT_ID
    with _LOCK:
        event = {
            "id": _NEXT_ID,
            "level": level,
            "title": title,
            "message": message,
            "source": source,
            "created_at": datetime.utcnow().isoformat(),
            "extra": extra or {},
        }
        _NEXT_ID += 1
        _EVENTS.append(event)
        return dict(event)


def list_recent_notifications(limit: int = 10) -> List[Dict[str, Any]]:
    with _LOCK:
        return [dict(item) for item in list(_EVENTS)[-limit:]][::-1]


def notification_stream(last_id: int = 0):
    current_id = int(last_id or 0)
    heartbeat_at = time.time()
    while True:
        pending: List[Dict[str, Any]] = []
        with _LOCK:
            for event in _EVENTS:
                if int(event["id"]) > current_id:
                    pending.append(dict(event))
        if pending:
            for event in pending:
                current_id = int(event["id"])
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            heartbeat_at = time.time()
        elif time.time() - heartbeat_at >= 15:
            yield ": ping\n\n"
            heartbeat_at = time.time()
        time.sleep(0.5)


import asyncio
import json
import queue
import random
import threading
from datetime import datetime, timezone
from io import BytesIO
from typing import Any

import requests
import websockets
from cbor2 import CBORDecodeError, load

from night_signal.store import NightSignalStore
from night_signal.text import safe_parse_datetime


POST_COLLECTION = "app.bsky.feed.post"


class FirehoseClient:
    def __init__(
        self,
        firehose_url: str,
        repo_base_url: str,
        sample_rate: float,
        store: NightSignalStore,
    ) -> None:
        self.firehose_url = firehose_url
        self.repo_base_url = repo_base_url
        self.sample_rate = sample_rate
        self.store = store
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._queue: queue.Queue[dict[str, str]] = queue.Queue(maxsize=2000)
        self._worker = threading.Thread(target=self._record_worker, daemon=True)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._worker.start()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def _run_loop(self) -> None:
        asyncio.run(self._run_forever())

    async def _run_forever(self) -> None:
        backoff = 1
        while not self._stop_event.is_set():
            try:
                async with websockets.connect(self.firehose_url, max_size=2**20) as ws:
                    backoff = 1
                    async for message in ws:
                        if self._stop_event.is_set():
                            break
                        if isinstance(message, str):
                            continue
                        self._handle_message(message)
            except Exception:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)

    def _handle_message(self, payload: bytes) -> None:
        header, body = self._decode_frame(payload)
        if not body or not isinstance(body, dict):
            return
        ops = body.get("ops")
        if not ops:
            return
        repo = body.get("repo")
        if not repo:
            return
        for op in ops:
            if op.get("action") != "create":
                continue
            path = op.get("path") or ""
            if not path.startswith(f"{POST_COLLECTION}/"):
                continue
            if random.random() >= self.sample_rate:
                continue
            rkey = path.split("/")[-1]
            try:
                self._queue.put_nowait({"repo": repo, "rkey": rkey})
            except queue.Full:
                return

    def _decode_frame(self, payload: bytes) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        try:
            buf = BytesIO(payload)
            header = load(buf)
            body = load(buf)
            if not isinstance(header, dict):
                header = None
            if not isinstance(body, dict):
                body = None
            return header, body
        except (CBORDecodeError, ValueError):
            return None, None

    def _record_worker(self) -> None:
        while not self._stop_event.is_set():
            try:
                task = self._queue.get(timeout=1)
            except queue.Empty:
                continue
            record = self._fetch_record(task["repo"], task["rkey"])
            if record:
                self.store.add(record)
            self._queue.task_done()

    def _fetch_record(self, repo: str, rkey: str) -> dict[str, Any] | None:
        params = {"repo": repo, "collection": POST_COLLECTION, "rkey": rkey}
        try:
            resp = requests.get(self.repo_base_url, params=params, timeout=8)
            if resp.status_code != 200:
                return None
            payload = resp.json()
        except Exception:
            return None
        record = payload.get("value") or {}
        text = record.get("text")
        if not text:
            return None
        created_at = safe_parse_datetime(record.get("createdAt")) or datetime.now(timezone.utc)
        return {
            "text": text,
            "created_at": created_at,
            "uri": payload.get("uri"),
        }

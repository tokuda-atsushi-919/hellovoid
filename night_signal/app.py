import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from night_signal.firehose import FirehoseClient
from night_signal.store import NightSignalStore
from night_signal.text import extract_terms, is_japanese


JST = timezone(timedelta(hours=9))
DEFAULT_SAMPLE_RATE = float(os.environ.get("NIGHT_SIGNAL_SAMPLE_RATE", "0.02"))
DEFAULT_BUFFER_MAX = int(os.environ.get("NIGHT_SIGNAL_BUFFER_MAX", "5000"))
DEFAULT_WINDOW_MIN = int(os.environ.get("NIGHT_SIGNAL_WINDOW_MIN", "20"))
DEFAULT_TOP_LIMIT = int(os.environ.get("NIGHT_SIGNAL_TOP_LIMIT", "10"))
FIREHOSE_URL = os.environ.get(
    "NIGHT_SIGNAL_FIREHOSE_URL",
    "wss://bsky.network/xrpc/com.atproto.sync.subscribeRepos",
)
REPO_BASE_URL = os.environ.get(
    "NIGHT_SIGNAL_REPO_BASE_URL",
    "https://bsky.social/xrpc/com.atproto.repo.getRecord",
)


def _is_night_jst(timestamp: datetime) -> bool:
    local_time = timestamp.astimezone(JST)
    return 0 <= local_time.hour < 4


store = NightSignalStore(max_items=DEFAULT_BUFFER_MAX)
firehose_client = FirehoseClient(
    firehose_url=FIREHOSE_URL,
    repo_base_url=REPO_BASE_URL,
    sample_rate=DEFAULT_SAMPLE_RATE,
    store=store,
)

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup() -> None:
    firehose_client.start()


@app.on_event("shutdown")
def shutdown() -> None:
    firehose_client.stop()


@app.get("/api/night-signal/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/night-signal/latest")
def latest(limit: int = 50) -> dict[str, Any]:
    items = store.latest(limit=limit)
    return {
        "count": len(items),
        "items": items,
    }


@app.get("/api/night-signal/top-terms")
def top_terms(
    window_min: int = DEFAULT_WINDOW_MIN,
    limit: int = DEFAULT_TOP_LIMIT,
    night_only: bool = True,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    since = now - timedelta(minutes=window_min)
    items = store.since(since)
    if night_only:
        items = [item for item in items if _is_night_jst(item["created_at"])]
    terms: dict[str, int] = {}
    for item in items:
        text = item.get("text") or ""
        if not is_japanese(text):
            continue
        for term in extract_terms(text):
            terms[term] = terms.get(term, 0) + 1
    ranked = sorted(terms.items(), key=lambda x: x[1], reverse=True)[:limit]
    return {
        "window_min": window_min,
        "night_only": night_only,
        "count": len(items),
        "terms": [{"term": term, "count": count} for term, count in ranked],
    }

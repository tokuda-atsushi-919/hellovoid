import json
import os
from typing import Any

import requests
from mcp.server.fastmcp import FastMCP


BASE_URL = os.environ.get("NIGHT_SIGNAL_API_BASE_URL", "http://localhost:8080").rstrip("/")
DEFAULT_TIMEOUT = float(os.environ.get("NIGHT_SIGNAL_API_TIMEOUT", "8"))
FASTMCP_HOST = os.environ.get("FASTMCP_HOST", "0.0.0.0")
FASTMCP_PORT = int(os.environ.get("FASTMCP_PORT", "8090"))

mcp = FastMCP(
    "night-signal",
    stateless_http=True,
    json_response=True,
    host=FASTMCP_HOST,
    port=FASTMCP_PORT,
)


def _get_json(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{BASE_URL}{path}"
    try:
        response = requests.get(url, params=params, timeout=DEFAULT_TIMEOUT)
        response.raise_for_status()
        return {"ok": True, "data": response.json()}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "url": url}


@mcp.tool()
def night_signal_latest(limit: int = 50) -> dict[str, Any]:
    return _get_json("/api/night-signal/latest", params={"limit": limit})


@mcp.tool()
def night_signal_top_terms(
    window_min: int = 20,
    limit: int = 10,
    night_only: bool = True,
) -> dict[str, Any]:
    return _get_json(
        "/api/night-signal/top-terms",
        params={
            "window_min": window_min,
            "limit": limit,
            "night_only": night_only,
        },
    )


@mcp.resource("night-signal://latest")
def latest_resource() -> str:
    return json.dumps(night_signal_latest(), ensure_ascii=False)


@mcp.resource("night-signal://top-terms")
def top_terms_resource() -> str:
    return json.dumps(night_signal_top_terms(), ensure_ascii=False)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")

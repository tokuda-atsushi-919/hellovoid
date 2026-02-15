# Hello, Void.

Night-time "pain signals" are visualized as heat, highlighting policy voids and
connecting people to small, concrete actions they can take tonight.

## Architecture

```mermaid
flowchart TD
  subgraph Client
    Web["Web UI<br/>React + Vite + MapLibre + deck.gl"]
  end

  subgraph Backend
    API["FastAPI /api"]
    Seed["Seed Generator"]
    Search["Search Pipeline"]
  end

  subgraph Data
    MCP["Night Signal MCP"]
    Bluesky["Bluesky Firehose"]
    Gemini["Vertex AI Gemini"]
    Discovery["Discovery Engine"]
    Estat["e-Stat"]
    Policy["Policy Catalog JSON"]
  end

  Web -->|/api/search| API --> Search --> Discovery
  Search --> Estat
  Search --> Policy
  API -->|/api/night-seeds| Seed --> MCP --> Bluesky
  Seed -->|fallback| Gemini
  Search --> Gemini

  classDef client fill:#0b1438,stroke:#2f55c6,stroke-width:1.4,color:#e6edff;
  classDef backend fill:#0b1a47,stroke:#2f55c6,stroke-width:1.4,color:#e6edff;
  classDef data fill:#0a1f5c,stroke:#2f55c6,stroke-width:1.4,color:#e6edff;

  class Web client;
  class API,Seed,Search backend;
  class MCP,Bluesky,Gemini,Discovery,Estat,Policy data;
```

## Components

- Web UI: `web/` (React, MapLibre, deck.gl)
- API: `server/app.py` (FastAPI)
- Night Signal: `night_signal/` (Bluesky firehose client + MCP server)
- Policy catalog: `server/data/policy_catalog.json`

## Visualization

- Heatmap uses layered core/halo/mist to express sublimation (heat -> light -> mist).
- Contour rings add resonance without spiking intensity.

## API Endpoints

- `GET /` basic health response
- `GET /api/night-seeds` night-time pain keyword seeds
- `POST /api/search` search + void judgement + heat points + policy match

## Local Dev

### Web

```bash
cd web
npm install
npm run dev
```

Set `VITE_API_BASE_URL` to point at the API (e.g. `http://localhost:8000`).

### API

```bash
uvicorn server.app:app --reload
```

## Configuration (API)

Key environment variables:

- `GOOGLE_CLOUD_PROJECT`
- `VERTEXAI_LOCATION`, `VERTEXAI_MODEL`, `VERTEXAI_EMBEDDING_MODEL`
- `DISCOVERY_ENGINE_LOCATION`, `VOID_ENGINE_ID`, `VOID_DATASTORE_ID`,
  `VOID_COLLECTION_ID`, `VOID_SERVING_CONFIG`
- `ESTAT_API_KEY`
- `NIGHT_SIGNAL_MCP_URL`, `NIGHT_SIGNAL_WINDOW_MIN`, `NIGHT_SIGNAL_TOP_LIMIT`,
  `NIGHT_SIGNAL_NIGHT_ONLY`
- `TOKYO_WARD_STATS_ID`, `TOKYO_WARD_STATS_MAP`
- `PAIN_SCORE_THRESHOLD`
- `ALLOWED_ORIGINS`

## Deployment

Cloud Build configs are in the repo root:

- `cloudbuild.api.yaml`
- `cloudbuild.web.yaml`
- `cloudbuild.night-signal.yaml`
- `cloudbuild.night-signal-mcp.yaml`

Cloud Run services:

- `hellovoid` (web)
- `hellovoid-api` (api)
- `night-signal`
- `night-signal-mcp`

See `PUBLIC_URL.md` for deployed URLs.

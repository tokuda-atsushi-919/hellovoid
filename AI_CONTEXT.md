# AI Context: Hello, Void.

Purpose
- Visualize late-night "pain signals" in Tokyo and reveal policy voids.
- Connect the signal to a small, concrete action users can take tonight.

Repo
- Root: `/Users/tokuda-atsushi/Documents/tokuda-atsushi/hello-void-tokyo`
- Web UI: `web/` (React + Vite + MapLibre + deck.gl)
- API: `server/app.py` (FastAPI)
- Night Signal: `night_signal/` (Bluesky firehose client + MCP server)
- Policy catalog: `server/data/policy_catalog.json`

Key Endpoints
- `GET /` API health
- `GET /api/night-seeds` night pain keywords
- `POST /api/search` void judgement + summary + heat points + policy match

Data Sources
- Bluesky firehose via Night Signal MCP
- Vertex AI Gemini (seed generation, summaries, action text)
- Discovery Engine (content retrieval/citations)
- e-Stat (statistical indicators)
- Policy catalog JSON

Web Behavior Notes
- Map interaction disabled (fixed view).
- Heatmap palette is red -> gold (hope/lantern motif).
- Left panel (Pulse Menu) shows by default; details/controls are toggleable.

Deployment
- Cloud Run services:
  - Web: `hellovoid`
  - API: `hellovoid-api`
- Latest URLs:
  - Web: `https://hellovoid-4omnne6sma-an.a.run.app`
  - API: `https://hellovoid-api-4omnne6sma-an.a.run.app`
- Cloud Build:
  - Web:
    `gcloud builds submit --config cloudbuild.web.yaml --project august-splicer-487123-j2 --substitutions _API_BASE_URL=https://hellovoid-api-4omnne6sma-an.a.run.app .`
  - API:
    `gcloud builds submit --config cloudbuild.api.yaml --project august-splicer-487123-j2 .`
- Deploy:
  - Web:
    `gcloud run deploy hellovoid --image asia-northeast1-docker.pkg.dev/august-splicer-487123-j2/hello-void/hellovoid-web:latest --region asia-northeast1 --project august-splicer-487123-j2 --platform managed --allow-unauthenticated`
  - API:
    `gcloud run deploy hellovoid-api --image asia-northeast1-docker.pkg.dev/august-splicer-487123-j2/hello-void/hellovoid-api:latest --region asia-northeast1 --project august-splicer-487123-j2 --platform managed --allow-unauthenticated`

API Environment Variables (key)
- `GOOGLE_CLOUD_PROJECT`
- `VERTEXAI_LOCATION`, `VERTEXAI_MODEL`, `VERTEXAI_EMBEDDING_MODEL`
- `DISCOVERY_ENGINE_LOCATION`, `VOID_ENGINE_ID`, `VOID_DATASTORE_ID`, `VOID_COLLECTION_ID`, `VOID_SERVING_CONFIG`
- `ESTAT_API_KEY`
- `NIGHT_SIGNAL_MCP_URL`, `NIGHT_SIGNAL_WINDOW_MIN`, `NIGHT_SIGNAL_TOP_LIMIT`, `NIGHT_SIGNAL_NIGHT_ONLY`
- `TOKYO_WARD_STATS_ID`, `TOKYO_WARD_STATS_MAP`
- `PAIN_SCORE_THRESHOLD`
- `ALLOWED_ORIGINS`

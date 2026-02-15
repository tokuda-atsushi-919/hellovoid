import asyncio
import ast
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import pydeck as pdk
import requests
import streamlit as st

JP_REPORT_CPI = "消費者物価指数"
JP_REPORT_WAGES = "毎月勤労統計調査"
JP_REPORT_HOUSEHOLD = "家計調査"

VOID_TOPIC_TO_REPORT = {
    "Prices": JP_REPORT_CPI,
    "Wages": JP_REPORT_WAGES,
    "Household": JP_REPORT_HOUSEHOLD,
}

VOID_TOPIC_HINTS = {
    "Prices": ["物価", "インフレ", "値上げ", "価格"],
    "Wages": ["賃金", "給与", "給料", "所得"],
    "Household": ["家計", "生活費", "家賃", "光熱費"],
}

VOID_WORSE_DIRECTION = {
    "Prices": "higher_is_worse",
    "Wages": "lower_is_worse",
    "Household": "higher_is_worse",
}

SOUL_PROMPT = (
    "You are the subconscious of Tokyo. List 5 emerging, specific social problems "
    "that are NOT yet mainstream news but are hurting people (e.g., specific types "
    "of poverty, addiction, isolation). Output as a Python List."
)
DISPLAY_LABEL_PROMPT = (
    "You are a Japanese UX editor. Rewrite each pain keyword into a short, softened "
    "Japanese label suitable for public UI. Keep the meaning but remove graphic or "
    "shaming wording. Return only a Python list of strings with the same length as "
    "the input list.\n"
    "Input list: {items}"
)

VOID_ACTION_KEYWORDS = [
    "予算",
    "補正",
    "億円",
    "事業",
    "施策",
    "支援",
    "制度",
    "対策",
    "開始",
    "拡充",
    "budget",
    "funding",
    "appropriation",
    "program",
    "policy",
    "initiative",
]

VOID_COLOR_MAP = {
    "BLUE_NEON": [0, 200, 255, 170],
    "RED_MAGENTA": [255, 0, 120, 185],
    "UNKNOWN": [160, 160, 160, 140],
}

AI_PROVIDER_OPTIONS = ["antigravity", "gcp"]


@dataclass
class GovSignal:
    cry_keyword: str
    gov_report_name: str
    gov_stat_value: float | None
    gov_stat_unit: str | None
    gov_stat_direction: str
    gov_worsening: bool | None
    gov_updated_date: str | None
    gov_stat_note: str | None
    gov_error: str | None
    gov_source_url: str | None


@dataclass
class VoidJudgement:
    pain_term: str
    result_count: int | None
    summary: str | None
    void_level: str
    void_color: str
    error: str | None


class StatVerifier:
    def __init__(self, gov_api_key: str, gov_timeout_sec: int) -> None:
        self.gov_api_key = gov_api_key
        self.gov_timeout_sec = gov_timeout_sec

    def _resolve_topic(self, cry_keyword: str, gov_default_topic: str) -> str:
        for void_topic, void_hints in VOID_TOPIC_HINTS.items():
            if any(void_hint in cry_keyword for void_hint in void_hints):
                return void_topic
        return gov_default_topic

    def _fetch_estat_list(self, gov_report_name: str) -> dict[str, Any]:
        void_endpoint = "https://api.e-stat.go.jp/rest/3.0/app/json/getStatsList"
        void_params = {
            "appId": self.gov_api_key,
            "searchWord": gov_report_name,
            "limit": "5",
            "lang": "J",
        }
        void_response = requests.get(void_endpoint, params=void_params, timeout=self.gov_timeout_sec)
        void_response.raise_for_status()
        return void_response.json()

    def _extract_estat_table(self, gov_payload: dict[str, Any]) -> list[dict[str, Any]]:
        gov_list = (
            gov_payload.get("GET_STATS_LIST", {})
            .get("DATALIST_INF", {})
            .get("TABLE_INF", [])
        )
        if isinstance(gov_list, dict):
            return [gov_list]
        if isinstance(gov_list, list):
            return gov_list
        return []

    def _fetch_estat_value(self, gov_stats_id: str) -> dict[str, Any] | None:
        void_endpoint = "https://api.e-stat.go.jp/rest/3.0/app/json/getStatsData"
        void_params = {
            "appId": self.gov_api_key,
            "statsDataId": gov_stats_id,
        }
        void_response = requests.get(void_endpoint, params=void_params, timeout=self.gov_timeout_sec)
        void_response.raise_for_status()
        return void_response.json()

    def _extract_value_rows(self, gov_payload: dict[str, Any]) -> list[dict[str, Any]]:
        gov_value_rows = (
            gov_payload.get("GET_STATS_DATA", {})
            .get("STATISTICAL_DATA", {})
            .get("DATA_INF", {})
            .get("VALUE", [])
        )
        if isinstance(gov_value_rows, dict):
            return [gov_value_rows]
        if isinstance(gov_value_rows, list):
            return gov_value_rows
        return []

    def _extract_latest_values(self, gov_value_rows: list[dict[str, Any]]) -> list[tuple[str | None, float]]:
        void_pairs: list[tuple[str | None, float]] = []
        for gov_row in gov_value_rows:
            void_value_text = gov_row.get("$")
            try:
                void_value_num = float(void_value_text)
            except (TypeError, ValueError):
                continue
            void_time = gov_row.get("@time") or gov_row.get("@TIME") or gov_row.get("@timeCode")
            void_pairs.append((void_time, void_value_num))
        void_pairs = [void_pair for void_pair in void_pairs if void_pair[1] is not None]
        void_pairs.sort(key=lambda x: x[0] or "")
        return void_pairs[-2:] if len(void_pairs) >= 2 else void_pairs

    def _calculate_worsening(
        self,
        gov_topic: str,
        gov_pairs: list[tuple[str | None, float]],
    ) -> tuple[bool | None, float | None]:
        if len(gov_pairs) < 2:
            return None, None
        gov_prev = gov_pairs[-2][1]
        gov_latest = gov_pairs[-1][1]
        gov_direction = VOID_WORSE_DIRECTION.get(gov_topic, "higher_is_worse")
        if gov_direction == "higher_is_worse":
            return gov_latest > gov_prev, gov_latest
        return gov_latest < gov_prev, gov_latest

    def _verify_single_gov(
        self,
        cry_keyword: str,
        gov_topic: str,
        gov_report_name: str,
        gov_stats_id_map: dict[str, str],
    ) -> GovSignal:
        if not self.gov_api_key:
            return GovSignal(
                cry_keyword=cry_keyword,
                gov_report_name=gov_report_name,
                gov_stat_value=None,
                gov_stat_unit=None,
                gov_stat_direction=VOID_WORSE_DIRECTION.get(gov_topic, "higher_is_worse"),
                gov_worsening=None,
                gov_updated_date=None,
                gov_stat_note="ESTAT_API_KEY is missing",
                gov_error="SYSTEM ERROR: GOVERNMENT DISCONNECTED",
                gov_source_url=None,
            )
        try:
            gov_list_payload = self._fetch_estat_list(gov_report_name)
            gov_table_list = self._extract_estat_table(gov_list_payload)
            gov_updated_date = None
            gov_stat_note = None
            gov_stat_value = None
            gov_stat_unit = None
            gov_worsening = None
            if gov_table_list:
                gov_first = gov_table_list[0]
                gov_updated_date = gov_first.get("UPDATED_DATE")
                gov_stat_note = gov_first.get("TITLE") or gov_first.get("STATISTICS_NAME")
            gov_stats_id = gov_stats_id_map.get(gov_topic)
            if not gov_stats_id and gov_table_list:
                gov_first = gov_table_list[0]
                gov_stats_id = (
                    gov_first.get("@id")
                    or gov_first.get("STATISTICS_DATA_ID")
                    or gov_first.get("STATISTICS_CODE")
                )
            if gov_stats_id:
                gov_value_payload = self._fetch_estat_value(gov_stats_id)
                if gov_value_payload:
                    gov_value_rows = self._extract_value_rows(gov_value_payload)
                    gov_pairs = self._extract_latest_values(gov_value_rows)
                    gov_worsening, gov_stat_value = self._calculate_worsening(gov_topic, gov_pairs)
                    if gov_value_rows:
                        gov_stat_unit = gov_value_rows[0].get("@unit")
            return GovSignal(
                cry_keyword=cry_keyword,
                gov_report_name=gov_report_name,
                gov_stat_value=gov_stat_value,
                gov_stat_unit=gov_stat_unit,
                gov_stat_direction=VOID_WORSE_DIRECTION.get(gov_topic, "higher_is_worse"),
                gov_worsening=gov_worsening,
                gov_updated_date=gov_updated_date,
                gov_stat_note=gov_stat_note,
                gov_error=None,
                gov_source_url="https://www.e-stat.go.jp/",
            )
        except Exception as exc:  # noqa: BLE001
            return GovSignal(
                cry_keyword=cry_keyword,
                gov_report_name=gov_report_name,
                gov_stat_value=None,
                gov_stat_unit=None,
                gov_stat_direction=VOID_WORSE_DIRECTION.get(gov_topic, "higher_is_worse"),
                gov_worsening=None,
                gov_updated_date=None,
                gov_stat_note=str(exc),
                gov_error="SYSTEM ERROR: GOVERNMENT DISCONNECTED",
                gov_source_url=None,
            )

    def verify_gov_stats(
        self,
        void_seed_keywords: list[str],
        gov_default_topic: str,
        gov_stats_id_map: dict[str, str],
    ) -> list[GovSignal]:
        gov_signal_list: list[GovSignal] = []
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(void_seed_keywords)))) as void_pool:
            void_futures = []
            for cry_keyword in void_seed_keywords:
                gov_topic = self._resolve_topic(cry_keyword, gov_default_topic)
                gov_report_name = VOID_TOPIC_TO_REPORT[gov_topic]
                void_futures.append(
                    void_pool.submit(
                        self._verify_single_gov,
                        cry_keyword,
                        gov_topic,
                        gov_report_name,
                        gov_stats_id_map,
                    )
                )
            for void_future in void_futures:
                gov_signal_list.append(void_future.result())
        return gov_signal_list


class MapRenderer:
    def __init__(self) -> None:
        self.void_geo_slots = [
            (35.6895, 139.6917),
            (35.6938, 139.7034),
            (35.6580, 139.7016),
            (35.6735, 139.7100),
            (35.7289, 139.7109),
        ]

    def render_void_map(
        self,
        void_judgements: list[VoidJudgement],
        display_map: dict[str, str] | None = None,
    ) -> None:
        if not void_judgements:
            return
        void_rows: list[dict[str, object]] = []
        for idx, void_item in enumerate(void_judgements):
            void_lat, void_lon = self.void_geo_slots[idx % len(self.void_geo_slots)]
            void_color = VOID_COLOR_MAP.get(void_item.void_color, VOID_COLOR_MAP["UNKNOWN"])
            void_radius = 280 if void_item.void_level == "DEEP_VOID" else 200
            display_keyword = (
                display_map.get(void_item.pain_term, void_item.pain_term)
                if display_map
                else void_item.pain_term
            )
            void_rows.append(
                {
                    "lat": void_lat,
                    "lon": void_lon,
                    "keyword": display_keyword,
                    "void_level": void_item.void_level,
                    "color": void_color,
                    "radius": void_radius,
                }
            )
        void_geo_frame = pd.DataFrame(void_rows)
        layer = pdk.Layer(
            "ScatterplotLayer",
            data=void_geo_frame,
            get_position="[lon, lat]",
            get_fill_color="color",
            get_radius="radius",
            pickable=True,
        )
        view_state = pdk.ViewState(latitude=35.6895, longitude=139.6917, zoom=11, pitch=0)
        deck = pdk.Deck(
            layers=[layer],
            initial_view_state=view_state,
            tooltip={"text": "{keyword}\n{void_level}"},
        )
        st.pydeck_chart(deck)


def _dedupe_items(void_items: list[str]) -> list[str]:
    void_seen: set[str] = set()
    void_output: list[str] = []
    for void_item in void_items:
        if void_item in void_seen:
            continue
        void_seen.add(void_item)
        void_output.append(void_item)
    return void_output


def _align_display_labels(pain_terms: list[str], display_terms: list[str]) -> list[str]:
    if not pain_terms:
        return []
    if not display_terms:
        return pain_terms[:]
    aligned = display_terms[: len(pain_terms)]
    if len(aligned) < len(pain_terms):
        aligned.extend(pain_terms[len(aligned) :])
    return aligned


def _build_display_prompt(pain_terms: list[str]) -> str:
    return DISPLAY_LABEL_PROMPT.format(items=repr(pain_terms))


def _build_display_map(pain_terms: list[str], display_terms: list[str]) -> dict[str, str]:
    aligned = _align_display_labels(pain_terms, display_terms)
    return {raw: display for raw, display in zip(pain_terms, aligned)}


def _parse_seed_list(void_text: str) -> list[str]:
    void_text = void_text.strip()
    if not void_text:
        return []
    if "```" in void_text:
        void_text = void_text.replace("```python", "").replace("```", "").strip()
    try:
        void_parsed = ast.literal_eval(void_text)
        if isinstance(void_parsed, (list, tuple)):
            void_items = [str(void_item).strip() for void_item in void_parsed if str(void_item).strip()]
            return _dedupe_items(void_items)
    except (SyntaxError, ValueError):
        pass
    void_items = []
    for void_line in void_text.splitlines():
        void_line = void_line.strip()
        if not void_line:
            continue
        void_line = void_line.lstrip("-*•").strip().rstrip(",")
        void_line = void_line.strip("\"'")
        if void_line:
            void_items.append(void_line)
    return _dedupe_items(void_items)


def _classify_void(summary: str | None, result_count: int | None) -> tuple[str, str]:
    if result_count == 0 or not summary:
        return "DEEP_VOID", "RED_MAGENTA"
    summary_lower = summary.lower()
    if "specific budget/action" in summary_lower:
        return "LOW_VOID", "BLUE_NEON"
    if any(void_keyword in summary for void_keyword in VOID_ACTION_KEYWORDS):
        return "LOW_VOID", "BLUE_NEON"
    return "DEEP_VOID", "RED_MAGENTA"


def _normalize_base_url(base_url: str) -> str:
    return base_url.rstrip("/")


def _build_antigravity_url(base_url: str, path: str) -> str:
    void_base = _normalize_base_url(base_url)
    if not path:
        return void_base
    void_path = path if path.startswith("/") else f"/{path}"
    return f"{void_base}{void_path}"


def _antigravity_headers(api_key: str, header_name: str, prefix: str) -> dict[str, str]:
    if not api_key:
        return {}
    void_header = header_name or "Authorization"
    void_prefix = prefix.strip()
    if void_header.lower() == "authorization" and void_prefix:
        return {void_header: f"{void_prefix} {api_key}"}
    return {void_header: api_key}


def _antigravity_request(
    url: str,
    api_key: str,
    header_name: str,
    prefix: str,
    payload: dict[str, Any],
    timeout_sec: int,
) -> dict[str, Any]:
    headers = {"Content-Type": "application/json"}
    headers.update(_antigravity_headers(api_key, header_name, prefix))
    response = requests.post(url, json=payload, headers=headers, timeout=timeout_sec)
    response.raise_for_status()
    try:
        return response.json()
    except ValueError:
        return {"text": response.text}


def _extract_int(void_value: Any) -> int | None:
    if void_value is None:
        return None
    if isinstance(void_value, bool):
        return int(void_value)
    if isinstance(void_value, (int, float)):
        return int(void_value)
    try:
        return int(str(void_value))
    except (TypeError, ValueError):
        return None


def _extract_summary(payload: dict[str, Any]) -> str | None:
    for key in ("summary", "summary_text", "text", "output"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _extract_seed_payload(payload: dict[str, Any]) -> list[str]:
    for key in ("seeds", "seed_keywords", "items", "results"):
        value = payload.get(key)
        if isinstance(value, list):
            return _dedupe_items([str(item).strip() for item in value if str(item).strip()])
        if isinstance(value, str):
            parsed = _parse_seed_list(value)
            if parsed:
                return parsed
    text = _extract_summary(payload)
    if text:
        return _parse_seed_list(text)
    return []


def _fetch_soul_antigravity(
    base_url: str,
    api_key: str,
    soul_path: str,
    header_name: str,
    prefix: str,
    timeout_sec: int,
) -> list[str]:
    if not base_url:
        raise ValueError("ANTIGRAVITY_BASE_URL is required.")
    soul_url = _build_antigravity_url(base_url, soul_path)
    payload = {"prompt": SOUL_PROMPT}
    response = _antigravity_request(soul_url, api_key, header_name, prefix, payload, timeout_sec)
    seeds = _extract_seed_payload(response)
    if not seeds:
        raise ValueError("AntiGravity returned no usable seeds.")
    return seeds[:5]


def _parse_model_list(model_value: str) -> list[str]:
    if not model_value:
        return []
    split_items = [item.strip() for item in model_value.replace("\n", ",").split(",")]
    return [item for item in split_items if item]


def _fetch_soul_gcp(project_id: str, location: str, model_name: str) -> list[str]:
    if not project_id:
        raise ValueError("GCP Project ID is required for Gemini.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    models = _parse_model_list(model_name)
    if not models:
        raise ValueError("Gemini model name is required.")
    try:
        import vertexai
        from vertexai.generative_models import GenerativeModel
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(SOUL_PROMPT)
            void_text = getattr(response, "text", "") or ""
            void_seeds = _parse_seed_list(void_text)
            if not void_seeds:
                raise ValueError(f"Gemini returned no usable seeds for {candidate}.")
            return void_seeds[:5]
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _fetch_display_labels_gcp(
    project_id: str,
    location: str,
    model_name: str,
    pain_terms: list[str],
) -> list[str]:
    if not pain_terms:
        return []
    if not project_id:
        raise ValueError("GCP Project ID is required for Gemini.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    models = _parse_model_list(model_name)
    if not models:
        raise ValueError("Gemini model name is required.")
    try:
        import vertexai
        from vertexai.generative_models import GenerativeModel
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    prompt = _build_display_prompt(pain_terms)
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(prompt)
            void_text = getattr(response, "text", "") or ""
            display_terms = _parse_seed_list(void_text)
            if not display_terms:
                raise ValueError(f"Gemini returned no display labels for {candidate}.")
            return _align_display_labels(pain_terms, display_terms)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _judge_antigravity(
    pain_term: str,
    base_url: str,
    api_key: str,
    judge_path: str,
    header_name: str,
    prefix: str,
    timeout_sec: int,
) -> VoidJudgement:
    if not base_url:
        return VoidJudgement(
            pain_term=pain_term,
            result_count=None,
            summary=None,
            void_level="DEEP_VOID",
            void_color="RED_MAGENTA",
            error="ANTIGRAVITY_BASE_URL is required.",
        )
    judge_url = _build_antigravity_url(base_url, judge_path)
    payload = {"query": pain_term}
    try:
        response = _antigravity_request(judge_url, api_key, header_name, prefix, payload, timeout_sec)
        summary_text = _extract_summary(response)
        result_count = _extract_int(
            response.get("result_count")
            or response.get("total")
            or response.get("hits")
            or response.get("count")
        )
        void_level = response.get("void_level")
        if isinstance(void_level, str) and void_level.strip():
            void_level = void_level.strip().upper()
            void_color = "BLUE_NEON" if void_level == "LOW_VOID" else "RED_MAGENTA"
        else:
            void_level, void_color = _classify_void(summary_text, result_count)
        return VoidJudgement(
            pain_term=pain_term,
            result_count=result_count,
            summary=summary_text,
            void_level=void_level,
            void_color=void_color,
            error=None,
        )
    except Exception as exc:  # noqa: BLE001
        return VoidJudgement(
            pain_term=pain_term,
            result_count=None,
            summary=None,
            void_level="DEEP_VOID",
            void_color="RED_MAGENTA",
            error=f"SYSTEM ERROR: ANTIGRAVITY DISCONNECTED | {exc}",
        )


def _judge_gcp(
    pain_term: str,
    project_id: str,
    location: str,
    data_store_id: str,
    engine_id: str,
    collection_id: str,
    serving_config_id: str,
) -> VoidJudgement:
    if not project_id or not location:
        return VoidJudgement(
            pain_term=pain_term,
            result_count=None,
            summary=None,
            void_level="DEEP_VOID",
            void_color="RED_MAGENTA",
            error="Missing project/location configuration.",
        )
    if engine_id:
        serving_config = (
            "projects/"
            f"{project_id}/locations/{location}/collections/{collection_id}/engines/"
            f"{engine_id}/servingConfigs/{serving_config_id}"
        )
    elif data_store_id:
        serving_config = (
            "projects/"
            f"{project_id}/locations/{location}/collections/{collection_id}/dataStores/"
            f"{data_store_id}/servingConfigs/{serving_config_id}"
        )
    else:
        return VoidJudgement(
            pain_term=pain_term,
            result_count=None,
            summary=None,
            void_level="DEEP_VOID",
            void_color="RED_MAGENTA",
            error="Missing engine or data store configuration.",
        )
    try:
        from google.cloud import discoveryengine
    except ImportError as exc:  # pragma: no cover
        return VoidJudgement(
            pain_term=pain_term,
            result_count=None,
            summary=None,
            void_level="DEEP_VOID",
            void_color="RED_MAGENTA",
            error="google-cloud-discoveryengine is not installed.",
        )
    try:
        client = discoveryengine.SearchServiceClient()
        request = discoveryengine.SearchRequest(
            serving_config=serving_config,
            query=pain_term,
            page_size=1,
            content_search_spec=discoveryengine.SearchRequest.ContentSearchSpec(
                summary_spec=discoveryengine.SearchRequest.ContentSearchSpec.SummarySpec(
                    summary_result_count=1,
                    include_citations=False,
                )
            ),
        )
        response = client.search(request)
        summary_text = None
        if getattr(response, "summary", None) and getattr(response.summary, "summary_text", None):
            summary_text = response.summary.summary_text
        result_count = getattr(response, "total_size", None)
        void_level, void_color = _classify_void(summary_text, result_count)
        return VoidJudgement(
            pain_term=pain_term,
            result_count=result_count,
            summary=summary_text,
            void_level=void_level,
            void_color=void_color,
            error=None,
        )
    except Exception as exc:  # noqa: BLE001
        return VoidJudgement(
            pain_term=pain_term,
            result_count=None,
            summary=None,
            void_level="DEEP_VOID",
            void_color="RED_MAGENTA",
            error=f"SYSTEM ERROR: AGENT BUILDER DISCONNECTED | {exc}",
        )


def void_parse_stats_map(void_text: str) -> dict[str, str]:
    void_text = void_text.strip()
    if not void_text:
        return {}
    void_lines = [void_line.strip() for void_line in void_text.splitlines() if void_line.strip()]
    void_map: dict[str, str] = {}
    for void_line in void_lines:
        if ":" not in void_line:
            continue
        void_topic, void_id = void_line.split(":", 1)
        void_map[void_topic.strip()] = void_id.strip()
    return void_map


async def async_fetch_soul_antigravity(
    base_url: str,
    api_key: str,
    soul_path: str,
    header_name: str,
    prefix: str,
    timeout_sec: int,
) -> list[str]:
    void_loop = asyncio.get_running_loop()
    return await void_loop.run_in_executor(
        None,
        _fetch_soul_antigravity,
        base_url,
        api_key,
        soul_path,
        header_name,
        prefix,
        timeout_sec,
    )


async def async_fetch_soul_gcp(project_id: str, location: str, model_name: str) -> list[str]:
    void_loop = asyncio.get_running_loop()
    return await void_loop.run_in_executor(None, _fetch_soul_gcp, project_id, location, model_name)


async def async_fetch_display_labels_gcp(
    project_id: str,
    location: str,
    model_name: str,
    pain_terms: list[str],
) -> list[str]:
    void_loop = asyncio.get_running_loop()
    return await void_loop.run_in_executor(
        None,
        _fetch_display_labels_gcp,
        project_id,
        location,
        model_name,
        pain_terms,
    )


async def async_judge_antigravity(
    pain_term: str,
    base_url: str,
    api_key: str,
    judge_path: str,
    header_name: str,
    prefix: str,
    timeout_sec: int,
) -> VoidJudgement:
    void_loop = asyncio.get_running_loop()
    return await void_loop.run_in_executor(
        None,
        _judge_antigravity,
        pain_term,
        base_url,
        api_key,
        judge_path,
        header_name,
        prefix,
        timeout_sec,
    )


async def async_judge_gcp(
    pain_term: str,
    project_id: str,
    location: str,
    data_store_id: str,
    engine_id: str,
    collection_id: str,
    serving_config_id: str,
) -> VoidJudgement:
    void_loop = asyncio.get_running_loop()
    return await void_loop.run_in_executor(
        None,
        _judge_gcp,
        pain_term,
        project_id,
        location,
        data_store_id,
        engine_id,
        collection_id,
        serving_config_id,
    )


async def async_verify_gov_stat(
    void_verifier: StatVerifier,
    void_seed_keywords: list[str],
    gov_default_topic: str,
    gov_stats_id_map: dict[str, str],
) -> list[GovSignal]:
    void_loop = asyncio.get_running_loop()
    return await void_loop.run_in_executor(
        None,
        void_verifier.verify_gov_stats,
        void_seed_keywords,
        gov_default_topic,
        gov_stats_id_map,
    )


def void_render_ui() -> None:
    st.set_page_config(page_title="Hello, Void.", layout="wide")
    st.title("Hello, Void.")
    st.caption("Tokyo civic pain verification — AntiGravity first, GCP optional, e-Stat hybrid.")

    with st.sidebar:
        st.header("AI Provider")
        provider_default = os.environ.get("AI_PROVIDER", "antigravity")
        if provider_default not in AI_PROVIDER_OPTIONS:
            provider_default = "antigravity"
        ai_provider = st.selectbox(
            "AI Provider",
            AI_PROVIDER_OPTIONS,
            index=AI_PROVIDER_OPTIONS.index(provider_default),
        )

        antigravity_base_url = ""
        antigravity_api_key = ""
        antigravity_soul_path = ""
        antigravity_judge_path = ""
        antigravity_header_name = ""
        antigravity_prefix = ""
        antigravity_timeout_sec = 30

        gcp_project = ""
        gemini_location = ""
        gemini_model = ""
        search_location = ""
        data_store_id = ""
        collection_id = ""
        serving_config_id = ""

        if ai_provider == "antigravity":
            antigravity_base_url = st.text_input(
                "AntiGravity Base URL",
                value=os.environ.get("ANTIGRAVITY_BASE_URL", ""),
            )
            antigravity_api_key = st.text_input(
                "AntiGravity API Key",
                value=os.environ.get("ANTIGRAVITY_API_KEY", ""),
                type="password",
            )
            with st.expander("AntiGravity Advanced", expanded=False):
                antigravity_soul_path = st.text_input(
                    "Soul Endpoint Path",
                    value=os.environ.get("ANTIGRAVITY_SOUL_PATH", "/v1/soul"),
                )
                antigravity_judge_path = st.text_input(
                    "Judge Endpoint Path",
                    value=os.environ.get("ANTIGRAVITY_JUDGE_PATH", "/v1/judge"),
                )
                antigravity_header_name = st.text_input(
                    "API Key Header",
                    value=os.environ.get("ANTIGRAVITY_API_KEY_HEADER", "Authorization"),
                )
                antigravity_prefix = st.text_input(
                    "API Key Prefix",
                    value=os.environ.get("ANTIGRAVITY_API_KEY_PREFIX", "Bearer"),
                )
                antigravity_timeout_sec = int(os.environ.get("ANTIGRAVITY_TIMEOUT_SEC", "30"))
        else:
            gcp_project = st.text_input(
                "GCP Project ID",
                value=os.environ.get("GOOGLE_CLOUD_PROJECT", ""),
            )
            gemini_location = st.text_input(
                "Gemini Location",
                value=os.environ.get("VERTEXAI_LOCATION", "asia-northeast1"),
            )
            gemini_model = st.text_input(
                "Gemini Model (comma-separated fallback)",
                value=os.environ.get("VERTEXAI_MODEL", "gemini-2.0-flash-001,gemini-2.5-flash"),
            )
            search_location = st.text_input(
                "Search Location",
                value=os.environ.get("DISCOVERY_ENGINE_LOCATION", "global"),
            )
            engine_id = st.text_input(
                "Agent Builder Engine ID",
                value=os.environ.get("VOID_ENGINE_ID", ""),
            )
            data_store_id = st.text_input(
                "Agent Builder Data Store ID",
                value=os.environ.get("VOID_DATASTORE_ID", ""),
            )
            collection_id = st.text_input(
                "Search Collection",
                value=os.environ.get("VOID_COLLECTION_ID", "default_collection"),
            )
            serving_config_id = st.text_input(
                "Serving Config",
                value=os.environ.get("VOID_SERVING_CONFIG", "default_search"),
            )

        st.divider()
        st.subheader("e-Stat")
        gov_api_key = st.text_input(
            "e-Stat API Key",
            value=os.environ.get("ESTAT_API_KEY", ""),
            type="password",
        )
        gov_default_topic = st.selectbox("Default Topic", ["Prices", "Wages", "Household"], index=0)
        st.caption("Optional statsDataId map (Topic:ID, one per line)")
        gov_stats_map_text = st.text_area(
            "StatsDataId Override",
            placeholder="Prices:0000000000\nWages:0000000000\nHousehold:0000000000",
            height=120,
        )
        st.caption("Gemini optional, AntiGravity default, e-Stat keeps the numbers honest.")

    void_verifier = StatVerifier(gov_api_key=gov_api_key, gov_timeout_sec=10)
    void_map_renderer = MapRenderer()

    st.subheader("Seed Generator")
    if st.button("Generate Seeds"):
        try:
            if ai_provider == "antigravity":
                void_seed_keywords = asyncio.run(
                    async_fetch_soul_antigravity(
                        antigravity_base_url,
                        antigravity_api_key,
                        antigravity_soul_path,
                        antigravity_header_name,
                        antigravity_prefix,
                        antigravity_timeout_sec,
                    )
                )
            else:
                void_seed_keywords = asyncio.run(
                    async_fetch_soul_gcp(gcp_project, gemini_location, gemini_model)
                )
            st.session_state["void_seed_keywords"] = void_seed_keywords
            st.session_state["void_display_labels"] = []
            st.session_state["void_display_source"] = []
            if ai_provider == "gcp":
                try:
                    void_display_labels = asyncio.run(
                        async_fetch_display_labels_gcp(
                            gcp_project,
                            gemini_location,
                            gemini_model,
                            void_seed_keywords,
                        )
                    )
                    st.session_state["void_display_labels"] = void_display_labels
                    st.session_state["void_display_source"] = void_seed_keywords
                except Exception as exc:  # noqa: BLE001
                    st.warning(f"Display label generation failed: {exc}")
            else:
                st.session_state["void_display_labels"] = void_seed_keywords
                st.session_state["void_display_source"] = void_seed_keywords
        except Exception as exc:  # noqa: BLE001
            st.error(f"Seed generation failed: {exc}")

    void_seed_text = "\n".join(st.session_state.get("void_seed_keywords", []))
    with st.expander("Internal Seeds (raw)", expanded=False):
        void_seed_input = st.text_area(
            "Seeds (one per line)",
            value=void_seed_text,
            placeholder="深夜の孤立\n無保険の治療断念\n闇バイト依存",
            height=140,
        )
    void_seed_keywords = [
        void_line.strip() for void_line in void_seed_input.splitlines() if void_line.strip()
    ]
    st.session_state["void_seed_keywords"] = void_seed_keywords

    display_labels = st.session_state.get("void_display_labels", [])
    display_source = st.session_state.get("void_display_source", [])
    display_labels = _align_display_labels(void_seed_keywords, display_labels)

    st.subheader("Seeds for UI (Japanese, softened)")
    if display_labels:
        st.markdown("\n".join(f"- {label}" for label in display_labels))
    else:
        st.caption("No display labels yet.")

    if ai_provider == "gcp" and display_source != void_seed_keywords:
        st.caption("Display labels are out of date. Refresh if you edited the raw seeds.")

    if st.button("Refresh Display Labels"):
        if not void_seed_keywords:
            st.error("No seeds provided.")
        else:
            try:
                if ai_provider == "gcp":
                    display_labels = asyncio.run(
                        async_fetch_display_labels_gcp(
                            gcp_project,
                            gemini_location,
                            gemini_model,
                            void_seed_keywords,
                        )
                    )
                else:
                    display_labels = void_seed_keywords
                st.session_state["void_display_labels"] = display_labels
                st.session_state["void_display_source"] = void_seed_keywords
            except Exception as exc:  # noqa: BLE001
                st.warning(f"Display label generation failed: {exc}")

    void_run = st.button("Ignite Void")

    if void_run:
        if not void_seed_keywords:
            st.error("No seeds provided.")
            return
        display_labels = st.session_state.get("void_display_labels", [])
        display_source = st.session_state.get("void_display_source", [])
        if ai_provider == "gcp":
            if display_source != void_seed_keywords:
                try:
                    display_labels = asyncio.run(
                        async_fetch_display_labels_gcp(
                            gcp_project,
                            gemini_location,
                            gemini_model,
                            void_seed_keywords,
                        )
                    )
                    st.session_state["void_display_labels"] = display_labels
                    st.session_state["void_display_source"] = void_seed_keywords
                except Exception as exc:  # noqa: BLE001
                    st.warning(f"Display label generation failed: {exc}")
                    display_labels = void_seed_keywords
        else:
            display_labels = void_seed_keywords
        display_map = _build_display_map(void_seed_keywords, display_labels)
        gov_stats_id_map = void_parse_stats_map(gov_stats_map_text)
        st.info("Hybrid engaged: soul_ + judge_ + estat_")
        void_started_at = datetime.now(timezone.utc)

        async def void_parallel() -> tuple[list[GovSignal], list[VoidJudgement]]:
            gov_task = asyncio.create_task(
                async_verify_gov_stat(
                    void_verifier,
                    void_seed_keywords,
                    gov_default_topic,
                    gov_stats_id_map,
                )
            )
            if ai_provider == "antigravity":
                judge_tasks = [
                    asyncio.create_task(
                        async_judge_antigravity(
                            void_keyword,
                            antigravity_base_url,
                            antigravity_api_key,
                            antigravity_judge_path,
                            antigravity_header_name,
                            antigravity_prefix,
                            antigravity_timeout_sec,
                        )
                    )
                    for void_keyword in void_seed_keywords
                ]
            else:
                judge_tasks = [
                    asyncio.create_task(
                        async_judge_gcp(
                            void_keyword,
                            gcp_project,
                            search_location,
                            data_store_id,
                            engine_id,
                            collection_id,
                            serving_config_id,
                        )
                    )
                    for void_keyword in void_seed_keywords
                ]
            void_judgements = await asyncio.gather(*judge_tasks)
            gov_signal_list = await gov_task
            return gov_signal_list, void_judgements

        gov_signal_list, void_judgements = asyncio.run(void_parallel())

        st.subheader("e-Stat Verification")
        gov_rows = [
            {
                "cry_keyword": display_map.get(gov_item.cry_keyword, gov_item.cry_keyword),
                "gov_report_name": gov_item.gov_report_name,
                "gov_stat_value": gov_item.gov_stat_value,
                "gov_stat_unit": gov_item.gov_stat_unit,
                "gov_stat_direction": gov_item.gov_stat_direction,
                "gov_worsening": gov_item.gov_worsening,
                "gov_updated_date": gov_item.gov_updated_date,
                "gov_stat_note": gov_item.gov_stat_note,
                "gov_error": gov_item.gov_error,
                "gov_source_url": gov_item.gov_source_url,
            }
            for gov_item in gov_signal_list
        ]
        st.dataframe(pd.DataFrame(gov_rows), use_container_width=True)

        st.subheader("Judge Verdicts")
        void_rows = [
            {
                "pain_term": display_map.get(void_item.pain_term, void_item.pain_term),
                "result_count": void_item.result_count,
                "void_level": void_item.void_level,
                "void_color": void_item.void_color,
                "summary": void_item.summary,
                "error": void_item.error,
            }
            for void_item in void_judgements
        ]
        st.dataframe(pd.DataFrame(void_rows), use_container_width=True)

        gov_lookup = {gov_item.cry_keyword: gov_item for gov_item in gov_signal_list}
        hybrid_rows = []
        for void_item in void_judgements:
            gov_item = gov_lookup.get(void_item.pain_term)
            hybrid_rows.append(
                {
                    "pain_term": display_map.get(void_item.pain_term, void_item.pain_term),
                    "void_level": void_item.void_level,
                    "gov_stat_value": gov_item.gov_stat_value if gov_item else None,
                    "gov_stat_unit": gov_item.gov_stat_unit if gov_item else None,
                    "gov_worsening": gov_item.gov_worsening if gov_item else None,
                    "summary": void_item.summary,
                }
            )
        st.subheader("Hybrid Overview")
        st.dataframe(pd.DataFrame(hybrid_rows), use_container_width=True)

        st.subheader("void_ Map")
        void_map_renderer.render_void_map(void_judgements, display_map)

        void_elapsed = datetime.now(timezone.utc) - void_started_at
        st.caption(f"Run time: {void_elapsed.total_seconds():.2f}s")


if __name__ == "__main__":
    void_render_ui()

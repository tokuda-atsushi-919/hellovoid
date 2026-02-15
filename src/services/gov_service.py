import asyncio
import json
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import requests

from src.config import (
    VOID_TOPIC_HINTS,
    VOID_TOPIC_TO_REPORT,
    VOID_WORSE_DIRECTION,
)
from src.models import GovSignal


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

    def _calculate_worsening(self, gov_topic: str, gov_pairs: list[tuple[str | None, float]]) -> tuple[bool | None, float | None]:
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

    def _parse_diet_count(self, void_payload_text: str) -> int | None:
        try:
            gov_payload = json.loads(void_payload_text)
            gov_count = gov_payload.get("numberOfRecords") or gov_payload.get("numberOfRecordsReturned")
            if gov_count is not None:
                return int(gov_count)
        except Exception:  # noqa: BLE001
            pass
        try:
            void_root = ET.fromstring(void_payload_text)
            void_node = void_root.find(".//numberOfRecords")
            if void_node is not None and void_node.text:
                return int(void_node.text)
        except Exception:  # noqa: BLE001
            return None
        return None

    def fetch_diet_minutes_hit(self, cry_keyword: str) -> tuple[int | None, str | None]:
        try:
            void_endpoint = "https://kokkai.ndl.go.jp/api/meeting"
            void_params = {
                "any": cry_keyword,
                "maximumRecords": "1",
                "recordPacking": "json",
            }
            void_response = requests.get(void_endpoint, params=void_params, timeout=self.gov_timeout_sec)
            void_response.raise_for_status()
            gov_minutes_hit = self._parse_diet_count(void_response.text)
            if gov_minutes_hit is None:
                return None, "SYSTEM ERROR: GOVERNMENT DISCONNECTED"
            return gov_minutes_hit, None
        except Exception:  # noqa: BLE001
            return None, "SYSTEM ERROR: GOVERNMENT DISCONNECTED"

    def fetch_diet_minutes_hits(self, void_seed_keywords: list[str]) -> dict[str, tuple[int | None, str | None]]:
        gov_minutes_map: dict[str, tuple[int | None, str | None]] = {}
        with ThreadPoolExecutor(max_workers=min(6, max(1, len(void_seed_keywords)))) as void_pool:
            void_futures = {
                void_pool.submit(self.fetch_diet_minutes_hit, cry_keyword): cry_keyword
                for cry_keyword in void_seed_keywords
            }
            for void_future, cry_keyword in void_futures.items():
                gov_minutes_map[cry_keyword] = void_future.result()
        return gov_minutes_map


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

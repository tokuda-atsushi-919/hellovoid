import asyncio
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from src.models import CrySignal, GovSignal
from src.services.analysis import void_calculate_shock
from src.services.cry_service import DataLoader, async_fetch_cry_data
from src.services.gov_service import StatVerifier, async_verify_gov_stat
from src.ui.components import MapRenderer


async def async_generate_seeds() -> list[str]:
    await asyncio.sleep(0.1)
    void_seed_bank = [
        "物価",
        "賃金",
        "家計",
        "生活費",
        "インフレ",
    ]
    return void_seed_bank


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


def void_render_ui() -> None:
    st.set_page_config(page_title="Hello, Void.", layout="wide")
    st.title("Hello, Void.")
    st.caption("Tokyo civic pain verification — fast, parallel, and unfiltered.")

    with st.sidebar:
        st.header("Control Panel")
        gov_api_key = st.text_input("e-Stat API Key", type="password")
        gov_default_topic = st.selectbox("Default Topic", ["Prices", "Wages", "Household"], index=0)
        cry_high_threshold = st.slider("High Cry Threshold", min_value=40, max_value=90, value=65)
        cry_timeframe = st.selectbox("Trend Window", ["today 1-m", "today 3-m", "today 12-m"], index=1)
        cry_geo = st.text_input("Geo", value="JP")
        st.caption("Optional statsDataId map (Topic:ID, one per line)")
        gov_stats_map_text = st.text_area(
            "StatsDataId Override",
            placeholder="Prices:0000000000\nWages:0000000000\nHousehold:0000000000",
            height=120,
        )

    void_loader = DataLoader(void_timeout_sec=10)
    void_verifier = StatVerifier(gov_api_key=gov_api_key, gov_timeout_sec=10)
    void_map_renderer = MapRenderer()

    st.subheader("Seed Generator")
    if st.button("Generate Seeds"):
        void_seed_keywords = asyncio.run(async_generate_seeds())
        st.session_state["void_seed_keywords"] = void_seed_keywords

    void_seed_text = "\n".join(st.session_state.get("void_seed_keywords", []))
    void_seed_input = st.text_area(
        "Seeds (one per line)",
        value=void_seed_text,
        placeholder="物価\n賃金\n家計",
        height=120,
    )
    void_seed_keywords = [
        void_line.strip() for void_line in void_seed_input.splitlines() if void_line.strip()
    ]

    void_run = st.button("Ignite Void")

    if void_run:
        if not void_seed_keywords:
            st.error("No seeds provided.")
            return
        gov_stats_id_map = void_parse_stats_map(gov_stats_map_text)
        st.info("Parallel fetch engaged: cry_ + gov_")
        void_started_at = datetime.now(timezone.utc)

        async def void_parallel() -> tuple[list[CrySignal], list[GovSignal]]:
            return await asyncio.gather(
                async_fetch_cry_data(
                    void_loader,
                    void_seed_keywords,
                    cry_geo,
                    cry_timeframe,
                    cry_high_threshold,
                ),
                async_verify_gov_stat(
                    void_verifier,
                    void_seed_keywords,
                    gov_default_topic,
                    gov_stats_id_map,
                ),
            )

        cry_signal_list, gov_signal_list = asyncio.run(void_parallel())

        st.subheader("cry_ Signals")
        cry_rows = [
            {
                "cry_keyword": cry_item.cry_keyword,
                "cry_volume": cry_item.cry_volume,
                "cry_volume_status": cry_item.cry_volume_status,
                "cry_is_high": cry_item.cry_is_high,
                "cry_latest_timestamp": cry_item.cry_latest_timestamp,
                "cry_error": cry_item.cry_error,
            }
            for cry_item in cry_signal_list
        ]
        st.dataframe(pd.DataFrame(cry_rows), use_container_width=True)

        st.subheader("gov_ Verification")
        gov_rows = [
            {
                "cry_keyword": gov_item.cry_keyword,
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

        void_valid_keywords = [
            cry_item.cry_keyword
            for cry_item in cry_signal_list
            if cry_item.cry_is_high
            and any(
                gov_item.cry_keyword == cry_item.cry_keyword and gov_item.gov_worsening
                for gov_item in gov_signal_list
            )
        ]

        st.subheader("国会会議録検索システム")
        if void_valid_keywords:
            gov_minutes_map = void_verifier.fetch_diet_minutes_hits(void_valid_keywords)
        else:
            gov_minutes_map = {}
        gov_minutes_rows = [
            {
                "cry_keyword": void_key,
                "gov_minutes_hit": void_value[0],
                "gov_error": void_value[1],
            }
            for void_key, void_value in gov_minutes_map.items()
        ]
        if gov_minutes_rows:
            st.dataframe(pd.DataFrame(gov_minutes_rows), use_container_width=True)
        else:
            st.write("No valid pain signals to query.")

        st.subheader("glitch_ Verdict")
        void_verdicts = void_calculate_shock(cry_signal_list, gov_signal_list, gov_minutes_map)
        void_verdict_rows = [
            {
                "cry_keyword": void_item.cry_keyword,
                "glitch_shock_score": void_item.glitch_shock_score,
                "void_verdict": void_item.void_verdict,
                "gov_minutes_hit": void_item.gov_minutes_hit,
            }
            for void_item in void_verdicts
        ]
        st.dataframe(pd.DataFrame(void_verdict_rows), use_container_width=True)
        void_map_renderer.render_void_map(void_verdicts)

        void_elapsed = datetime.now(timezone.utc) - void_started_at
        st.caption(f"Run time: {void_elapsed.total_seconds():.2f}s")


if __name__ == "__main__":
    void_render_ui()

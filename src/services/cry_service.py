import asyncio
from concurrent.futures import ThreadPoolExecutor
from pytrends.request import TrendReq
from src.models import CrySignal

class DataLoader:
    def __init__(self, void_timeout_sec: int) -> None:
        self.void_timeout_sec = void_timeout_sec

    def _fetch_single_cry(
        self,
        cry_keyword: str,
        cry_geo: str,
        cry_timeframe: str,
        cry_high_threshold: int,
    ) -> CrySignal:
        try:
            void_client = TrendReq(
                hl="ja-JP",
                tz=540,
                retries=2,
                backoff_factor=0.1,
                timeout=self.void_timeout_sec,
            )
            void_client.build_payload([cry_keyword], timeframe=cry_timeframe, geo=cry_geo)
            cry_trend_frame = void_client.interest_over_time()
            if cry_trend_frame.empty:
                return CrySignal(
                    cry_keyword=cry_keyword,
                    cry_volume=None,
                    cry_volume_status="NO_SIGNAL",
                    cry_is_high=False,
                    cry_latest_timestamp=None,
                    cry_error=None,
                )
            cry_latest_row = cry_trend_frame.tail(1)
            cry_latest_timestamp = cry_latest_row.index[0].strftime("%Y-%m-%d")
            cry_volume = int(cry_latest_row[cry_keyword].iloc[0])
            cry_is_high = cry_volume >= cry_high_threshold
            cry_volume_status = "HIGH" if cry_is_high else "LOW"
            return CrySignal(
                cry_keyword=cry_keyword,
                cry_volume=cry_volume,
                cry_volume_status=cry_volume_status,
                cry_is_high=cry_is_high,
                cry_latest_timestamp=cry_latest_timestamp,
                cry_error=None,
            )
        except Exception as exc:  # noqa: BLE001
            return CrySignal(
                cry_keyword=cry_keyword,
                cry_volume=None,
                cry_volume_status="ERROR",
                cry_is_high=False,
                cry_latest_timestamp=None,
                cry_error=f"SYSTEM ERROR: TREND DISCONNECTED | {exc}",
            )

    def fetch_cry_trends(
        self,
        void_seed_keywords: list[str],
        cry_geo: str,
        cry_timeframe: str,
        cry_high_threshold: int,
    ) -> list[CrySignal]:
        cry_signal_list: list[CrySignal] = []
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(void_seed_keywords)))) as void_pool:
            void_futures = [
                void_pool.submit(
                    self._fetch_single_cry,
                    cry_keyword,
                    cry_geo,
                    cry_timeframe,
                    cry_high_threshold,
                )
                for cry_keyword in void_seed_keywords
            ]
            for void_future in void_futures:
                cry_signal_list.append(void_future.result())
        return cry_signal_list


async def async_fetch_cry_data(
    void_loader: DataLoader,
    void_seed_keywords: list[str],
    cry_geo: str,
    cry_timeframe: str,
    cry_high_threshold: int,
) -> list[CrySignal]:
    void_loop = asyncio.get_running_loop()
    return await void_loop.run_in_executor(
        None,
        void_loader.fetch_cry_trends,
        void_seed_keywords,
        cry_geo,
        cry_timeframe,
        cry_high_threshold,
    )

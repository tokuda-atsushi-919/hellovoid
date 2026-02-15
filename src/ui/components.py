import pandas as pd
import streamlit as st
from src.models import VoidVerdict

class MapRenderer:
    def __init__(self) -> None:
        self.void_geo_slots = [
            (35.6895, 139.6917),
            (35.6938, 139.7034),
            (35.6580, 139.7016),
            (35.6735, 139.7100),
            (35.7289, 139.7109),
        ]

    def render_void_map(self, void_verdicts: list[VoidVerdict]) -> None:
        if not void_verdicts:
            return
        void_rows = []
        for idx, void_item in enumerate(void_verdicts):
            void_lat, void_lon = self.void_geo_slots[idx % len(self.void_geo_slots)]
            void_rows.append(
                {
                    "lat": void_lat,
                    "lon": void_lon,
                    "keyword": void_item.cry_keyword,
                    "shock": void_item.glitch_shock_score,
                }
            )
        void_geo_frame = pd.DataFrame(void_rows)
        st.map(void_geo_frame, zoom=11)

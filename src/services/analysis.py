from src.models import CrySignal, GovSignal, VoidVerdict

def void_calculate_shock(
    cry_signal_list: list[CrySignal],
    gov_signal_list: list[GovSignal],
    gov_minutes_map: dict[str, tuple[int | None, str | None]],
) -> list[VoidVerdict]:
    gov_lookup = {gov_item.cry_keyword: gov_item for gov_item in gov_signal_list}
    void_verdicts: list[VoidVerdict] = []
    for cry_item in cry_signal_list:
        gov_item = gov_lookup.get(cry_item.cry_keyword)
        gov_minutes_hit, gov_minutes_error = gov_minutes_map.get(cry_item.cry_keyword, (None, None))
        void_valid_pain = bool(cry_item.cry_is_high and gov_item and gov_item.gov_worsening)
        if void_valid_pain and gov_minutes_error is None and gov_minutes_hit == 0:
            glitch_shock_score = "∞"
            void_verdict = "INFINITE_SHOCK"
        elif void_valid_pain:
            glitch_shock_score = "1"
            void_verdict = "ACTIVE_SHOCK"
        else:
            glitch_shock_score = "0"
            void_verdict = "NO_SHOCK"
        void_verdicts.append(
            VoidVerdict(
                cry_keyword=cry_item.cry_keyword,
                cry_volume=cry_item.cry_volume,
                cry_is_high=cry_item.cry_is_high,
                gov_report_name=gov_item.gov_report_name if gov_item else "N/A",
                gov_stat_value=gov_item.gov_stat_value if gov_item else None,
                gov_worsening=gov_item.gov_worsening if gov_item else None,
                gov_minutes_hit=gov_minutes_hit,
                glitch_shock_score=glitch_shock_score,
                void_verdict=void_verdict,
            )
        )
    return void_verdicts

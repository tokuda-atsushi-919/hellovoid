from dataclasses import dataclass

@dataclass
class CrySignal:
    cry_keyword: str
    cry_volume: int | None
    cry_volume_status: str
    cry_is_high: bool
    cry_latest_timestamp: str | None
    cry_error: str | None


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
class VoidVerdict:
    cry_keyword: str
    cry_volume: int | None
    cry_is_high: bool
    gov_report_name: str
    gov_stat_value: float | None
    gov_worsening: bool | None
    gov_minutes_hit: int | None
    glitch_shock_score: str
    void_verdict: str

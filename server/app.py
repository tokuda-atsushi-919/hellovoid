import ast
import asyncio
import hashlib
import json
import os
import random
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError, wait
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Callable

import requests
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "")
VERTEXAI_LOCATION = os.environ.get("VERTEXAI_LOCATION", "us-central1")
VERTEXAI_MODEL = os.environ.get("VERTEXAI_MODEL", "gemini-2.0-flash-001,gemini-2.5-flash")
VERTEXAI_EMBEDDING_MODEL = os.environ.get("VERTEXAI_EMBEDDING_MODEL", "text-embedding-004")
DISCOVERY_ENGINE_LOCATION = os.environ.get("DISCOVERY_ENGINE_LOCATION", "global")
VOID_ENGINE_ID = os.environ.get("VOID_ENGINE_ID", "")
VOID_DATASTORE_ID = os.environ.get("VOID_DATASTORE_ID", "")
VOID_COLLECTION_ID = os.environ.get("VOID_COLLECTION_ID", "default_collection")
VOID_SERVING_CONFIG = os.environ.get("VOID_SERVING_CONFIG", "default_search")
ESTAT_API_KEY = os.environ.get("ESTAT_API_KEY", "")
ESTAT_TIMEOUT_SEC = 20
DEFAULT_GOV_TOPIC = "Prices"
NIGHT_SIGNAL_MCP_URL = os.environ.get("NIGHT_SIGNAL_MCP_URL", "")
NIGHT_SIGNAL_WINDOW_MIN = int(os.environ.get("NIGHT_SIGNAL_WINDOW_MIN", "20"))
NIGHT_SIGNAL_TOP_LIMIT = int(os.environ.get("NIGHT_SIGNAL_TOP_LIMIT", "5"))
NIGHT_SIGNAL_NIGHT_ONLY = os.environ.get("NIGHT_SIGNAL_NIGHT_ONLY", "true").lower() in (
    "1",
    "true",
    "yes",
)
NIGHT_SEED_MIN_COUNT = int(os.environ.get("NIGHT_SEED_MIN_COUNT", "3"))
NIGHT_SEED_PAIN_WEIGHT = float(os.environ.get("NIGHT_SEED_PAIN_WEIGHT", "0.7"))
NIGHT_SEED_MIN_PAIN_SCORE = float(os.environ.get("NIGHT_SEED_MIN_PAIN_SCORE", "0.35"))
NIGHT_PULSE_ENABLED = os.environ.get("NIGHT_PULSE_ENABLED", "false").lower() in (
    "1",
    "true",
    "yes",
)
NIGHT_NARRATIVE_STYLE = os.environ.get(
    "NIGHT_NARRATIVE_STYLE",
    "夜の都市の空気を、個人の感覚から語る。断定しない。諭さない。最後は小さな誘いで終える。",
)
NIGHT_NARRATIVE_MAX_CHARS = int(os.environ.get("NIGHT_NARRATIVE_MAX_CHARS", "220"))
NIGHT_NARRATIVE_TOP_LIMIT = int(os.environ.get("NIGHT_NARRATIVE_TOP_LIMIT", "12"))
TOKYO_BOUNDS = {
    "min_lat": 35.54,
    "max_lat": 35.83,
    "min_lon": 139.56,
    "max_lon": 139.92,
}
TOKYO_WARD_GEOJSON = Path(__file__).resolve().parent / "data" / "tokyo_23_wards.geojson"
POLICY_CATALOG_PATH = Path(__file__).resolve().parent / "data" / "policy_catalog.json"
TOKYO_WATER_ZONES = [
    {"min_lat": 35.54, "max_lat": 35.61, "min_lon": 139.68, "max_lon": 139.92},
    {"min_lat": 35.61, "max_lat": 35.66, "min_lon": 139.78, "max_lon": 139.92},
    {"min_lat": 35.66, "max_lat": 35.70, "min_lon": 139.84, "max_lon": 139.92},
]
TOKYO_WARD_STATS_ID = os.environ.get("TOKYO_WARD_STATS_ID", "")
TOKYO_WARD_STATS_MAP = os.environ.get("TOKYO_WARD_STATS_MAP", "")
PAIN_SCORE_THRESHOLD = float(os.environ.get("PAIN_SCORE_THRESHOLD", "0.35"))

DISPLAY_LABEL_PROMPT = (
    "You are a Japanese UX editor. Rewrite each pain keyword into a short, softened "
    "Japanese label suitable for public UI. Keep the meaning but remove graphic or "
    "shaming wording. Return ONLY a Python list literal of strings with the same "
    "length as the input list (e.g., ['label1', 'label2']). No other text.\n"
    "Input list: {items}"
)
LATE_NIGHT_SEED_PROMPT = (
    "You are analyzing Tokyo late-night (00:00-04:00 JST) search trends from the last few hours. "
    "List 5 emerging pain keywords people search at night that are not yet mainstream news. "
    "Avoid repeating yesterday's phrasing and keep each keyword short. "
    "Output ONLY a Python list of strings. No other text."
)
NIGHT_ACTION_PROMPT = (
    "You are a night coach for Tokyo residents. "
    "Based on the pain keyword and context summary, propose ONE small, safe action "
    "they can do tonight outside institutions or policies. "
    "Focus on personal, relational, or environmental micro-steps. "
    "Do NOT mention policies, government, subsidies, official procedures, or hotlines. "
    "Keep it under 40 Japanese characters. "
    "Avoid medical/legal/financial advice or emergency directives. "
    "Vary the opening and avoid repeating the same verbs or structure used in recent actions. "
    "Recent actions: {recent_actions}\n"
    "Output ONLY the action text. No quotes, no list.\n"
    "Pain keyword: {keyword}\n"
    "Display label: {label}\n"
    "Void level: {void_level}\n"
    "Context summary: {summary}\n"
)
QUERY_TRANSLATION_PROMPT = (
    "You translate a late-night search keyword into a single, human voice line in Japanese. "
    "Keep it short (10-24 Japanese characters). "
    "Do NOT assert facts or give advice. "
    "Do NOT over-empathize; leave some space. "
    "No quotes, no lists, no emojis.\n"
    "Output ONLY the line.\n"
    "Search keyword: {keyword}\n"
    "Display label: {label}\n"
    "Context summary: {summary}\n"
)
WHISPER_STREAM_PROMPT = (
    "You write anonymous, abstract micro-voices for the same time window. "
    "Create 4 to 6 short Japanese lines. "
    "Each line should feel like a faint voice, not a full story. "
    "Avoid specific places, names, or identifiable details. "
    "Do NOT mention platforms, sources, or tools. "
    "Do NOT mention self-harm, suicide, violence, abuse, or emergencies. "
    "Return ONLY a JSON array of objects with keys: time, text. "
    "time must be a fuzzy label like '数分前', 'さっき', '少し前', 'ついさっき'. "
    "text must be 10-24 Japanese characters. No quotes, no emojis.\n"
    "Signal terms with counts: {terms}\n"
    "Search keyword: {keyword}\n"
    "Display label: {label}\n"
    "Context summary: {summary}\n"
    "Recent actions (avoid repeating verbs): {recent_actions}\n"
)
ACTION_STEPS_PROMPT = (
    "You propose three small, safe actions in Japanese. "
    "Return ONLY a JSON object with keys: now, soon, policy. "
    "now: a micro-step for 30 seconds to 3 minutes, personal and gentle. "
    "soon: a light action for tomorrow, low-friction. "
    "policy: if a policy name is provided, suggest gently opening or checking it; "
    "if no policy name, return an empty string for policy. "
    "Each line must be under 36 Japanese characters. "
    "Avoid medical/legal/financial advice, hotlines, or emergency directives. "
    "Do NOT over-empathize or sound preachy. "
    "Avoid repeating verbs used in recent actions.\n"
    "Search keyword: {keyword}\n"
    "Display label: {label}\n"
    "Context summary: {summary}\n"
    "Policy name: {policy_name}\n"
    "Recent actions: {recent_actions}\n"
)
NIGHT_NARRATIVE_PROMPT = (
    "You are a Tokyo night writer capturing the current mood. "
    "Write a single Japanese paragraph around 200 characters. "
    "Use the given style guidance. "
    "Do NOT mention data sources, platforms, or tools. "
    "Do NOT mention self-harm, suicide, violence, abuse, or emergencies. "
    "Avoid the banned words list. "
    "Use gentle, present-tense language and end with a soft micro-invitation. "
    "Avoid lists or bullet points.\n"
    "Style guidance: {style}\n"
    "Banned words: {banned_words}\n"
    "Late-night terms: {terms}\n"
    "Search keyword: {keyword}\n"
    "Display label: {label}\n"
    "Context summary: {summary}\n"
)
POLICY_SELECTOR_PROMPT = (
    "You choose the single best matching policy for the pain keyword. "
    "Select ONLY from the catalog IDs. If none apply, return id as \"none\". "
    "Output ONLY a JSON object like {\"id\": \"policy-id\"}.\n"
    "Pain keyword: {keyword}\n"
    "Display label: {label}\n"
    "Policy summary: {summary}\n"
    "Catalog: {catalog}\n"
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
VOID_PLAN_KEYWORDS = [
    "計画",
    "基本計画",
    "実施計画",
    "中期計画",
    "年度計画",
    "アクションプラン",
    "ロードマップ",
    "戦略",
    "方針",
    "ビジョン",
    "plan",
    "roadmap",
    "strategy",
]
VOID_ACTION_VERBS = [
    "実施",
    "開始",
    "導入",
    "整備",
    "策定",
    "改定",
    "拡充",
    "実行",
    "支援",
    "補助",
    "交付",
    "運用",
    "設置",
    "制定",
    "改正",
    "推進",
    "実証",
    "計上",
    "予算化",
    "稼働",
    "launch",
    "implement",
    "expand",
    "deploy",
    "fund",
]
VOID_ENTITY_KEYWORDS = [
    "国",
    "政府",
    "内閣",
    "都",
    "都庁",
    "区",
    "市",
    "省",
    "庁",
    "局",
    "部",
    "課",
    "委員会",
    "議会",
    "知事",
    "都議会",
    "国会",
    "自治体",
]
VOID_GENERIC_PHRASES = [
    "検討",
    "議論",
    "必要性",
    "課題",
    "要望",
    "答弁",
    "認識",
    "注視",
    "引き続き",
    "見解",
    "議題",
    "対応を検討",
    "議論を継続",
]
VOID_TOPIC_TO_REPORT = {
    "Prices": "消費者物価指数",
    "Wages": "毎月勤労統計調査",
    "Household": "家計調査",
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
FALLBACK_NIGHT_SEEDS = [
    "深夜の孤立",
    "家賃高騰の不安",
    "介護離職",
    "生活費の逼迫",
    "睡眠不足と不調",
]
SEED_CACHE: dict[str, Any] = {"at": None, "seeds": [], "labels": [], "source": "", "error": None}
SEED_CACHE_TTL_SEC = 60
ESTAT_CACHE: dict[str, Any] = {}
ESTAT_CACHE_TTL_SEC = 21600
SEARCH_CACHE: dict[str, Any] = {}
SEARCH_CACHE_TTL_SEC = 600
WARD_WEIGHT_CACHE: dict[str, Any] = {"at": None, "weights": None, "source": None, "note": None}
WARD_WEIGHT_TTL_SEC = 21600
WARD_CATEGORY_CACHE: dict[str, dict[str, Any]] = {}
WARD_CATEGORY_TTL_SEC = 21600
PAIN_CLASS_CACHE: dict[str, dict[str, Any]] = {}
PAIN_CLASS_CACHE_TTL_SEC = 21600
PAIN_SIGNAL_CACHE: dict[str, Any] = {"items": []}
PAIN_SIGNAL_TTL_SEC = 3600
NIGHT_SIGNAL_CACHE: dict[str, Any] = {"at": None, "terms": [], "source": None, "error": None}
NIGHT_SIGNAL_CACHE_TTL_SEC = 60
BASE_PARALLEL_TIMEOUT_SEC = 14
EXTRAS_PARALLEL_TIMEOUT_SEC = 18
WARD_ENTRIES: list[dict[str, Any]] = []
WARD_ALIAS_CACHE: dict[str, Any] = {"aliases": None}
POLICY_CATALOG_CACHE: dict[str, Any] = {"items": None, "error": None}
ACTION_HISTORY: list[dict[str, Any]] = []
ACTION_HISTORY_TTL_SEC = 10800
ACTION_HISTORY_MAX = 120
SEED_STOPWORDS = {
    "ありがとう",
    "ありがとうございました",
    "よろしく",
    "よろしくお願",
    "お願いします",
    "了解",
    "了解です",
    "確認",
    "確認中",
    "承知",
    "承知しました",
    "です",
    "ます",
}
SEED_REJECT_SUBSTRINGS = {
    "お疲れ",
    "おつかれ",
    "ありがとう",
    "よろしく",
    "了解",
    "承知",
    "確認",
    "どうぞ",
    "お願い",
    "お願いします",
}
SEED_REJECT_PREFIXES = {
    "ん",
    "っ",
    "ゃ",
    "ゅ",
    "ょ",
    "ぁ",
    "ぃ",
    "ぅ",
    "ぇ",
    "ぉ",
}
SEED_REJECT_SUFFIXES = {
    "ます",
    "です",
    "でした",
    "だった",
    "だけど",
    "けど",
    "ので",
    "んで",
    "から",
    "まで",
    "より",
    "とか",
    "って",
    "でも",
    "しか",
    "だよ",
    "だね",
    "だな",
    "かな",
    "かも",
}

PAIN_CATEGORIES = {
    "housing": {
        "label": "住まい/家賃",
        "queries": ["住宅・土地統計", "家賃", "住宅", "住居"],
        "keywords": ["家賃", "住宅", "住まい", "賃貸", "更新料", "引越", "部屋"],
    },
    "employment": {
        "label": "雇用/失業",
        "queries": ["労働力調査", "就業", "失業"],
        "keywords": ["失業", "解雇", "仕事", "雇用", "転職", "内定", "残業"],
    },
    "income": {
        "label": "生活費/所得",
        "queries": ["家計調査", "消費支出", "所得", "生活費"],
        "keywords": ["生活費", "物価", "値上げ", "給料", "賃金", "収入", "光熱費", "食費"],
    },
    "family": {
        "label": "子育て/ひとり親",
        "queries": ["ひとり親", "児童扶養", "保育所", "子ども"],
        "keywords": ["育児", "保育", "ひとり親", "子ども", "出産", "学童"],
    },
    "elderly": {
        "label": "高齢/介護",
        "queries": ["高齢者", "要介護", "介護"],
        "keywords": ["介護", "高齢", "老後", "認知症", "年金"],
    },
    "health": {
        "label": "心身の不調",
        "queries": ["健康", "精神", "自殺"],
        "keywords": ["不眠", "うつ", "メンタル", "体調", "不調", "心療", "孤独死"],
    },
    "isolation": {
        "label": "孤立/単身",
        "queries": ["単身世帯", "世帯数", "一人暮らし"],
        "keywords": ["孤独", "孤立", "独り", "単身", "一人暮らし"],
    },
    "safety": {
        "label": "安全/DV",
        "queries": ["犯罪", "治安", "DV"],
        "keywords": ["DV", "暴力", "犯罪", "ストーカー", "治安"],
    },
    "education": {
        "label": "教育/学費",
        "queries": ["教育", "学費", "奨学金", "進学"],
        "keywords": ["学費", "奨学金", "受験", "進学", "教育"],
    },
}

PAIN_HINT_KEYWORDS = sorted(
    {
        keyword
        for config in PAIN_CATEGORIES.values()
        for keyword in config.get("keywords", [])
        if keyword
    }
)
SEED_HINT_KEYWORDS = set(
    PAIN_HINT_KEYWORDS
    + [
        "不安",
        "孤独",
        "疲れ",
        "眠",
        "睡眠",
        "しんど",
        "ストレス",
        "痛み",
        "苦しい",
        "悩み",
        "困",
    ]
)
PAIN_STOPWORDS = {
    "これ",
    "それ",
    "あれ",
    "ここ",
    "そこ",
    "よう",
    "ため",
    "こと",
    "ところ",
    "さん",
    "今日",
    "昨日",
    "明日",
    "今",
    "いま",
    "夜",
    "深夜",
    "東京",
    "日本",
    "人",
    "自分",
    "普通",
}

NARRATIVE_BANNED_WORDS = [
    "共鳴",
    "相転移",
    "火種",
    "Resonance",
    "Phase",
    "レゾナンス",
    "フェーズ",
]
SENSITIVE_KEYWORDS = [
    "自殺",
    "死に",
    "死ぬ",
    "死",
    "希死",
    "消えたい",
    "消え",
    "自傷",
    "うつ",
    "不眠",
    "眠れない",
    "眠れぬ",
    "眠れず",
    "暴力",
    "虐待",
    "殺",
]
WHISPER_TIME_LABELS = ["ついさっき", "さっき", "数分前", "少し前", "しばらく前"]

ACTION_TEMPLATES = {
    "low": [
        {"text": "今夜は「{label}」の一次資料を1つ読む", "bucket": "read"},
        {"text": "今夜は「{label}」の数字を1つメモ", "bucket": "memo"},
        {"text": "今夜は「{label}」の原因を1行で整理", "bucket": "organize"},
        {"text": "今夜は「{label}」に関する1ページを開く", "bucket": "read"},
        {"text": "今夜は「{label}」の問いを1つ残す", "bucket": "memo"},
        {"text": "「{label}」の気配を1分だけ書き留める", "bucket": "memo"},
        {"text": "「{label}」の変化をひとつ記録する", "bucket": "memo"},
    ],
    "deep": [
        {"text": "今夜は「{label}」を10分だけ書き出す", "bucket": "memo"},
        {"text": "今夜は「{label}」の不安を3つ記録", "bucket": "memo"},
        {"text": "今夜は「{label}」の痛点を1行で整理", "bucket": "organize"},
        {"text": "今夜は「{label}」の短文を下書きする", "bucket": "connect"},
        {"text": "今夜は「{label}」の声を1分で残す", "bucket": "memo"},
        {"text": "「{label}」に名前をつけて1行残す", "bucket": "memo"},
        {"text": "「{label}」の重さを短く言葉にする", "bucket": "memo"},
    ],
    "unknown": [
        {"text": "今夜は「{label}」を1行だけメモする", "bucket": "memo"},
        {"text": "今夜は「{label}」の違和感を1つ書く", "bucket": "memo"},
        {"text": "今夜は「{label}」に関する問いを置く", "bucket": "organize"},
        {"text": "今夜は「{label}」の情報を1つ確認", "bucket": "read"},
        {"text": "今夜は「{label}」の短い記録を残す", "bucket": "memo"},
        {"text": "「{label}」の輪郭をひとつ書く", "bucket": "memo"},
        {"text": "「{label}」の手がかりを1つ探す", "bucket": "read"},
    ],
}
ACTION_SOON_TEMPLATES = [
    {"text": "明日は「{label}」の手がかりを1つ探す", "bucket": "read"},
    {"text": "明日は「{label}」の数字をひとつ見る", "bucket": "read"},
    {"text": "明日は「{label}」の短いメモを残す", "bucket": "memo"},
    {"text": "明日は「{label}」を1行だけ整理する", "bucket": "organize"},
    {"text": "明日は「{label}」の問いを1つ置く", "bucket": "organize"},
]
POLICY_ACTION_TEMPLATES = [
    {"text": "制度「{policy}」を1分だけ開く", "bucket": "read"},
    {"text": "制度「{policy}」の条件を1行メモ", "bucket": "memo"},
    {"text": "制度「{policy}」の窓口を静かに確認", "bucket": "read"},
]
ACTION_BUCKET_TERMS = {
    "memo": ["メモ", "書", "記録", "残す"],
    "read": ["読む", "開く", "調べ", "確認", "チェック", "把握"],
    "organize": ["整理", "分類", "並べ", "問い"],
    "connect": ["送る", "下書き", "ひと言"],
}
PAIN_CLASSIFY_PROMPT = (
    "You classify Tokyo late-night search terms. "
    "For each term, return an object with fields: term, pain_score (0-1), "
    "category, display_label. "
    "category must be one of: "
    + ", ".join(list(PAIN_CATEGORIES.keys()) + ["unknown"])
    + ". "
    "pain_score reflects whether the term expresses distress or unmet need. "
    "display_label should be short, softened Japanese for UI. "
    "Return ONLY a JSON array."
)
PAIN_EXTRACT_PROMPT = (
    "You extract concrete pain signals from unstructured text. "
    "Return a JSON array of objects with fields: pain_term, category, intensity, "
    "evidence, location_hint, actor, urgency. "
    "category must be one of: "
    + ", ".join(list(PAIN_CATEGORIES.keys()) + ["unknown"])
    + ". "
    "intensity is 0-1. urgency is one of: low, medium, high. "
    "Keep pain_term short and specific. evidence should be a short snippet. "
    "Return ONLY a JSON array."
)
WARD_EXTRACT_PROMPT = (
    "You extract Tokyo 23 ward names mentioned or implied in the text. "
    "Choose ONLY from the provided ward list. "
    "Return ONLY a JSON array of ward names."
)


class SearchRequest(BaseModel):
    query: str


class SearchResponse(BaseModel):
    query: str
    display_label: str
    display_label_source: str
    label_error: str | None
    judgement: dict[str, Any]
    gov: dict[str, Any]
    location: dict[str, Any]
    points: list[dict[str, float]]
    policy: dict[str, Any]
    pain_extraction: list[dict[str, Any]]
    pain_extraction_error: str | None
    night_action: str | None
    night_action_source: str
    night_action_error: str | None
    night_translation: str | None = None
    night_translation_source: str = "none"
    night_translation_error: str | None = None
    whisper_stream: list[dict[str, str]] = Field(default_factory=list)
    whisper_stream_source: str = "none"
    whisper_stream_error: str | None = None
    action_steps: dict[str, str] = Field(default_factory=dict)
    action_steps_source: str = "none"
    action_steps_error: str | None = None
    night_signal: dict[str, Any] = Field(default_factory=dict)
    night_narrative: str | None
    night_narrative_source: str
    night_narrative_error: str | None
    generated_at: str


class SearchExtrasResponse(BaseModel):
    query: str
    night_action: str | None
    night_action_source: str
    night_action_error: str | None
    night_translation: str | None
    night_translation_source: str
    night_translation_error: str | None
    whisper_stream: list[dict[str, str]] = Field(default_factory=list)
    whisper_stream_source: str
    whisper_stream_error: str | None
    action_steps: dict[str, str] = Field(default_factory=dict)
    action_steps_source: str
    action_steps_error: str | None
    pain_extraction: list[dict[str, Any]] = Field(default_factory=list)
    pain_extraction_error: str | None
    policy: dict[str, Any] | None = None
    night_signal: dict[str, Any] = Field(default_factory=dict)


class SeedItem(BaseModel):
    raw: str
    display: str


class NightSeedsResponse(BaseModel):
    seeds: list[SeedItem]
    generated_at: str
    source: str
    error: str | None


app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.environ.get("ALLOWED_ORIGINS", "").split(",")
        if origin.strip()
    ]
    or ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _parse_model_list(model_value: str) -> list[str]:
    if not model_value:
        return []
    split_items = [item.strip() for item in model_value.replace("\n", ",").split(",")]
    return [item for item in split_items if item]


def _parse_id_list(id_value: str) -> list[str]:
    if not id_value:
        return []
    return [item.strip() for item in id_value.split(",") if item.strip()]


def _dedupe_items(void_items: list[str]) -> list[str]:
    void_seen: set[str] = set()
    void_output: list[str] = []
    for void_item in void_items:
        if void_item in void_seen:
            continue
        void_seen.add(void_item)
        void_output.append(void_item)
    return void_output


def _run_parallel_tasks(
    task_map: dict[str, tuple[Callable[..., Any], tuple[Any, ...], dict[str, Any]]],
    timeouts: dict[str, float] | None = None,
    global_timeout: float | None = None,
) -> dict[str, Any]:
    if not task_map:
        return {}
    max_workers = min(6, max(1, len(task_map)))
    results: dict[str, Any] = {}
    executor = ThreadPoolExecutor(max_workers=max_workers)
    try:
        futures = {
            name: executor.submit(func, *args, **kwargs)
            for name, (func, args, kwargs) in task_map.items()
        }
        if global_timeout is not None:
            done, not_done = wait(futures.values(), timeout=global_timeout)
            for name, future in futures.items():
                if future in done:
                    try:
                        results[name] = future.result()
                    except Exception as exc:  # noqa: BLE001
                        results[name] = exc
                else:
                    results[name] = FutureTimeoutError(f"Global timeout: {global_timeout}s")
            for future in not_done:
                future.cancel()
            return results
        for name, future in futures.items():
            timeout = None
            if timeouts:
                timeout = timeouts.get(name)
            try:
                results[name] = future.result(timeout=timeout)
            except FutureTimeoutError as exc:
                results[name] = exc
                future.cancel()
            except Exception as exc:  # noqa: BLE001
                results[name] = exc
        return results
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _fallback_judgement(pain_term: str, error: str) -> dict[str, Any]:
    return {
        "pain_term": pain_term,
        "result_count": None,
        "summary": None,
        "summary_citations": [],
        "summary_sources": [],
        "void_level": "UNKNOWN",
        "void_color": "UNKNOWN",
        "error": error,
        "source_errors": [error],
    }


def _align_display_labels(pain_terms: list[str], display_terms: list[str]) -> list[str]:
    if not pain_terms:
        return []
    if not display_terms:
        return pain_terms[:]
    aligned = display_terms[: len(pain_terms)]
    if len(aligned) < len(pain_terms):
        aligned.extend(pain_terms[len(aligned) :])
    return aligned


def _resolve_topic(cry_keyword: str, default_topic: str) -> str:
    for void_topic, void_hints in VOID_TOPIC_HINTS.items():
        if any(void_hint in cry_keyword for void_hint in void_hints):
            return void_topic
    return default_topic


def _fetch_estat_list(gov_report_name: str, limit: int = 5) -> dict[str, Any]:
    void_endpoint = "https://api.e-stat.go.jp/rest/3.0/app/json/getStatsList"
    void_params = {
        "appId": ESTAT_API_KEY,
        "searchWord": gov_report_name,
        "limit": str(limit),
        "lang": "J",
    }
    void_response = requests.get(void_endpoint, params=void_params, timeout=ESTAT_TIMEOUT_SEC)
    void_response.raise_for_status()
    return void_response.json()


def _extract_estat_table(gov_payload: dict[str, Any]) -> list[dict[str, Any]]:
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


def _fetch_estat_value(gov_stats_id: str) -> dict[str, Any] | None:
    void_endpoint = "https://api.e-stat.go.jp/rest/3.0/app/json/getStatsData"
    void_params = {
        "appId": ESTAT_API_KEY,
        "statsDataId": gov_stats_id,
    }
    void_response = requests.get(void_endpoint, params=void_params, timeout=ESTAT_TIMEOUT_SEC)
    void_response.raise_for_status()
    return void_response.json()


def _extract_value_rows(gov_payload: dict[str, Any]) -> list[dict[str, Any]]:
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


def _extract_ward_weights_from_payload(
    value_payload: dict[str, Any],
) -> tuple[dict[str, float] | None, str | None]:
    if not value_payload:
        return None, "Empty payload"
    class_map = _extract_class_map(value_payload)
    if not class_map:
        return None, "Area class not found"
    value_rows = _extract_value_rows(value_payload)
    if not value_rows:
        return None, "No value rows"

    latest_by_area: dict[str, dict[str, Any]] = {}
    for row in value_rows:
        area_code = None
        for row_value in row.values():
            if isinstance(row_value, str) and row_value in class_map:
                area_code = row_value
                break
        if not area_code:
            continue
        value_text = row.get("$") or row.get("value") or row.get("@value")
        try:
            value_num = float(value_text)
        except (TypeError, ValueError):
            continue
        time_code = row.get("@time") or row.get("@TIME") or row.get("@timeCode")
        cached = latest_by_area.get(area_code)
        if not cached or (time_code or "") >= (cached.get("time") or ""):
            latest_by_area[area_code] = {"value": value_num, "time": time_code}

    if not latest_by_area:
        return None, "No ward values"

    weights = {
        class_map[code]: data["value"]
        for code, data in latest_by_area.items()
        if class_map.get(code)
    }
    if not weights:
        return None, "No ward weights"

    ward_weights = {name: value for name, value in weights.items() if name.endswith("区")}
    return ward_weights or weights, None


def _extract_latest_values(gov_value_rows: list[dict[str, Any]]) -> list[tuple[str | None, float]]:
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


def _fetch_estat_signal(cry_keyword: str) -> dict[str, Any]:
    cached = ESTAT_CACHE.get(cry_keyword)
    now = datetime.now(timezone.utc)
    if cached:
        cached_at = cached.get("at")
        if cached_at and (now - cached_at).total_seconds() < ESTAT_CACHE_TTL_SEC:
            return cached["data"]
    if not ESTAT_API_KEY:
        data = {
            "cry_keyword": cry_keyword,
            "gov_report_name": None,
            "gov_stat_value": None,
            "gov_stat_unit": None,
            "gov_stat_direction": None,
            "gov_worsening": None,
            "gov_updated_date": None,
            "gov_stat_note": "ESTAT_API_KEY is missing",
            "gov_error": "SYSTEM ERROR: GOVERNMENT DISCONNECTED",
            "gov_source_url": None,
        }
        ESTAT_CACHE[cry_keyword] = {"at": now, "data": data}
        return data
    gov_topic = _resolve_topic(cry_keyword, DEFAULT_GOV_TOPIC)
    gov_report_name = VOID_TOPIC_TO_REPORT[gov_topic]
    try:
        gov_list_payload = _fetch_estat_list(gov_report_name)
        gov_table_list = _extract_estat_table(gov_list_payload)
        gov_updated_date = None
        gov_stat_note = None
        gov_stat_value = None
        gov_stat_unit = None
        gov_worsening = None
        if gov_table_list:
            gov_first = gov_table_list[0]
            gov_updated_date = gov_first.get("UPDATED_DATE")
            gov_stat_note = gov_first.get("TITLE") or gov_first.get("STATISTICS_NAME")
        gov_stats_id = None
        if gov_table_list:
            gov_first = gov_table_list[0]
            gov_stats_id = (
                gov_first.get("@id")
                or gov_first.get("STATISTICS_DATA_ID")
                or gov_first.get("STATISTICS_CODE")
            )
        if gov_stats_id:
            gov_value_payload = _fetch_estat_value(gov_stats_id)
            if gov_value_payload:
                gov_value_rows = _extract_value_rows(gov_value_payload)
                gov_pairs = _extract_latest_values(gov_value_rows)
                gov_worsening, gov_stat_value = _calculate_worsening(gov_topic, gov_pairs)
                if gov_value_rows:
                    gov_stat_unit = gov_value_rows[0].get("@unit")
        data = {
            "cry_keyword": cry_keyword,
            "gov_report_name": gov_report_name,
            "gov_stat_value": gov_stat_value,
            "gov_stat_unit": gov_stat_unit,
            "gov_stat_direction": VOID_WORSE_DIRECTION.get(gov_topic, "higher_is_worse"),
            "gov_worsening": gov_worsening,
            "gov_updated_date": gov_updated_date,
            "gov_stat_note": gov_stat_note,
            "gov_error": None,
            "gov_source_url": "https://www.e-stat.go.jp/",
        }
        ESTAT_CACHE[cry_keyword] = {"at": now, "data": data}
        return data
    except Exception as exc:  # noqa: BLE001
        data = {
            "cry_keyword": cry_keyword,
            "gov_report_name": gov_report_name,
            "gov_stat_value": None,
            "gov_stat_unit": None,
            "gov_stat_direction": VOID_WORSE_DIRECTION.get(gov_topic, "higher_is_worse"),
            "gov_worsening": None,
            "gov_updated_date": None,
            "gov_stat_note": str(exc),
            "gov_error": "SYSTEM ERROR: GOVERNMENT DISCONNECTED",
            "gov_source_url": None,
        }
        ESTAT_CACHE[cry_keyword] = {"at": now, "data": data}
        return data


def _parse_list_literal(void_text: str) -> list[str]:
    void_text = void_text.strip()
    if not void_text:
        return []
    if "```" in void_text:
        void_text = void_text.replace("```python", "").replace("```", "").strip()
    if "[" not in void_text or "]" not in void_text:
        return []
    bracketed = void_text[void_text.find("[") : void_text.rfind("]") + 1]
    try:
        void_parsed = ast.literal_eval(bracketed)
        if isinstance(void_parsed, (list, tuple)):
            void_items = [str(void_item).strip() for void_item in void_parsed if str(void_item).strip()]
            return _dedupe_items(void_items)
    except (SyntaxError, ValueError):
        return []
    return []


def _parse_json_payload(text: str) -> Any:
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    if "```" in cleaned:
        cleaned = cleaned.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    for open_ch, close_ch in (("[", "]"), ("{", "}")):
        start = cleaned.find(open_ch)
        end = cleaned.rfind(close_ch)
        if start != -1 and end != -1 and end > start:
            snippet = cleaned[start : end + 1]
            try:
                return json.loads(snippet)
            except json.JSONDecodeError:
                try:
                    return ast.literal_eval(snippet)
                except (SyntaxError, ValueError):
                    continue
    try:
        return ast.literal_eval(cleaned)
    except (SyntaxError, ValueError):
        return None


def _fix_mojibake(text: str) -> str:
    if not text:
        return text
    if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", text):
        return text
    try:
        candidate = text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
    if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", candidate):
        return candidate
    return text


def _get_cached_search(query: str) -> dict[str, Any] | None:
    cached = SEARCH_CACHE.get(query)
    if not cached:
        return None
    cached_at = cached.get("at")
    if not cached_at:
        return None
    now = datetime.now(timezone.utc)
    if (now - cached_at).total_seconds() > SEARCH_CACHE_TTL_SEC:
        SEARCH_CACHE.pop(query, None)
        return None
    return cached.get("data")


def _set_cached_search(query: str, payload: dict[str, Any]) -> None:
    SEARCH_CACHE[query] = {"at": datetime.now(timezone.utc), "data": payload}


def _prune_pain_signal_cache(now: datetime) -> None:
    items = PAIN_SIGNAL_CACHE.get("items", [])
    if not items:
        return
    cutoff = now.timestamp() - PAIN_SIGNAL_TTL_SEC
    PAIN_SIGNAL_CACHE["items"] = [item for item in items if item.get("at", 0) >= cutoff]


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    size = min(len(vec_a), len(vec_b))
    dot = sum(vec_a[i] * vec_b[i] for i in range(size))
    norm_a = sum(vec_a[i] ** 2 for i in range(size)) ** 0.5
    norm_b = sum(vec_b[i] ** 2 for i in range(size)) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _embed_terms_gcp(
    project_id: str,
    location: str,
    model_name: str,
    terms: list[str],
) -> list[list[float]]:
    if not terms:
        return []
    if not project_id:
        raise ValueError("GCP Project ID is required for embeddings.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    if not model_name:
        raise ValueError("Embedding model name is required.")
    try:
        import vertexai
        try:
            from vertexai.language_models import TextEmbeddingModel
        except ImportError:  # pragma: no cover
            from vertexai.preview.language_models import TextEmbeddingModel
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    model = TextEmbeddingModel.from_pretrained(model_name)
    embeddings = model.get_embeddings(terms)
    return [embed.values for embed in embeddings]


def _normalize_pain_signal(entry: dict[str, Any], fallback_term: str) -> dict[str, Any] | None:
    if not isinstance(entry, dict):
        return None
    term = str(entry.get("pain_term") or entry.get("term") or fallback_term or "").strip()
    if not _is_pain_candidate(term):
        return None
    category = str(entry.get("category") or "unknown").strip().lower()
    if category not in PAIN_CATEGORIES and category != "unknown":
        category = "unknown"
    intensity = entry.get("intensity")
    try:
        intensity_value = float(intensity)
    except (TypeError, ValueError):
        intensity_value = 0.4
    intensity_value = _clamp(intensity_value, 0.0, 1.0)
    evidence = str(entry.get("evidence") or "").strip()
    location_hint = str(entry.get("location_hint") or "").strip()
    actor = str(entry.get("actor") or "").strip()
    urgency = str(entry.get("urgency") or "").strip().lower()
    if urgency not in {"low", "medium", "high"}:
        urgency = "medium" if intensity_value >= 0.6 else "low"
    return {
        "pain_term": term,
        "category": category,
        "intensity": intensity_value,
        "evidence": evidence,
        "location_hint": location_hint,
        "actor": actor,
        "urgency": urgency,
    }


def _extract_pain_signals_gcp(
    project_id: str,
    location: str,
    model_name: str,
    query: str,
    summary: str | None,
    sources: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    if not query and not summary:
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
        from vertexai.generative_models import GenerationConfig, GenerativeModel
        try:
            from vertexai.generative_models import HarmBlockThreshold, HarmCategory
        except ImportError:  # pragma: no cover
            from vertexai.preview.generative_models import HarmBlockThreshold, HarmCategory
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    safety_settings = None
    if "HarmCategory" in locals() and "HarmBlockThreshold" in locals():
        safety_settings = {
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SELF_HARM: HarmBlockThreshold.BLOCK_NONE,
        }
    source_text = json.dumps(sources or [], ensure_ascii=False)
    prompt = (
        f"{PAIN_EXTRACT_PROMPT}\n"
        f"Query: {query}\n"
        f"Summary: {summary or ''}\n"
        f"Sources: {source_text}\n"
    )
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(
                prompt,
                generation_config=GenerationConfig(
                    temperature=0.3,
                    top_p=0.8,
                    max_output_tokens=600,
                ),
            )
            payload = _parse_json_payload(getattr(response, "text", "") or "")
            if not isinstance(payload, list):
                raise ValueError(f"Gemini returned invalid pain payload for {candidate}.")
            normalized = []
            for item in payload:
                signal = _normalize_pain_signal(item, query)
                if signal:
                    normalized.append(signal)
            if not normalized:
                raise ValueError(f"Gemini returned no pain signals for {candidate}.")
            return normalized
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _apply_pain_signal_embeddings(
    signals: list[dict[str, Any]],
    project_id: str,
    location: str,
    model_name: str,
) -> list[dict[str, Any]]:
    if not signals:
        return []
    now = datetime.now(timezone.utc)
    _prune_pain_signal_cache(now)
    history_items = PAIN_SIGNAL_CACHE.get("items", [])
    history_embs = [item.get("embedding") for item in history_items if item.get("embedding")]

    terms = [signal["pain_term"] for signal in signals]
    try:
        embeddings = _embed_terms_gcp(project_id, location, model_name, terms)
    except Exception as exc:  # noqa: BLE001
        for signal in signals:
            signal["novelty_score"] = None
            signal["signal_score"] = signal.get("intensity", 0.4)
            signal["embedding_error"] = str(exc)
        return signals

    for signal, embedding in zip(signals, embeddings):
        max_sim = 0.0
        for history_emb in history_embs:
            sim = _cosine_similarity(embedding, history_emb)
            if sim > max_sim:
                max_sim = sim
        novelty = max(0.0, min(1.0, 1 - max_sim))
        intensity = signal.get("intensity", 0.4)
        signal_score = (0.7 * intensity) + (0.3 * novelty)
        signal.update(
            {
                "novelty_score": novelty,
                "signal_score": signal_score,
                "embedding_model": model_name,
                "embedding_error": None,
            }
        )
        history_items.append(
            {
                "term": signal.get("pain_term"),
                "embedding": embedding,
                "at": now.timestamp(),
            }
        )
    PAIN_SIGNAL_CACHE["items"] = history_items
    return signals


def _filter_pain_signals_by_score(signals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not signals:
        return []
    terms = _dedupe_items([signal.get("pain_term", "") for signal in signals if signal.get("pain_term")])
    if not terms:
        return []
    profiles = _get_pain_profiles(terms)
    profile_map = {profile.get("term"): profile for profile in profiles if profile.get("term")}
    filtered: list[dict[str, Any]] = []
    for signal in signals:
        term = signal.get("pain_term") or ""
        profile = profile_map.get(term)
        pain_score = profile.get("pain_score") if profile else None
        keep = False
        if pain_score is not None and pain_score >= PAIN_SCORE_THRESHOLD:
            keep = True
        if not keep and signal.get("intensity", 0.0) >= 0.7 and _contains_pain_hint(term):
            keep = True
        if keep:
            if pain_score is not None:
                signal["pain_score"] = pain_score
                signal["pain_score_source"] = profile.get("source")
            filtered.append(signal)
    return filtered


def _filter_seed_terms_by_pain_score(terms: list[str]) -> list[str]:
    if not terms:
        return []
    profiles = _get_pain_profiles(terms)
    profile_map = {profile.get("term"): profile for profile in profiles if profile.get("term")}
    filtered: list[str] = []
    for term in terms:
        profile = profile_map.get(term)
        pain_score = profile.get("pain_score") if profile else None
        source = profile.get("source") if profile else None
        category = profile.get("category") if profile else None
        if pain_score is not None and pain_score >= PAIN_SCORE_THRESHOLD:
            if source and source != "heuristic":
                filtered.append(term)
                continue
            if category and category != "unknown":
                filtered.append(term)
                continue
        if _contains_pain_hint(term):
            filtered.append(term)
    if filtered:
        return filtered
    return [term for term in terms if _contains_pain_hint(term)]


def _is_seed_fragment(term: str) -> bool:
    if not term:
        return True
    for prefix in SEED_REJECT_PREFIXES:
        if term.startswith(prefix):
            return True
    for suffix in SEED_REJECT_SUFFIXES:
        if term.endswith(suffix):
            return True
    return False


def _rank_seed_candidates(candidates: list[str], counts: dict[str, int]) -> list[str]:
    if not candidates:
        return []
    profiles = _get_pain_profiles(candidates)
    profile_map = {profile.get("term"): profile for profile in profiles if profile.get("term")}
    max_count = max(counts.values()) if counts else 1
    ranked: list[tuple[float, float, int, str]] = []
    for term in candidates:
        count_value = counts.get(term, 0)
        count_score = count_value / max_count if max_count else 0.0
        profile = profile_map.get(term)
        pain_score = profile.get("pain_score") if profile else 0.0
        source = profile.get("source") if profile else None
        category = profile.get("category") if profile else None
        if source == "heuristic" and category == "unknown":
            pain_score = 0.0
        if category and category != "unknown":
            pain_score = min(1.0, pain_score + 0.1)
        combined = pain_score * NIGHT_SEED_PAIN_WEIGHT + count_score * (1 - NIGHT_SEED_PAIN_WEIGHT)
        ranked.append((combined, pain_score, count_value, term))
    if any(item[1] >= NIGHT_SEED_MIN_PAIN_SCORE for item in ranked):
        ranked = [item for item in ranked if item[1] >= NIGHT_SEED_MIN_PAIN_SCORE]
    ranked.sort(reverse=True)
    return [item[3] for item in ranked][:NIGHT_SIGNAL_TOP_LIMIT]


def _filter_seed_terms_by_signal(terms: list[dict[str, Any]]) -> list[str]:
    if not terms:
        return []
    ordered = sorted(terms, key=lambda item: item.get("count") or 0, reverse=True)
    candidates: list[str] = []
    counts: dict[str, int] = {}
    for item in ordered:
        term = item.get("term")
        if not term:
            continue
        term = _fix_mojibake(str(term))
        if not _is_seed_candidate(term):
            continue
        if _is_seed_fragment(term):
            continue
        count = item.get("count")
        try:
            count_value = int(count) if count is not None else 0
        except (TypeError, ValueError):
            count_value = 0
        counts[term] = max(counts.get(term, 0), count_value)
        if count_value >= NIGHT_SEED_MIN_COUNT:
            candidates.append(term)
    candidates = _dedupe_items(candidates) if candidates else []
    if not candidates:
        for item in ordered:
            term = item.get("term")
            if not term:
                continue
            term = _fix_mojibake(str(term))
            if not _is_seed_candidate(term):
                continue
            if _is_seed_fragment(term):
                continue
            count = item.get("count")
            try:
                count_value = int(count) if count is not None else 0
            except (TypeError, ValueError):
                count_value = 0
            counts[term] = max(counts.get(term, 0), count_value)
            candidates.append(term)
        candidates = _dedupe_items(candidates)
    return _rank_seed_candidates(candidates, counts)

def _is_pain_candidate(term: str) -> bool:
    if not term or len(term) < 2:
        return False
    if term in PAIN_STOPWORDS:
        return False
    if re.fullmatch(r"\d+", term):
        return False
    if re.fullmatch(r"[ぁ-ん]+", term) and len(term) <= 2:
        return False
    return True


def _contains_pain_hint(term: str) -> bool:
    if not term:
        return False
    return any(hint in term for hint in SEED_HINT_KEYWORDS)


def _is_japanese_term(term: str) -> bool:
    if not term:
        return False
    return bool(re.search(r"[ぁ-んァ-ヶ一-龯]", term))


def _safe_prompt_keyword(keyword: str, display_label: str | None) -> str:
    candidate = keyword or ""
    if not candidate:
        return display_label or "夜の揺れ"
    if any(term in candidate for term in SENSITIVE_KEYWORDS):
        return display_label or "夜の揺れ"
    return candidate


def _fallback_whisper_stream(display_label: str, count: int = 5) -> list[dict[str, str]]:
    label = display_label or "今夜"
    prefixes = ["まだ", "ふっと", "なんとなく", "少しだけ", "理由もなく"]
    cores = ["落ち着かない", "言葉にならない", "眠りが遠い", "息が浅い", "輪郭がぼやける"]
    suffixes = ["気がする", "まま", "みたい", "だけ", "感じ"]
    templates = [
        "{prefix}{core}{suffix}",
        "{label}が頭に残る",
        "{label}の気配が離れない",
        "{prefix}{label}が静かに続く",
    ]
    output: list[dict[str, str]] = []
    for idx in range(count):
        template = random.choice(templates)
        text = template.format(
            prefix=random.choice(prefixes),
            core=random.choice(cores),
            suffix=random.choice(suffixes),
            label=label,
        )
        output.append(
            {
                "time": WHISPER_TIME_LABELS[idx % len(WHISPER_TIME_LABELS)],
                "text": text,
            }
        )
    return output


def _is_seed_candidate(term: str) -> bool:
    term = term.strip()
    if not term:
        return False
    if not _is_japanese_term(term):
        return False
    if term in SEED_STOPWORDS:
        return False
    if any(stop in term for stop in SEED_REJECT_SUBSTRINGS):
        return False
    if not _is_pain_candidate(term):
        return False
    if re.fullmatch(r"[ぁ-ん]+", term) and len(term) <= 2:
        return False
    if len(term) <= 2 and not re.search(r"[一-龯]", term):
        return False
    if any(hint in term for hint in SEED_HINT_KEYWORDS):
        return True
    if re.fullmatch(r"[ぁ-ん]+", term) and len(term) >= 4:
        return True
    if re.search(r"[一-龯]", term) and len(term) >= 3:
        return True
    if re.search(r"[ァ-ヶー]", term) and len(term) >= 4:
        return True
    return False


def _load_category_stats_map() -> dict[str, str]:
    if not TOKYO_WARD_STATS_MAP:
        return {}
    try:
        parsed = json.loads(TOKYO_WARD_STATS_MAP)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(key): str(value) for key, value in parsed.items() if value}


def _clean_action_text(void_text: str) -> str:
    void_text = (void_text or "").strip()
    if not void_text:
        return ""
    if "```" in void_text:
        void_text = void_text.replace("```", "")
    void_text = void_text.strip().strip('"').strip("'").strip()
    first_line = void_text.splitlines()[0].strip()
    if first_line.startswith(("-", "•")):
        first_line = first_line[1:].strip()
    if len(first_line) > 60:
        first_line = first_line[:60].rstrip("、。") + "…"
    return first_line


def _clean_narrative_text(void_text: str) -> str:
    void_text = (void_text or "").strip()
    if not void_text:
        return ""
    if "```" in void_text:
        void_text = void_text.replace("```", "")
    void_text = re.sub(r"\s+", " ", void_text)
    void_text = void_text.strip().strip('"').strip("'").strip()
    return void_text


def _contains_banned_narrative(void_text: str) -> bool:
    return any(word in void_text for word in NARRATIVE_BANNED_WORDS)


def _clean_translation_text(void_text: str) -> str:
    void_text = (void_text or "").strip()
    if not void_text:
        return ""
    if "```" in void_text:
        void_text = void_text.replace("```", "")
    void_text = void_text.strip().strip('"').strip("'").strip()
    first_line = void_text.splitlines()[0].strip()
    if len(first_line) > 40:
        first_line = first_line[:40].rstrip("、。") + "…"
    return first_line


def _clean_whisper_text(void_text: str) -> str:
    void_text = (void_text or "").strip()
    if not void_text:
        return ""
    if "```" in void_text:
        void_text = void_text.replace("```", "")
    void_text = void_text.strip().strip('"').strip("'").strip()
    first_line = void_text.splitlines()[0].strip()
    if len(first_line) > 32:
        first_line = first_line[:32].rstrip("、。") + "…"
    return first_line


def _map_terms_to_topic_labels(terms: list[str]) -> list[str]:
    topic_labels: list[str] = []
    for term in terms:
        for config in PAIN_CATEGORIES.values():
            keywords = config.get("keywords") or []
            if any(keyword in term for keyword in keywords):
                label = config.get("label")
                if label:
                    topic_labels.append(label)
    return _dedupe_items(topic_labels)


def _normalize_action_text(action_text: str) -> str:
    cleaned = (action_text or "").strip()
    if not cleaned:
        return ""
    cleaned = re.sub(r"「.*?」", "「X」", cleaned)
    cleaned = re.sub(r"[\"'、。・\s　]", "", cleaned)
    return cleaned


def _infer_action_bucket(action_text: str) -> str | None:
    for bucket, terms in ACTION_BUCKET_TERMS.items():
        if any(term in action_text for term in terms):
            return bucket
    return None


def _prune_action_history(now: datetime) -> None:
    if not ACTION_HISTORY:
        return
    ACTION_HISTORY[:] = [
        item for item in ACTION_HISTORY if (now - item["at"]).total_seconds() < ACTION_HISTORY_TTL_SEC
    ]
    if len(ACTION_HISTORY) > ACTION_HISTORY_MAX:
        ACTION_HISTORY[:] = ACTION_HISTORY[-ACTION_HISTORY_MAX:]


def _get_recent_actions(limit: int = 6) -> list[str]:
    now = datetime.now(timezone.utc)
    _prune_action_history(now)
    recent: list[str] = []
    seen: set[str] = set()
    for item in reversed(ACTION_HISTORY):
        action_text = item.get("text") or ""
        normalized = _normalize_action_text(action_text)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        recent.append(action_text)
        if len(recent) >= limit:
            break
    return recent


def _register_action(action_text: str) -> None:
    cleaned = (action_text or "").strip()
    if not cleaned:
        return
    now = datetime.now(timezone.utc)
    ACTION_HISTORY.append({"text": cleaned, "at": now})
    _prune_action_history(now)


def _select_action_template(
    templates: list[dict[str, str]],
    avoid_buckets: set[str],
    avoid_texts: set[str],
) -> dict[str, str]:
    candidates = [
        template
        for template in templates
        if template.get("bucket") not in avoid_buckets
        and _normalize_action_text(template.get("text", "")) not in avoid_texts
    ]
    if not candidates:
        candidates = templates[:]
    return random.choice(candidates)


def _fallback_action(
    display_label: str,
    void_level: str | None,
    recent_actions: list[str] | None = None,
) -> str:
    label = display_label or "いまの不安"
    recent_actions = recent_actions or []
    avoid_texts = {_normalize_action_text(text) for text in recent_actions if text}
    avoid_buckets = set()
    if recent_actions:
        last_bucket = _infer_action_bucket(recent_actions[0])
        if last_bucket:
            avoid_buckets.add(last_bucket)
    key = "unknown"
    if void_level == "LOW_VOID":
        key = "low"
    elif void_level == "DEEP_VOID":
        key = "deep"
    template = _select_action_template(ACTION_TEMPLATES[key], avoid_buckets, avoid_texts)
    return template["text"].format(label=label)


def _fallback_action_steps(
    display_label: str,
    void_level: str | None,
    policy_name: str | None,
    now_action: str | None = None,
    recent_actions: list[str] | None = None,
) -> dict[str, str]:
    label = display_label or "いまの不安"
    recent_actions = recent_actions or []
    avoid_texts = {_normalize_action_text(text) for text in recent_actions if text}
    avoid_buckets = set()
    if recent_actions:
        last_bucket = _infer_action_bucket(recent_actions[0])
        if last_bucket:
            avoid_buckets.add(last_bucket)
    now_text = now_action or _fallback_action(label, void_level, recent_actions=recent_actions)
    avoid_texts.add(_normalize_action_text(now_text))
    soon_template = _select_action_template(ACTION_SOON_TEMPLATES, avoid_buckets, avoid_texts)
    soon_text = soon_template["text"].format(label=label)
    policy_text = ""
    if policy_name:
        policy_template = _select_action_template(POLICY_ACTION_TEMPLATES, avoid_buckets, avoid_texts)
        policy_text = policy_template["text"].format(policy=policy_name)
    return {"now": now_text, "soon": soon_text, "policy": policy_text}


def _is_action_duplicate(action_text: str, recent_actions: list[str]) -> bool:
    if not action_text:
        return True
    normalized = _normalize_action_text(action_text)
    if not normalized:
        return True
    recent_normalized = {_normalize_action_text(text) for text in recent_actions if text}
    return normalized in recent_normalized


def _get_trend_terms_for_narrative(query: str) -> list[str]:
    terms: list[str] = []
    if NIGHT_SIGNAL_MCP_URL:
        try:
            terms = asyncio.run(
                _fetch_night_signal_terms_mcp(
                    NIGHT_SIGNAL_MCP_URL,
                    NIGHT_SIGNAL_WINDOW_MIN,
                    NIGHT_NARRATIVE_TOP_LIMIT,
                    NIGHT_SIGNAL_NIGHT_ONLY,
                )
            )
        except Exception:
            terms = []
    if not terms:
        cached = SEED_CACHE.get("seeds") or []
        terms = cached[:NIGHT_NARRATIVE_TOP_LIMIT] if cached else []
    if not terms and query:
        terms = [query]
    return _dedupe_items([term for term in terms if term])


def _get_night_signal_snapshot() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    cached_at = NIGHT_SIGNAL_CACHE.get("at")
    if cached_at and (now - cached_at).total_seconds() < NIGHT_SIGNAL_CACHE_TTL_SEC:
        return {
            "window_min": NIGHT_SIGNAL_WINDOW_MIN,
            "night_only": NIGHT_SIGNAL_NIGHT_ONLY,
            "terms": NIGHT_SIGNAL_CACHE.get("terms", []),
            "source": NIGHT_SIGNAL_CACHE.get("source"),
            "error": NIGHT_SIGNAL_CACHE.get("error"),
        }
    terms: list[dict[str, Any]] = []
    source = "none"
    error = None
    if NIGHT_SIGNAL_MCP_URL:
        try:
            terms = asyncio.run(
                _fetch_night_signal_terms_mcp_with_counts(
                    NIGHT_SIGNAL_MCP_URL,
                    NIGHT_SIGNAL_WINDOW_MIN,
                    NIGHT_SIGNAL_TOP_LIMIT,
                    NIGHT_SIGNAL_NIGHT_ONLY,
                )
            )
            source = "night-signal-mcp"
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
    NIGHT_SIGNAL_CACHE.update(
        {
            "at": now,
            "terms": terms,
            "source": source,
            "error": error,
        }
    )
    return {
        "window_min": NIGHT_SIGNAL_WINDOW_MIN,
        "night_only": NIGHT_SIGNAL_NIGHT_ONLY,
        "terms": terms,
        "source": source,
        "error": error,
    }


def _match_night_signal_term(
    query: str,
    display_label: str,
    terms: list[dict[str, Any]],
) -> tuple[str | None, int | None]:
    if not terms:
        return None, None
    candidates: list[tuple[int, str]] = []
    query = query or ""
    label = display_label or ""
    for item in terms:
        term = str(item.get("term") or "")
        if not term:
            continue
        count = item.get("count")
        try:
            count_value = int(count)
        except (TypeError, ValueError):
            count_value = None
        if term == query or term == label:
            if count_value is not None:
                candidates.append((count_value, term))
                continue
        if term in query or query in term or term in label or label in term:
            if count_value is not None:
                candidates.append((count_value, term))
    if not candidates:
        return None, None
    count_value, term = max(candidates, key=lambda item: item[0])
    return term, count_value


def _build_night_narrative(
    query: str,
    display_label: str,
    summary: str | None,
    category_label: str | None = None,
) -> tuple[str | None, str, str | None]:
    narrative_terms = _get_trend_terms_for_narrative(query)
    topic_labels = _map_terms_to_topic_labels(narrative_terms)
    if category_label:
        topic_labels = _dedupe_items([category_label] + topic_labels)
    safe_keyword = category_label or display_label or query
    try:
        narrative_text = _fetch_night_narrative_gcp(
            PROJECT_ID,
            VERTEXAI_LOCATION,
            VERTEXAI_MODEL,
            NIGHT_NARRATIVE_STYLE,
            NARRATIVE_BANNED_WORDS,
            topic_labels,
            safe_keyword,
            safe_keyword,
            summary,
        )
        return narrative_text, "gemini", None
    except Exception as exc:  # noqa: BLE001
        return None, "none", str(exc)


def _build_query_translation(
    query: str,
    display_label: str,
    summary: str | None,
) -> tuple[str | None, str, str | None]:
    try:
        text = _fetch_query_translation_gcp(
            PROJECT_ID,
            VERTEXAI_LOCATION,
            VERTEXAI_MODEL,
            query,
            display_label,
            summary,
        )
        return text, "gemini", None
    except Exception as exc:  # noqa: BLE001
        fallback = display_label or query
        return fallback, "fallback", str(exc)


def _build_whisper_stream(
    query: str,
    display_label: str,
    summary: str | None,
    signal_terms: list[dict[str, Any]],
    recent_actions: list[str] | None = None,
) -> tuple[list[dict[str, str]], str, str | None]:
    try:
        items = _fetch_whisper_stream_gcp(
            PROJECT_ID,
            VERTEXAI_LOCATION,
            VERTEXAI_MODEL,
            query,
            display_label,
            summary,
            signal_terms,
            recent_actions=recent_actions,
        )
        return items, "gemini", None
    except Exception as exc:  # noqa: BLE001
        return [], "none", str(exc)


def _build_action_steps(
    query: str,
    display_label: str,
    summary: str | None,
    policy_name: str | None,
    now_action: str | None,
    recent_actions: list[str] | None = None,
) -> tuple[dict[str, str], str, str | None]:
    try:
        steps = _fetch_action_steps_gcp(
            PROJECT_ID,
            VERTEXAI_LOCATION,
            VERTEXAI_MODEL,
            query,
            display_label,
            summary,
            policy_name,
            recent_actions=recent_actions,
        )
        return steps, "gemini", None
    except Exception as exc:  # noqa: BLE001
        fallback_steps = _fallback_action_steps(
            display_label,
            None,
            policy_name,
            now_action=now_action,
            recent_actions=recent_actions,
        )
        return fallback_steps, "fallback", str(exc)


def _parse_policy_id(text: str) -> str | None:
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    if "```" in cleaned:
        cleaned = cleaned.replace("```json", "").replace("```", "").strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict) and parsed.get("id"):
            return str(parsed["id"]).strip()
        if isinstance(parsed, str):
            return parsed.strip()
    except Exception:
        pass
    match = re.search(r"id\"?\s*[:=]\s*\"?([a-zA-Z0-9_\-]+)\"?", cleaned)
    if match:
        return match.group(1)
    if len(cleaned.split()) == 1:
        return cleaned
    return None


def _contains_any(text: str, keywords: list[str]) -> bool:
    return any(keyword in text for keyword in keywords)


def _detect_budget_amount(text: str) -> bool:
    yen_pattern = r"\d{1,3}(?:,\d{3})*(?:\.\d+)?\s*(円|万円|千円|億円|百万円)"
    en_pattern = r"\d+(?:\.\d+)?\s*(million|billion|trillion|yen|jpy|usd)"
    return bool(re.search(yen_pattern, text) or re.search(en_pattern, text, flags=re.IGNORECASE))


def _detect_timeline(text: str) -> bool:
    jp_pattern = r"(20\d{2}|令和\d+|\d{4})\s*(年|年度)|\d{1,2}月"
    en_pattern = r"FY\s?\d{2,4}|\b20\d{2}\b"
    return bool(re.search(jp_pattern, text) or re.search(en_pattern, text, flags=re.IGNORECASE))


def _match_policy_by_keywords(
    query: str,
    display_label: str,
    summary: str | None,
    catalog: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, int]:
    if not catalog:
        return None, 0
    text = " ".join([query or "", display_label or "", summary or ""]).lower()
    best_policy = None
    best_score = 0
    for policy in catalog:
        keywords = policy.get("keywords") or []
        score = sum(1 for keyword in keywords if keyword and keyword.lower() in text)
        min_score = int(policy.get("min_score") or 1)
        if score < min_score:
            continue
        if score > best_score:
            best_score = score
            best_policy = policy
    if best_score == 0:
        return None, 0
    return best_policy, best_score


def _is_water_point(lat: float, lon: float) -> bool:
    for zone in TOKYO_WATER_ZONES:
        if (
            zone["min_lat"] <= lat <= zone["max_lat"]
            and zone["min_lon"] <= lon <= zone["max_lon"]
        ):
            return True
    return False


def _load_tokyo_wards() -> None:
    if WARD_ENTRIES:
        return
    if not TOKYO_WARD_GEOJSON.exists():
        return
    try:
        from shapely.geometry import shape
        from shapely.prepared import prep
    except Exception:  # noqa: BLE001
        return
    raw = json.loads(TOKYO_WARD_GEOJSON.read_text(encoding="utf-8"))
    features = raw.get("features", [])
    for feature in features:
        props = feature.get("properties", {})
        name_en = props.get("NAME_2") or ""
        name_jp = props.get("NL_NAME_2") or name_en
        geom = shape(feature.get("geometry"))
        if geom.is_empty:
            continue
        centroid = geom.centroid
        WARD_ENTRIES.append(
            {
                "name_en": name_en,
                "name_jp": name_jp,
                "geometry": geom,
                "geometry_prep": prep(geom),
                "bounds": geom.bounds,
                "area": geom.area,
                "centroid": (centroid.x, centroid.y),
            }
        )


def _build_ward_aliases() -> dict[str, str]:
    cached = WARD_ALIAS_CACHE.get("aliases")
    if cached:
        return cached
    aliases: dict[str, str] = {}
    for entry in WARD_ENTRIES:
        name = entry.get("name_jp") or ""
        if not name:
            continue
        aliases[name] = name
        if name.endswith("区"):
            short = name[:-1]
            if len(short) >= 2:
                aliases[short] = name
    WARD_ALIAS_CACHE["aliases"] = aliases
    return aliases


def _extract_ward_mentions(text: str) -> list[str]:
    if not text:
        return []
    _load_tokyo_wards()
    if not WARD_ENTRIES:
        return []
    aliases = _build_ward_aliases()
    found: list[str] = []
    for alias, canonical in aliases.items():
        if alias and alias in text:
            found.append(canonical)
    return _dedupe_items(found)


def _extract_ward_mentions_gcp(
    project_id: str,
    location: str,
    model_name: str,
    query: str,
    summary: str | None,
) -> list[str]:
    _load_tokyo_wards()
    if not WARD_ENTRIES:
        return []
    if not project_id:
        raise ValueError("GCP Project ID is required for Gemini.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    models = _parse_model_list(model_name)
    if not models:
        raise ValueError("Gemini model name is required.")
    ward_list = [entry["name_jp"] for entry in WARD_ENTRIES if entry.get("name_jp")]
    prompt = (
        f"{WARD_EXTRACT_PROMPT}\n"
        f"Ward list: {json.dumps(ward_list, ensure_ascii=False)}\n"
        f"Query: {query}\n"
        f"Summary: {summary or ''}\n"
    )
    try:
        import vertexai
        from vertexai.generative_models import (
            GenerationConfig,
            GenerativeModel,
            HarmBlockThreshold,
            HarmCategory,
        )
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(
                prompt,
                generation_config=GenerationConfig(
                    temperature=0.2,
                    top_p=0.8,
                    max_output_tokens=200,
                ),
            )
            payload = _parse_json_payload(getattr(response, "text", "") or "")
            if not isinstance(payload, list):
                raise ValueError(f"Gemini returned invalid ward payload for {candidate}.")
            selected = [str(item).strip() for item in payload if str(item).strip()]
            selected = [item for item in selected if item in ward_list]
            return _dedupe_items(selected)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")

def _load_policy_catalog() -> tuple[list[dict[str, Any]], str | None]:
    cached = POLICY_CATALOG_CACHE.get("items")
    if cached is not None:
        return cached, POLICY_CATALOG_CACHE.get("error")
    if not POLICY_CATALOG_PATH.exists():
        POLICY_CATALOG_CACHE.update({"items": [], "error": "Policy catalog missing"})
        return [], "Policy catalog missing"
    try:
        raw = json.loads(POLICY_CATALOG_PATH.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        POLICY_CATALOG_CACHE.update({"items": [], "error": str(exc)})
        return [], str(exc)
    if not isinstance(raw, list):
        POLICY_CATALOG_CACHE.update({"items": [], "error": "Policy catalog is not a list"})
        return [], "Policy catalog is not a list"
    items = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        if not entry.get("id") or not entry.get("name") or not entry.get("url"):
            continue
        entry.setdefault("summary", "")
        entry.setdefault("keywords", [])
        entry.setdefault("scope", "")
        items.append(entry)
    POLICY_CATALOG_CACHE.update({"items": items, "error": None})
    return items, None


def _extract_class_map(gov_payload: dict[str, Any]) -> dict[str, str]:
    class_objects = (
        gov_payload.get("GET_STATS_DATA", {})
        .get("STATISTICAL_DATA", {})
        .get("CLASS_INF", {})
        .get("CLASS_OBJ", [])
    )
    if isinstance(class_objects, dict):
        class_objects = [class_objects]
    area_obj = None
    for obj in class_objects:
        obj_id = (obj.get("@id") or obj.get("ID") or "").lower()
        obj_name = (obj.get("@name") or obj.get("NAME") or "")
        if "area" in obj_id or "地域" in obj_name:
            area_obj = obj
            break
    if not area_obj:
        return {}
    class_list = area_obj.get("CLASS", [])
    if isinstance(class_list, dict):
        class_list = [class_list]
    mapping = {}
    for item in class_list:
        code = item.get("@code") or item.get("CODE")
        name = item.get("@name") or item.get("NAME")
        if code and name:
            mapping[str(code)] = str(name)
    return mapping


def _get_row_value(row: dict[str, Any], keys: list[str]) -> str | None:
    for key in keys:
        if key in row:
            return row[key]
    return None


def _fetch_tokyo_ward_weights_from_estat() -> tuple[dict[str, float] | None, str | None]:
    if not ESTAT_API_KEY:
        return None, "ESTAT_API_KEY is missing"
    stats_id = TOKYO_WARD_STATS_ID
    if not stats_id:
        try:
            payload = _fetch_estat_list("東京都区部 人口")
            tables = _extract_estat_table(payload)
            stats_id = None
            for table in tables:
                title = table.get("TITLE") or ""
                stats_name = table.get("STATISTICS_NAME") or ""
                if "東京都区部" in title or "東京都区部" in stats_name:
                    stats_id = (
                        table.get("@id")
                        or table.get("STATISTICS_DATA_ID")
                        or table.get("STATISTICS_CODE")
                    )
                    break
            if not stats_id and tables:
                first = tables[0]
                stats_id = (
                    first.get("@id")
                    or first.get("STATISTICS_DATA_ID")
                    or first.get("STATISTICS_CODE")
                )
        except Exception as exc:  # noqa: BLE001
            return None, str(exc)
    if not stats_id:
        return None, "Tokyo ward stats ID not found"

    try:
        value_payload = _fetch_estat_value(stats_id)
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)
    weights, error = _extract_ward_weights_from_payload(value_payload)
    if weights:
        return weights, None
    return None, error


def _pick_estat_table(tables: list[dict[str, Any]]) -> dict[str, Any] | None:
    candidates = []
    for table in tables:
        title = table.get("TITLE") or ""
        stats_name = table.get("STATISTICS_NAME") or ""
        text = f"{title} {stats_name}"
        rank = 0
        if "東京都区部" in text:
            rank = 2
        elif "東京都" in text or "東京" in text:
            rank = 1
        if rank:
            candidates.append((rank, table))
    if not candidates:
        return None
    candidates.sort(
        key=lambda item: (
            item[0],
            item[1].get("UPDATED_DATE") or "",
            item[1].get("TITLE") or "",
        ),
        reverse=True,
    )
    return candidates[0][1]


def _resolve_stats_id_for_category(category: str) -> tuple[str | None, str | None, str | None]:
    if not category:
        return None, None, "Category missing"
    override = _load_category_stats_map()
    if category in override:
        return override[category], "env", None
    config = PAIN_CATEGORIES.get(category)
    if not config:
        return None, None, "Unknown category"
    queries = config.get("queries") or []
    for query in queries:
        try:
            payload = _fetch_estat_list(query, limit=20)
        except Exception:
            continue
        tables = _extract_estat_table(payload)
        picked = _pick_estat_table(tables)
        if not picked:
            continue
        stats_id = (
            picked.get("@id")
            or picked.get("STATISTICS_DATA_ID")
            or picked.get("STATISTICS_CODE")
        )
        title = picked.get("TITLE") or picked.get("STATISTICS_NAME")
        if stats_id:
            return str(stats_id), str(title) if title else None, None
    return None, None, "No matching e-Stat table"


def _fetch_tokyo_ward_weights_for_category(
    category: str,
) -> tuple[dict[str, float] | None, str | None, str | None]:
    stats_id, title, error = _resolve_stats_id_for_category(category)
    if not stats_id:
        return None, None, error
    try:
        value_payload = _fetch_estat_value(stats_id)
    except Exception as exc:  # noqa: BLE001
        return None, title, str(exc)
    weights, weight_error = _extract_ward_weights_from_payload(value_payload or {})
    if weights:
        return weights, title, None
    return None, title, weight_error


def _resolve_ward_weights() -> tuple[list[float], str, str | None]:
    _load_tokyo_wards()
    if not WARD_ENTRIES:
        return [], "データ不足", "区ポリゴンが見つかりません"
    now = datetime.now(timezone.utc)
    cached_at = WARD_WEIGHT_CACHE.get("at")
    if cached_at and (now - cached_at).total_seconds() < WARD_WEIGHT_TTL_SEC:
        return (
            WARD_WEIGHT_CACHE.get("weights", []),
            WARD_WEIGHT_CACHE.get("source") or "fallback",
            WARD_WEIGHT_CACHE.get("note"),
        )

    weights = []
    source = "23区面積（フォールバック）"
    note = None
    estat_weights, estat_error = _fetch_tokyo_ward_weights_from_estat()
    if estat_weights:
        source = "e-Stat 人口（23区）"
        for entry in WARD_ENTRIES:
            weights.append(estat_weights.get(entry["name_jp"], 0.0))
        if sum(weights) == 0:
            weights = []
            source = "23区面積（フォールバック）"
            note = "e-Stat人口が取得できませんでした"
    else:
        note = estat_error

    if not weights:
        source = "23区面積（フォールバック）"
        weights = [entry["area"] for entry in WARD_ENTRIES]

    total = sum(weights)
    if total <= 0:
        weights = [1.0] * len(WARD_ENTRIES)
        total = float(len(WARD_ENTRIES))
        source = "一様分布（フォールバック）"

    normalized = [weight / total for weight in weights]
    WARD_WEIGHT_CACHE.update({"at": now, "weights": normalized, "source": source, "note": note})
    return normalized, source, note


def _resolve_ward_weights_by_category(
    category: str | None,
) -> tuple[list[float], str, str | None, str | None]:
    _load_tokyo_wards()
    if not WARD_ENTRIES:
        return [], "データ不足", "区ポリゴンが見つかりません", None
    if not category or category == "unknown":
        weights, source, note = _resolve_ward_weights()
        return weights, source, note, None
    now = datetime.now(timezone.utc)
    cached = WARD_CATEGORY_CACHE.get(category)
    if cached:
        cached_at = cached.get("at")
        if cached_at and (now - cached_at).total_seconds() < WARD_CATEGORY_TTL_SEC:
            return (
                cached.get("weights", []),
                cached.get("source") or "fallback",
                cached.get("note"),
                cached.get("dataset"),
            )

    weights: list[float] = []
    source = "23区面積（フォールバック）"
    note = None
    dataset = None
    estat_weights, dataset, estat_error = _fetch_tokyo_ward_weights_for_category(category)
    if estat_weights:
        source = f"e-Stat {dataset or '区別統計'}"
        for entry in WARD_ENTRIES:
            weights.append(estat_weights.get(entry["name_jp"], 0.0))
        if sum(weights) == 0:
            weights = []
            source = "23区面積（フォールバック）"
            note = "e-Stat区別統計が取得できませんでした"
    else:
        note = estat_error

    if not weights:
        weights, base_source, base_note = _resolve_ward_weights()
        source = base_source
        note = note or base_note

    total = sum(weights)
    if total <= 0:
        weights = [1.0] * len(WARD_ENTRIES)
        total = float(len(WARD_ENTRIES))
        source = "一様分布（フォールバック）"

    normalized = [weight / total for weight in weights]
    WARD_CATEGORY_CACHE[category] = {
        "at": now,
        "weights": normalized,
        "source": source,
        "note": note,
        "dataset": dataset,
    }
    return normalized, source, note, dataset


def _analyze_policy_coverage(summary: str) -> dict[str, Any]:
    summary_text = summary or ""
    summary_lower = summary_text.lower()
    has_budget_term = _contains_any(summary_text, VOID_ACTION_KEYWORDS) or _detect_budget_amount(summary_text)
    has_plan_term = _contains_any(summary_text, VOID_PLAN_KEYWORDS)
    has_action_term = _contains_any(summary_text, VOID_ACTION_VERBS)
    has_timeline = _detect_timeline(summary_text)
    has_actor = _contains_any(summary_text, VOID_ENTITY_KEYWORDS)
    generic_only = _contains_any(summary_text, VOID_GENERIC_PHRASES)

    core_count = sum([has_budget_term, has_plan_term, has_action_term])
    context_count = sum([has_timeline, has_actor])

    specific_action = False
    if (has_budget_term and has_action_term) or (has_plan_term and has_action_term):
        specific_action = True
    elif core_count >= 2 and context_count >= 1:
        specific_action = True
    elif has_budget_term and _detect_budget_amount(summary_text):
        specific_action = True

    if generic_only and not specific_action and core_count == 0:
        specific_action = False

    return {
        "has_budget": has_budget_term,
        "has_plan": has_plan_term,
        "has_action": has_action_term,
        "has_timeline": has_timeline,
        "has_actor": has_actor,
        "generic_only": generic_only,
        "specific_action": specific_action,
        "score": core_count + context_count,
        "summary_lower": summary_lower,
    }


def _classify_void(summary: str | None, result_count: int | None) -> tuple[str, str, dict[str, Any]]:
    if result_count == 0 or not summary:
        return "DEEP_VOID", "RED_MAGENTA", {"specific_action": False, "score": 0}
    coverage = _analyze_policy_coverage(summary)
    if coverage.get("specific_action"):
        return "LOW_VOID", "BLUE_NEON", coverage
    return "DEEP_VOID", "RED_MAGENTA", coverage


def _clamp(value: float, min_value: float, max_value: float) -> float:
    return max(min_value, min(value, max_value))


def _allocate_weighted_counts(weights: list[float], total: int) -> list[int]:
    if not weights or total <= 0:
        return []
    raw = [weight * total for weight in weights]
    counts = [int(value) for value in raw]
    remainder = total - sum(counts)
    if remainder > 0:
        ranked = sorted(
            range(len(weights)),
            key=lambda idx: (raw[idx] - counts[idx], weights[idx]),
            reverse=True,
        )
        for offset in range(remainder):
            counts[ranked[offset % len(ranked)]] += 1
    return counts


def _apply_ward_mention_bias(
    weights: list[float],
    mentions: list[str],
    boost: float = 0.6,
) -> tuple[list[float], str | None]:
    if not weights or not mentions:
        return weights, None
    index_map = {entry["name_jp"]: idx for idx, entry in enumerate(WARD_ENTRIES)}
    adjusted = list(weights)
    for mention in mentions:
        idx = index_map.get(mention)
        if idx is None:
            continue
        adjusted[idx] = adjusted[idx] * (1.0 + boost)
    total = sum(adjusted)
    if total <= 0:
        return weights, None
    normalized = [value / total for value in adjusted]
    note = "区名言及を重み付け"
    return normalized, note


def _sample_points_in_ward(
    entry: dict[str, Any],
    count: int,
    rng: random.Random,
    weight_base: float,
) -> list[dict[str, float]]:
    if count <= 0:
        return []
    try:
        from shapely.geometry import Point
    except Exception:
        return []
    minx, miny, maxx, maxy = entry["bounds"]
    points: list[dict[str, float]] = []
    for _ in range(count):
        found = False
        for _ in range(30):
            lon = rng.uniform(minx, maxx)
            lat = rng.uniform(miny, maxy)
            if entry["geometry_prep"].contains(Point(lon, lat)) and not _is_water_point(lat, lon):
                points.append(
                    {
                        "lat": lat,
                        "lon": lon,
                        "weight": weight_base + rng.random(),
                    }
                )
                found = True
                break
        if not found:
            centroid_lon, centroid_lat = entry["centroid"]
            points.append(
                {
                    "lat": centroid_lat,
                    "lon": centroid_lon,
                    "weight": weight_base + rng.random(),
                }
            )
    return points


def _fallback_pain_profile(term: str) -> dict[str, Any]:
    term = term.strip()
    lowered = term.lower()
    for category, config in PAIN_CATEGORIES.items():
        for keyword in config.get("keywords", []):
            if keyword and keyword.lower() in lowered:
                return {
                    "term": term,
                    "category": category,
                    "pain_score": 0.55,
                    "display_label": term,
                    "source": "heuristic",
                }
    return {
        "term": term,
        "category": "unknown",
        "pain_score": 0.4,
        "display_label": term,
        "source": "heuristic",
    }


def _normalize_pain_profile(entry: dict[str, Any], fallback_term: str) -> dict[str, Any]:
    term = str(entry.get("term") or entry.get("keyword") or fallback_term or "").strip()
    if not term:
        term = fallback_term
    category = str(entry.get("category") or "unknown").strip().lower()
    if category not in PAIN_CATEGORIES and category != "unknown":
        category = "unknown"
    pain_score = entry.get("pain_score")
    try:
        pain_score_value = float(pain_score)
    except (TypeError, ValueError):
        pain_score_value = 0.0
    pain_score_value = _clamp(pain_score_value, 0.0, 1.0)
    display_label = str(entry.get("display_label") or entry.get("label") or term).strip()
    return {
        "term": term,
        "category": category,
        "pain_score": pain_score_value,
        "display_label": display_label,
        "source": "gemini",
    }


def _classify_pain_terms_gcp(
    project_id: str,
    location: str,
    model_name: str,
    terms: list[str],
) -> list[dict[str, Any]]:
    if not terms:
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
        from vertexai.generative_models import GenerationConfig, GenerativeModel
        try:
            from vertexai.generative_models import HarmBlockThreshold, HarmCategory
        except ImportError:  # pragma: no cover
            from vertexai.preview.generative_models import HarmBlockThreshold, HarmCategory
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    safety_settings = None
    if "HarmCategory" in locals() and "HarmBlockThreshold" in locals():
        safety_settings = {
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SELF_HARM: HarmBlockThreshold.BLOCK_ONLY_HIGH,
        }
    prompt = f"{PAIN_CLASSIFY_PROMPT}\nInput: {json.dumps(terms, ensure_ascii=False)}"
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(
                prompt,
                generation_config=GenerationConfig(
                    temperature=0.3,
                    top_p=0.8,
                    max_output_tokens=500,
                ),
            )
            payload = _parse_json_payload(getattr(response, "text", "") or "")
            if not isinstance(payload, list):
                raise ValueError(f"Gemini returned invalid classification for {candidate}.")
            normalized = []
            for item, term in zip(payload, terms):
                if isinstance(item, dict):
                    normalized.append(_normalize_pain_profile(item, term))
            if not normalized:
                raise ValueError(f"Gemini returned no classifications for {candidate}.")
            return normalized
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _get_pain_profiles(terms: list[str]) -> list[dict[str, Any]]:
    if not terms:
        return []
    now = datetime.now(timezone.utc)
    profiles: list[dict[str, Any]] = []
    to_classify: list[str] = []
    for term in terms:
        cached = PAIN_CLASS_CACHE.get(term)
        if cached:
            cached_at = cached.get("at")
            if cached_at and (now - cached_at).total_seconds() < PAIN_CLASS_CACHE_TTL_SEC:
                profiles.append(cached["data"])
                continue
        to_classify.append(term)

    if to_classify:
        try:
            classified = _classify_pain_terms_gcp(
                PROJECT_ID,
                VERTEXAI_LOCATION,
                VERTEXAI_MODEL,
                to_classify,
            )
        except Exception:
            classified = []
        classified_map = {entry["term"]: entry for entry in classified if entry.get("term")}
        for term in to_classify:
            profile = classified_map.get(term)
            if not profile:
                profile = _fallback_pain_profile(term)
            PAIN_CLASS_CACHE[term] = {"at": now, "data": profile}
            profiles.append(profile)
    return profiles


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
    prompt = DISPLAY_LABEL_PROMPT.format(items=repr(pain_terms))
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(prompt)
            void_text = getattr(response, "text", "") or ""
            display_terms = _parse_list_literal(void_text)
            if not display_terms:
                raise ValueError(f"Gemini returned no display labels for {candidate}.")
            return display_terms[: len(pain_terms)]
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _fetch_night_action_gcp(
    project_id: str,
    location: str,
    model_name: str,
    keyword: str,
    display_label: str,
    void_level: str,
    summary: str | None,
    recent_actions: list[str] | None = None,
) -> str:
    if not project_id:
        raise ValueError("GCP Project ID is required for Gemini.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    models = _parse_model_list(model_name)
    if not models:
        raise ValueError("Gemini model name is required.")
    try:
        import vertexai
        from vertexai.generative_models import GenerationConfig, GenerativeModel
        try:
            from vertexai.generative_models import HarmBlockThreshold, HarmCategory
        except ImportError:  # pragma: no cover
            from vertexai.preview.generative_models import HarmBlockThreshold, HarmCategory
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    safety_settings = None
    if "HarmCategory" in locals() and "HarmBlockThreshold" in locals():
        safety_settings = {
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SELF_HARM: HarmBlockThreshold.BLOCK_ONLY_HIGH,
        }
    prompt = NIGHT_ACTION_PROMPT.format(
        keyword=keyword,
        label=display_label,
        void_level=void_level,
        summary=summary or "",
        recent_actions=" / ".join(recent_actions or []) or "-",
    )
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(
                prompt,
                generation_config=GenerationConfig(
                    temperature=0.7,
                    top_p=0.9,
                    max_output_tokens=160,
                ),
            )
            void_text = getattr(response, "text", "") or ""
            action_text = _clean_action_text(void_text)
            if not action_text:
                raise ValueError(f"Gemini returned no night action for {candidate}.")
            return action_text
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _fetch_query_translation_gcp(
    project_id: str,
    location: str,
    model_name: str,
    keyword: str,
    display_label: str,
    summary: str | None,
) -> str:
    if not project_id:
        raise ValueError("GCP Project ID is required for Gemini.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    models = _parse_model_list(model_name)
    if not models:
        raise ValueError("Gemini model name is required.")
    try:
        import vertexai
        from vertexai.generative_models import GenerationConfig, GenerativeModel
        try:
            from vertexai.generative_models import HarmBlockThreshold, HarmCategory
        except ImportError:  # pragma: no cover
            from vertexai.preview.generative_models import HarmBlockThreshold, HarmCategory
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    safety_settings = None
    if "HarmCategory" in locals() and "HarmBlockThreshold" in locals():
        safety_settings = {
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SELF_HARM: HarmBlockThreshold.BLOCK_ONLY_HIGH,
        }
    safe_keyword = _safe_prompt_keyword(keyword, display_label)
    prompt = QUERY_TRANSLATION_PROMPT.format(
        keyword=safe_keyword,
        label=display_label,
        summary=summary or "",
    )
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(
                prompt,
                generation_config=GenerationConfig(
                    temperature=0.6,
                    top_p=0.85,
                    max_output_tokens=120,
                ),
                safety_settings=safety_settings,
            )
            void_text = getattr(response, "text", "") or ""
            translation = _clean_translation_text(void_text)
            if not translation:
                raise ValueError(f"Gemini returned no translation for {candidate}.")
            return translation
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _normalize_whisper_item(item: Any) -> dict[str, str] | None:
    if isinstance(item, dict):
        time_label = _clean_whisper_text(str(item.get("time") or item.get("label") or ""))
        text = _clean_whisper_text(str(item.get("text") or ""))
    else:
        time_label = ""
        text = _clean_whisper_text(str(item or ""))
    if not text:
        return None
    if not time_label:
        time_label = "少し前"
    return {"time": time_label, "text": text}


def _fetch_whisper_stream_gcp(
    project_id: str,
    location: str,
    model_name: str,
    keyword: str,
    display_label: str,
    summary: str | None,
    signal_terms: list[dict[str, Any]],
    recent_actions: list[str] | None = None,
) -> list[dict[str, str]]:
    if not project_id:
        raise ValueError("GCP Project ID is required for Gemini.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    models = _parse_model_list(model_name)
    if not models:
        raise ValueError("Gemini model name is required.")
    try:
        import vertexai
        from vertexai.generative_models import GenerationConfig, GenerativeModel
        try:
            from vertexai.generative_models import HarmBlockThreshold, HarmCategory
        except ImportError:  # pragma: no cover
            from vertexai.preview.generative_models import HarmBlockThreshold, HarmCategory
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    safety_settings = None
    if "HarmCategory" in locals() and "HarmBlockThreshold" in locals():
        safety_settings = {
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SELF_HARM: HarmBlockThreshold.BLOCK_ONLY_HIGH,
        }
    if not signal_terms:
        raise ValueError("No signal terms for whisper stream.")
    safe_keyword = _safe_prompt_keyword(keyword, display_label)
    terms_text = ", ".join(
        f"{item.get('term')}({item.get('count')})" for item in signal_terms if item.get("term")
    )
    prompt = WHISPER_STREAM_PROMPT.format(
        keyword=safe_keyword,
        label=display_label,
        summary=summary or "",
        terms=terms_text or "-",
        recent_actions=" / ".join(recent_actions or []) or "-",
    )
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(
                prompt,
                generation_config=GenerationConfig(
                    temperature=0.75,
                    top_p=0.9,
                    max_output_tokens=420,
                ),
                safety_settings=safety_settings,
            )
            payload = _parse_json_payload(getattr(response, "text", "") or "")
            if not isinstance(payload, list):
                raise ValueError(f"Gemini returned invalid whisper payload for {candidate}.")
            normalized: list[dict[str, str]] = []
            for item in payload:
                whisper = _normalize_whisper_item(item)
                if whisper:
                    normalized.append(whisper)
            if not normalized:
                raise ValueError(f"Gemini returned no whisper stream for {candidate}.")
            return normalized[:6]
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _fetch_action_steps_gcp(
    project_id: str,
    location: str,
    model_name: str,
    keyword: str,
    display_label: str,
    summary: str | None,
    policy_name: str | None,
    recent_actions: list[str] | None = None,
) -> dict[str, str]:
    if not project_id:
        raise ValueError("GCP Project ID is required for Gemini.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    models = _parse_model_list(model_name)
    if not models:
        raise ValueError("Gemini model name is required.")
    try:
        import vertexai
        from vertexai.generative_models import GenerationConfig, GenerativeModel
        try:
            from vertexai.generative_models import HarmBlockThreshold, HarmCategory
        except ImportError:  # pragma: no cover
            from vertexai.preview.generative_models import HarmBlockThreshold, HarmCategory
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    safety_settings = None
    if "HarmCategory" in locals() and "HarmBlockThreshold" in locals():
        safety_settings = {
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SELF_HARM: HarmBlockThreshold.BLOCK_ONLY_HIGH,
        }
    safe_keyword = _safe_prompt_keyword(keyword, display_label)
    prompt = ACTION_STEPS_PROMPT.format(
        keyword=safe_keyword,
        label=display_label,
        summary=summary or "",
        policy_name=policy_name or "",
        recent_actions=" / ".join(recent_actions or []) or "-",
    )
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(
                prompt,
                generation_config=GenerationConfig(
                    temperature=0.6,
                    top_p=0.85,
                    max_output_tokens=220,
                ),
                safety_settings=safety_settings,
            )
            payload = _parse_json_payload(getattr(response, "text", "") or "")
            if not isinstance(payload, dict):
                raise ValueError(f"Gemini returned invalid action steps for {candidate}.")
            now_text = _clean_action_text(str(payload.get("now") or ""))
            soon_text = _clean_action_text(str(payload.get("soon") or ""))
            policy_text = _clean_action_text(str(payload.get("policy") or ""))
            if not now_text or not soon_text:
                raise ValueError(f"Gemini returned incomplete action steps for {candidate}.")
            return {"now": now_text, "soon": soon_text, "policy": policy_text}
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")

def _build_narrative_prompt(
    style_guidance: str,
    banned_words: list[str],
    terms: list[str],
    keyword: str,
    display_label: str,
    summary: str | None,
) -> str:
    return NIGHT_NARRATIVE_PROMPT.format(
        style=style_guidance,
        banned_words=", ".join(banned_words),
        terms=", ".join(terms) if terms else "-",
        keyword=keyword,
        label=display_label,
        summary=summary or "",
    )


def _fetch_night_narrative_gcp(
    project_id: str,
    location: str,
    model_name: str,
    style_guidance: str,
    banned_words: list[str],
    terms: list[str],
    keyword: str,
    display_label: str,
    summary: str | None,
) -> str:
    if not project_id:
        raise ValueError("GCP Project ID is required for Gemini.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    models = _parse_model_list(model_name)
    if not models:
        raise ValueError("Gemini model name is required.")
    try:
        import vertexai
        from vertexai.generative_models import GenerationConfig, GenerativeModel
        try:
            from vertexai.generative_models import HarmBlockThreshold, HarmCategory
        except ImportError:  # pragma: no cover
            from vertexai.preview.generative_models import HarmBlockThreshold, HarmCategory
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    safety_settings = None
    if "HarmCategory" in locals() and "HarmBlockThreshold" in locals():
        safety_settings = {
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_ONLY_HIGH,
            HarmCategory.HARM_CATEGORY_SELF_HARM: HarmBlockThreshold.BLOCK_NONE,
        }
    safe_keyword = display_label or keyword
    prompt_variants = [
        _build_narrative_prompt(
            style_guidance,
            banned_words,
            terms,
            safe_keyword,
            display_label,
            summary,
        ),
        _build_narrative_prompt(
            style_guidance,
            banned_words,
            terms[:5],
            safe_keyword,
            display_label,
            None,
        ),
        _build_narrative_prompt(
            style_guidance,
            banned_words,
            [],
            safe_keyword,
            display_label,
            None,
        ),
        _build_narrative_prompt(
            style_guidance,
            banned_words,
            [],
            "",
            "",
            None,
        ),
    ]
    last_exc: Exception | None = None
    for candidate in models:
        model = GenerativeModel(candidate)
        for prompt in prompt_variants:
            try:
                response = model.generate_content(
                    prompt,
                    generation_config=GenerationConfig(
                        temperature=0.9,
                        top_p=0.95,
                        max_output_tokens=320,
                    ),
                    safety_settings=safety_settings,
                )
                void_text = getattr(response, "text", "") or ""
                narrative_text = _clean_narrative_text(void_text)
                if not narrative_text:
                    raise ValueError(f"Gemini returned no narrative for {candidate}.")
                if _contains_banned_narrative(narrative_text):
                    raise ValueError(f"Gemini used banned words for {candidate}.")
                if len(narrative_text) > NIGHT_NARRATIVE_MAX_CHARS:
                    narrative_text = (
                        narrative_text[:NIGHT_NARRATIVE_MAX_CHARS].rstrip("、。") + "…"
                    )
                return narrative_text
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                continue
    try:
        from vertexai.language_models import TextGenerationModel

        text_model = TextGenerationModel.from_pretrained("text-bison@002")
        for prompt in reversed(prompt_variants):
            try:
                response = text_model.predict(
                    prompt,
                    temperature=0.8,
                    top_p=0.85,
                    max_output_tokens=320,
                )
                narrative_text = _clean_narrative_text(getattr(response, "text", "") or "")
                if narrative_text:
                    if len(narrative_text) > NIGHT_NARRATIVE_MAX_CHARS:
                        narrative_text = (
                            narrative_text[:NIGHT_NARRATIVE_MAX_CHARS].rstrip("、。") + "…"
                        )
                    return narrative_text
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                continue
    except Exception as exc:  # noqa: BLE001
        last_exc = exc
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _select_policy_gcp(
    project_id: str,
    location: str,
    model_name: str,
    keyword: str,
    display_label: str,
    summary: str | None,
    catalog: list[dict[str, Any]],
) -> str:
    if not project_id:
        raise ValueError("GCP Project ID is required for Gemini.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    if not catalog:
        raise ValueError("Policy catalog is empty.")
    models = _parse_model_list(model_name)
    if not models:
        raise ValueError("Gemini model name is required.")
    try:
        import vertexai
        from vertexai.generative_models import GenerationConfig, GenerativeModel
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    catalog_payload = [
        {
            "id": entry.get("id"),
            "name": entry.get("name"),
            "keywords": entry.get("keywords", []),
            "summary": entry.get("summary", ""),
            "scope": entry.get("scope", ""),
        }
        for entry in catalog
    ]
    prompt = POLICY_SELECTOR_PROMPT.format(
        keyword=keyword,
        label=display_label,
        summary=summary or "",
        catalog=json.dumps(catalog_payload, ensure_ascii=False),
    )
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(
                prompt,
                generation_config=GenerationConfig(
                    temperature=0.2,
                    top_p=0.8,
                    max_output_tokens=120,
                ),
            )
            policy_id = _parse_policy_id(getattr(response, "text", "") or "")
            if not policy_id:
                raise ValueError(f"Gemini returned no policy id for {candidate}.")
            return policy_id
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _fetch_late_night_seeds_gcp(
    project_id: str,
    location: str,
    model_name: str,
) -> list[str]:
    if not project_id:
        raise ValueError("GCP Project ID is required for Gemini.")
    if not location:
        raise ValueError("Gemini location is required (e.g., us-central1).")
    models = _parse_model_list(model_name)
    if not models:
        raise ValueError("Gemini model name is required.")
    try:
        import vertexai
        from vertexai.generative_models import GenerationConfig, GenerativeModel
    except ImportError as exc:  # pragma: no cover
        raise ValueError("google-cloud-aiplatform is not installed.") from exc
    vertexai.init(project=project_id, location=location)
    last_exc: Exception | None = None
    for candidate in models:
        try:
            model = GenerativeModel(candidate)
            response = model.generate_content(
                LATE_NIGHT_SEED_PROMPT,
                generation_config=GenerationConfig(
                    temperature=0.9,
                    top_p=0.95,
                    max_output_tokens=180,
                ),
            )
            void_text = getattr(response, "text", "") or ""
            seeds = _parse_list_literal(void_text)
            if not seeds:
                raise ValueError(f"Gemini returned no seeds for {candidate}.")
            return seeds[:5]
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise ValueError(f"Gemini failed for models: {', '.join(models)} | {last_exc}")


def _parse_mcp_tool_payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        return structured
    content = getattr(result, "content", None) or []
    for block in content:
        text = getattr(block, "text", None)
        if not text and isinstance(block, dict):
            text = block.get("text")
        if not text:
            continue
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            continue
    return {}


def _extract_summary_citations(summary: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if summary is None:
        return [], []
    raw_meta = None
    for field in ("summary_citations", "citations", "citation_metadata"):
        raw = getattr(summary, field, None)
        if raw:
            raw_meta = raw
            break
    if raw_meta is None:
        return [], []

    items = raw_meta
    if hasattr(raw_meta, "citations"):
        items = raw_meta.citations
    if not isinstance(items, (list, tuple)):
        items = [items]

    citations: list[dict[str, Any]] = []
    sources_list: list[dict[str, Any]] = []
    seen_sources: set[str] = set()
    for item in items:
        start = getattr(item, "start_index", None) or getattr(item, "startIndex", None)
        end = getattr(item, "end_index", None) or getattr(item, "endIndex", None)
        sources = getattr(item, "sources", None) or getattr(item, "source", None)
        if sources is None:
            sources = []
        if not isinstance(sources, (list, tuple)):
            sources = [sources]
        normalized_sources: list[dict[str, Any]] = []
        for source in sources:
            uri = (
                getattr(source, "uri", None)
                or getattr(source, "reference", None)
                or getattr(source, "url", None)
            )
            title = getattr(source, "title", None) or getattr(source, "name", None)
            if uri:
                normalized_sources.append({"uri": uri, "title": title})
                if uri not in seen_sources:
                    sources_list.append({"uri": uri, "title": title})
                    seen_sources.add(uri)
        citations.append(
            {
                "start_index": start,
                "end_index": end,
                "sources": normalized_sources,
            }
        )
    return citations, sources_list


async def _fetch_late_night_seeds_mcp(
    mcp_url: str,
    window_min: int,
    limit: int,
    night_only: bool,
) -> list[str]:
    if not mcp_url:
        raise ValueError("NIGHT_SIGNAL_MCP_URL is required.")
    try:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
    except ImportError as exc:  # pragma: no cover
        raise ValueError("mcp is not installed.") from exc

    async with streamable_http_client(mcp_url) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool(
                "night_signal_top_terms",
                {
                    "window_min": window_min,
                    "limit": limit,
                    "night_only": night_only,
                },
            )
    payload = _parse_mcp_tool_payload(result)
    if not payload:
        raise ValueError("MCP tool returned empty payload.")
    if not payload.get("ok", False):
        raise ValueError(payload.get("error") or "MCP tool failed.")
    data = payload.get("data") or {}
    terms = data.get("terms") or []
    seeds: list[str] = []
    for item in terms:
        if isinstance(item, dict):
            term = item.get("term")
            if term:
                seeds.append(_fix_mojibake(str(term)))
    return seeds


async def _fetch_night_signal_terms_mcp(
    mcp_url: str,
    window_min: int,
    limit: int,
    night_only: bool,
) -> list[str]:
    if not mcp_url:
        return []
    try:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
    except ImportError as exc:  # pragma: no cover
        raise ValueError("mcp is not installed.") from exc

    async with streamable_http_client(mcp_url) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool(
                "night_signal_top_terms",
                {
                    "window_min": window_min,
                    "limit": limit,
                    "night_only": night_only,
                },
            )
    payload = _parse_mcp_tool_payload(result)
    if not payload or not payload.get("ok", False):
        return []
    data = payload.get("data") or {}
    terms = data.get("terms") or []
    output: list[str] = []
    for item in terms:
        if isinstance(item, dict):
            term = item.get("term")
        else:
            term = item
        if term:
            output.append(_fix_mojibake(str(term)))
    return output


async def _fetch_night_signal_terms_mcp_with_counts(
    mcp_url: str,
    window_min: int,
    limit: int,
    night_only: bool,
) -> list[dict[str, Any]]:
    if not mcp_url:
        return []
    try:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
    except ImportError as exc:  # pragma: no cover
        raise ValueError("mcp is not installed.") from exc

    async with streamable_http_client(mcp_url) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool(
                "night_signal_top_terms",
                {
                    "window_min": window_min,
                    "limit": limit,
                    "night_only": night_only,
                },
            )
    payload = _parse_mcp_tool_payload(result)
    if not payload or not payload.get("ok", False):
        return []
    data = payload.get("data") or {}
    terms = data.get("terms") or []
    output: list[dict[str, Any]] = []
    for item in terms:
        if isinstance(item, dict):
            term = item.get("term")
            count = item.get("count")
        else:
            term = item
            count = None
        if term:
            output.append({"term": _fix_mojibake(str(term)), "count": count})
    return output


def _judge_gcp(
    pain_term: str,
    project_id: str,
    location: str,
    data_store_id: str,
    engine_id: str,
    collection_id: str,
    serving_config_id: str,
) -> dict[str, Any]:
    if not project_id or not location:
        return {
            "pain_term": pain_term,
            "result_count": None,
            "summary": None,
            "summary_citations": [],
            "summary_sources": [],
            "void_level": "UNKNOWN",
            "void_color": "UNKNOWN",
            "error": "Missing project/location configuration.",
        }
    engine_ids = _parse_id_list(engine_id)
    data_store_ids = _parse_id_list(data_store_id)
    serving_configs = []
    for void_engine_id in engine_ids:
        serving_configs.append(
            "projects/"
            f"{project_id}/locations/{location}/collections/{collection_id}/engines/"
            f"{void_engine_id}/servingConfigs/{serving_config_id}"
        )
    for void_data_store_id in data_store_ids:
        serving_configs.append(
            "projects/"
            f"{project_id}/locations/{location}/collections/{collection_id}/dataStores/"
            f"{void_data_store_id}/servingConfigs/{serving_config_id}"
        )
    if not serving_configs:
        return {
            "pain_term": pain_term,
            "result_count": None,
            "summary": None,
            "summary_citations": [],
            "summary_sources": [],
            "void_level": "UNKNOWN",
            "void_color": "UNKNOWN",
            "error": "Missing engine or data store configuration.",
        }
    try:
        from google.cloud import discoveryengine
    except ImportError:  # pragma: no cover
        return {
            "pain_term": pain_term,
            "result_count": None,
            "summary": None,
            "summary_citations": [],
            "summary_sources": [],
            "void_level": "UNKNOWN",
            "void_color": "UNKNOWN",
            "error": "google-cloud-discoveryengine is not installed.",
        }
    try:
        client = discoveryengine.SearchServiceClient()
        results = []
        for serving_config in serving_configs:
            try:
                request = discoveryengine.SearchRequest(
                    serving_config=serving_config,
                    query=pain_term,
                    page_size=1,
                    content_search_spec=discoveryengine.SearchRequest.ContentSearchSpec(
                        summary_spec=discoveryengine.SearchRequest.ContentSearchSpec.SummarySpec(
                            summary_result_count=1,
                            include_citations=True,
                        )
                    ),
                )
                response = client.search(request)
                summary_text = None
                summary_citations: list[dict[str, Any]] = []
                summary_sources: list[dict[str, Any]] = []
                if (
                    getattr(response, "summary", None)
                    and getattr(response.summary, "summary_text", None)
                ):
                    summary_text = response.summary.summary_text
                    summary_citations, summary_sources = _extract_summary_citations(response.summary)
                result_count = getattr(response, "total_size", None)
                results.append(
                    {
                        "serving_config": serving_config,
                        "result_count": result_count,
                        "summary": summary_text,
                        "summary_citations": summary_citations,
                        "summary_sources": summary_sources,
                        "error": None,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                results.append(
                    {
                        "serving_config": serving_config,
                        "result_count": None,
                        "summary": None,
                        "summary_citations": [],
                        "summary_sources": [],
                        "error": str(exc),
                    }
                )

        successes = [item for item in results if item["error"] is None]
        if not successes:
            return {
                "pain_term": pain_term,
                "result_count": None,
                "summary": None,
                "void_level": "UNKNOWN",
                "void_color": "UNKNOWN",
                "error": "SYSTEM ERROR: AGENT BUILDER DISCONNECTED",
                "source_errors": [item["error"] for item in results if item["error"]],
            }

        total_count = sum(item["result_count"] or 0 for item in successes)
        summaries = [item for item in successes if item["summary"]]
        policy_signals: dict[str, Any] = {"specific_action": False, "score": 0}
        summary_text = None
        summary_citations = []
        summary_sources = []
        best_rank = (-1, -1)
        for item in summaries:
            coverage = _analyze_policy_coverage(item["summary"])
            rank = (1 if coverage.get("specific_action") else 0, coverage.get("score", 0))
            if rank > best_rank:
                best_rank = rank
                policy_signals = coverage
                summary_text = item["summary"]
                summary_citations = item.get("summary_citations", [])
                summary_sources = item.get("summary_sources", [])

        void_level, void_color, policy_signals = _classify_void(summary_text, total_count)
        return {
            "pain_term": pain_term,
            "result_count": total_count,
            "summary": summary_text,
            "summary_citations": summary_citations,
            "summary_sources": summary_sources,
            "void_level": void_level,
            "void_color": void_color,
            "policy_signals": policy_signals,
            "error": None,
            "source_errors": [item["error"] for item in results if item["error"]],
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "pain_term": pain_term,
            "result_count": None,
            "summary": None,
            "summary_citations": [],
            "summary_sources": [],
            "void_level": "UNKNOWN",
            "void_color": "UNKNOWN",
            "error": f"SYSTEM ERROR: AGENT BUILDER DISCONNECTED | {exc}",
        }


def _generate_heat_points(
    query: str,
    void_level: str,
    pain_profile: dict[str, Any],
    ward_mentions_override: list[str] | None = None,
    mention_source: str | None = None,
) -> tuple[list[dict[str, float]], dict[str, Any]]:
    if void_level == "UNKNOWN":
        return [], {
            "scope": "東京23区",
            "method": "未生成",
            "basis": "unknown",
            "note": "VOID判定がUNKNOWN",
            "category": pain_profile.get("category"),
            "category_source": pain_profile.get("source"),
            "pain_score": pain_profile.get("pain_score"),
        }
    base_lat = 35.6895
    base_lon = 139.6917
    count = 220 if void_level == "DEEP_VOID" else 140
    weight_base = 3.2 if void_level == "DEEP_VOID" else 1.6
    seed = int(hashlib.md5(query.encode("utf-8")).hexdigest(), 16)
    rng = random.Random(seed)

    category = pain_profile.get("category")
    ward_mentions = ward_mentions_override if ward_mentions_override is not None else _extract_ward_mentions(query)
    mention_source = mention_source or ("regex" if ward_mentions_override is None else "override")
    ward_weights, weight_source, weight_note, dataset = _resolve_ward_weights_by_category(category)
    mention_note = None
    if ward_mentions:
        ward_weights, mention_note = _apply_ward_mention_bias(ward_weights, ward_mentions)
    note_parts = [note for note in [weight_note, mention_note] if note]
    combined_note = " / ".join(note_parts) if note_parts else None
    category_label = PAIN_CATEGORIES.get(category or "", {}).get("label")
    rationale = "痛みカテゴリに対応する統計＋区名言及で重み付け"
    if WARD_ENTRIES and ward_weights and len(ward_weights) == len(WARD_ENTRIES):
        counts = _allocate_weighted_counts(ward_weights, count)
        points: list[dict[str, float]] = []
        for entry, ward_count in zip(WARD_ENTRIES, counts):
            points.extend(_sample_points_in_ward(entry, ward_count, rng, weight_base))
        location_payload = {
            "scope": "東京23区",
            "method": "23区ポリゴン",
            "basis": weight_source,
            "rationale": rationale,
            "note": combined_note,
            "category": category,
            "category_label": category_label,
            "category_source": pain_profile.get("source"),
            "pain_score": pain_profile.get("pain_score"),
            "mentions": ward_mentions,
            "mention_source": mention_source,
            "dataset": dataset,
            "ward_weights": [
                {"name": entry["name_jp"], "weight": weight}
                for entry, weight in zip(WARD_ENTRIES, ward_weights)
            ],
        }
        return points, location_payload

    min_lat = TOKYO_BOUNDS["min_lat"]
    max_lat = TOKYO_BOUNDS["max_lat"]
    min_lon = TOKYO_BOUNDS["min_lon"]
    max_lon = TOKYO_BOUNDS["max_lon"]
    points = []
    attempts = 0
    max_attempts = count * 20
    while len(points) < count and attempts < max_attempts:
        attempts += 1
        lat = _clamp(rng.triangular(min_lat, max_lat, base_lat), min_lat, max_lat)
        lon = _clamp(rng.triangular(min_lon, max_lon, base_lon), min_lon, max_lon)
        if _is_water_point(lat, lon):
            continue
        points.append(
            {
                "lat": lat,
                "lon": lon,
                "weight": weight_base + rng.random(),
            }
        )
    location_payload = {
        "scope": "東京23区（概算）",
        "method": "境界ボックス",
        "basis": weight_source,
        "rationale": rationale,
        "note": combined_note or weight_note or "区ポリゴンがありません",
        "category": category,
        "category_label": category_label,
        "category_source": pain_profile.get("source"),
        "pain_score": pain_profile.get("pain_score"),
        "mentions": ward_mentions,
        "mention_source": mention_source,
        "dataset": dataset,
        "ward_weights": [],
    }
    return points, location_payload


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "status": "ok",
        "endpoints": {
            "health": "/api/health",
            "search": "/api/search",
            "search_extras": "/api/search-extras",
            "night_seeds": "/api/night-seeds",
        },
    }


@app.post("/api/search", response_model=SearchResponse)
def search(payload: SearchRequest) -> SearchResponse:
    query = _fix_mojibake(payload.query.strip())
    if not query:
        return SearchResponse(
            query="",
            display_label="",
            display_label_source="fallback",
            label_error="Empty query.",
            judgement={
                "pain_term": "",
                "result_count": None,
                "summary": None,
                "summary_citations": [],
                "summary_sources": [],
                "void_level": "UNKNOWN",
                "void_color": "UNKNOWN",
                "error": "Empty query.",
            },
            gov={},
            location={"scope": "東京23区", "method": "未生成", "basis": "unknown", "note": "Empty query"},
            points=[],
            policy={
                "id": None,
                "name": None,
                "summary": None,
                "scope": None,
                "url": None,
                "source": "none",
                "score": None,
                "error": "Empty query.",
            },
            pain_extraction=[],
            pain_extraction_error="Extras skipped.",
            night_action=None,
            night_action_source="skipped",
            night_action_error="Extras skipped.",
            night_translation=None,
            night_translation_source="skipped",
            night_translation_error="Extras skipped.",
            whisper_stream=[],
            whisper_stream_source="skipped",
            whisper_stream_error="Extras skipped.",
            action_steps={},
            action_steps_source="skipped",
            action_steps_error="Extras skipped.",
            night_signal={},
            night_narrative=None,
            night_narrative_source="disabled" if not NIGHT_PULSE_ENABLED else "none",
            night_narrative_error="Empty query.",
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

    cached = _get_cached_search(query)
    if cached:
        cached_payload = dict(cached)
        night_signal_snapshot = _get_night_signal_snapshot()
        matched_term, matched_count = _match_night_signal_term(
            query,
            cached_payload.get("display_label") or query,
            night_signal_snapshot.get("terms", []),
        )
        cached_payload.setdefault("night_action", None)
        cached_payload.setdefault("night_action_source", "skipped")
        cached_payload.setdefault("night_action_error", "Extras skipped.")
        cached_payload.setdefault("night_translation", None)
        cached_payload.setdefault("night_translation_source", "skipped")
        cached_payload.setdefault("night_translation_error", "Extras skipped.")
        cached_payload.setdefault("whisper_stream", [])
        cached_payload.setdefault("whisper_stream_source", "skipped")
        cached_payload.setdefault("whisper_stream_error", "Extras skipped.")
        cached_payload.setdefault("action_steps", {})
        cached_payload.setdefault("action_steps_source", "skipped")
        cached_payload.setdefault("action_steps_error", "Extras skipped.")
        cached_payload.setdefault("pain_extraction", [])
        cached_payload.setdefault("pain_extraction_error", "Extras skipped.")
        cached_payload["night_signal"] = {
            **night_signal_snapshot,
            "matched_term": matched_term,
            "matched_count": matched_count,
        }
        return SearchResponse(**cached_payload)

    task_results = _run_parallel_tasks(
        {
            "judgement": (
                _judge_gcp,
                (
                    query,
                    PROJECT_ID,
                    DISCOVERY_ENGINE_LOCATION,
                    VOID_DATASTORE_ID,
                    VOID_ENGINE_ID,
                    VOID_COLLECTION_ID,
                    VOID_SERVING_CONFIG,
                ),
                {},
            ),
            "gov": (_fetch_estat_signal, (query,), {}),
            "pain_profiles": (_get_pain_profiles, ([query],), {}),
            "label": (
                _fetch_display_labels_gcp,
                (PROJECT_ID, VERTEXAI_LOCATION, VERTEXAI_MODEL, [query]),
                {},
            ),
            "night_signal": (_get_night_signal_snapshot, (), {}),
        },
        global_timeout=BASE_PARALLEL_TIMEOUT_SEC,
    )

    judgement = task_results.get("judgement")
    if isinstance(judgement, Exception):
        judgement = _fallback_judgement(query, f"Timeout or error: {judgement}")

    gov_signal = task_results.get("gov")
    if isinstance(gov_signal, Exception):
        gov_signal = {
            "cry_keyword": query,
            "gov_report_name": None,
            "gov_stat_value": None,
            "gov_stat_unit": None,
            "gov_stat_direction": None,
            "gov_worsening": None,
            "gov_updated_date": None,
            "gov_stat_note": str(gov_signal),
            "gov_error": "SYSTEM ERROR: GOVERNMENT DISCONNECTED",
            "gov_source_url": None,
        }

    pain_profiles = task_results.get("pain_profiles")
    if isinstance(pain_profiles, Exception) or not pain_profiles:
        pain_profiles = [_fallback_pain_profile(query)]
    pain_profile = pain_profiles[0] if pain_profiles else _fallback_pain_profile(query)

    label = query
    label_source = "fallback"
    label_error = None
    labels = task_results.get("label")
    if isinstance(labels, Exception):
        label_error = str(labels)
        labels = []
    if labels and labels[0]:
        label = labels[0]
        label_source = "gemini"
    if label_source == "fallback" and pain_profile.get("display_label"):
        label = pain_profile["display_label"]
        label_source = pain_profile.get("source") or "classifier"

    policy_source = "none"
    policy_error = None
    policy_item = None
    policy_score = None
    catalog, catalog_error = _load_policy_catalog()
    if catalog:
        policy_item, policy_score = _match_policy_by_keywords(
            query,
            label,
            judgement.get("summary"),
            catalog,
        )
        if policy_item:
            policy_source = "keyword"
        if not policy_item and catalog:
            policy_item = next(
                (entry for entry in catalog if entry.get("id") == "tokyo-seikatsu-konnkyuu"),
                None,
            ) or catalog[0]
            policy_source = "default"
        if policy_item:
            policy_error = None
    else:
        policy_error = catalog_error or "Policy catalog missing"

    policy_payload = {
        "id": policy_item.get("id") if policy_item else None,
        "name": policy_item.get("name") if policy_item else None,
        "summary": policy_item.get("summary") if policy_item else None,
        "scope": policy_item.get("scope") if policy_item else None,
        "url": policy_item.get("url") if policy_item else None,
        "source": policy_source,
        "score": policy_score,
        "error": policy_error,
    }

    pain_extraction: list[dict[str, Any]] = []
    pain_extraction_error = "Extras skipped."

    action_text = None
    action_source = "skipped"
    action_error = "Extras skipped."

    night_signal_snapshot = task_results.get("night_signal")
    if isinstance(night_signal_snapshot, Exception) or not night_signal_snapshot:
        night_signal_snapshot = {
            "window_min": NIGHT_SIGNAL_WINDOW_MIN,
            "night_only": NIGHT_SIGNAL_NIGHT_ONLY,
            "terms": [],
            "source": "none",
            "error": str(night_signal_snapshot) if isinstance(night_signal_snapshot, Exception) else None,
        }
    matched_term, matched_count = _match_night_signal_term(
        query,
        label,
        night_signal_snapshot.get("terms", []),
    )
    night_signal_payload = {
        **night_signal_snapshot,
        "matched_term": matched_term,
        "matched_count": matched_count,
    }

    translation_text = None
    translation_source = "skipped"
    translation_error = "Extras skipped."
    whisper_items: list[dict[str, str]] = []
    whisper_source = "skipped"
    whisper_error = "Extras skipped."
    action_steps: dict[str, str] = {}
    action_steps_source = "skipped"
    action_steps_error = "Extras skipped."

    if NIGHT_PULSE_ENABLED:
        category_label = None
        if pain_profile.get("category"):
            category_label = PAIN_CATEGORIES.get(pain_profile["category"], {}).get("label")
        narrative_text, narrative_source, narrative_error = _build_night_narrative(
            query,
            label,
            judgement.get("summary"),
            category_label,
        )
    else:
        narrative_text = None
        narrative_source = "disabled"
        narrative_error = None

    ward_mentions = _extract_ward_mentions(query)
    mention_source = "regex"
    mention_error = None

    points, location = _generate_heat_points(
        query,
        judgement.get("void_level", "DEEP_VOID"),
        pain_profile,
        ward_mentions_override=ward_mentions,
        mention_source=mention_source,
    )
    if mention_error:
        location["mention_error"] = mention_error

    response = SearchResponse(
        query=query,
        display_label=label,
        display_label_source=label_source,
        label_error=label_error,
        judgement=judgement,
        gov=gov_signal,
        location=location,
        points=points,
        policy=policy_payload,
        pain_extraction=pain_extraction,
        pain_extraction_error=pain_extraction_error,
        night_action=action_text,
        night_action_source=action_source,
        night_action_error=action_error,
        night_translation=translation_text,
        night_translation_source=translation_source,
        night_translation_error=translation_error,
        whisper_stream=whisper_items,
        whisper_stream_source=whisper_source,
        whisper_stream_error=whisper_error,
        action_steps=action_steps,
        action_steps_source=action_steps_source,
        action_steps_error=action_steps_error,
        night_signal=night_signal_payload,
        night_narrative=narrative_text,
        night_narrative_source=narrative_source,
        night_narrative_error=narrative_error,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )
    _set_cached_search(query, response.model_dump())
    return response


@app.post("/api/search-extras", response_model=SearchExtrasResponse)
def search_extras(payload: SearchRequest) -> SearchExtrasResponse:
    query = _fix_mojibake(payload.query.strip())
    if not query:
        return SearchExtrasResponse(
            query="",
            night_action=None,
            night_action_source="skipped",
            night_action_error="Empty query.",
            night_translation=None,
            night_translation_source="skipped",
            night_translation_error="Empty query.",
            whisper_stream=[],
            whisper_stream_source="skipped",
            whisper_stream_error="Empty query.",
            action_steps={},
            action_steps_source="skipped",
            action_steps_error="Empty query.",
            pain_extraction=[],
            pain_extraction_error="Empty query.",
            policy=None,
            night_signal={},
        )

    cached = _get_cached_search(query)
    if not cached:
        base_response = search(SearchRequest(query=query))
        cached = base_response.model_dump()
    cached_payload = dict(cached)
    cached_label = cached_payload.get("display_label") or query
    cached_judgement = cached_payload.get("judgement") if isinstance(cached_payload.get("judgement"), dict) else {}
    cached_summary = cached_judgement.get("summary")
    cached_policy = cached_payload.get("policy") if isinstance(cached_payload.get("policy"), dict) else {}
    night_signal_snapshot = cached_payload.get("night_signal") or _get_night_signal_snapshot()
    signal_terms = night_signal_snapshot.get("terms", []) if isinstance(night_signal_snapshot, dict) else []

    recent_actions = _get_recent_actions()
    task_map: dict[str, tuple[Callable[..., Any], tuple[Any, ...], dict[str, Any]]] = {
        "night_action": (
            _fetch_night_action_gcp,
            (
                PROJECT_ID,
                VERTEXAI_LOCATION,
                VERTEXAI_MODEL,
                query,
                cached_label,
                cached_judgement.get("void_level", "UNKNOWN"),
                cached_summary,
                recent_actions,
            ),
            {},
        ),
        "translation": (
            _fetch_query_translation_gcp,
            (
                PROJECT_ID,
                VERTEXAI_LOCATION,
                VERTEXAI_MODEL,
                query,
                cached_label,
                cached_summary,
            ),
            {},
        ),
        "pain_extraction": (
            _extract_pain_signals_gcp,
            (
                PROJECT_ID,
                VERTEXAI_LOCATION,
                VERTEXAI_MODEL,
                query,
                cached_summary,
                cached_judgement.get("summary_sources"),
            ),
            {},
        ),
    }
    if signal_terms:
        task_map["whisper"] = (
            _fetch_whisper_stream_gcp,
            (
                PROJECT_ID,
                VERTEXAI_LOCATION,
                VERTEXAI_MODEL,
                query,
                cached_label,
                cached_summary,
                signal_terms,
                recent_actions,
            ),
            {},
        )
    catalog, catalog_error = _load_policy_catalog()
    if catalog:
        task_map["policy_select"] = (
            _select_policy_gcp,
            (
                PROJECT_ID,
                VERTEXAI_LOCATION,
                VERTEXAI_MODEL,
                query,
                cached_label,
                cached_summary,
                catalog,
            ),
            {},
        )

    task_results = _run_parallel_tasks(task_map, global_timeout=EXTRAS_PARALLEL_TIMEOUT_SEC)

    action_text = _fallback_action(
        cached_label,
        cached_judgement.get("void_level"),
        recent_actions=recent_actions,
    )
    action_source = "fallback"
    action_error = None
    action_result = task_results.get("night_action")
    if isinstance(action_result, Exception):
        action_error = str(action_result)
    elif action_result:
        action_text = action_result
        action_source = "gemini"
    if _is_action_duplicate(action_text, recent_actions):
        action_text = _fallback_action(
            cached_label,
            cached_judgement.get("void_level"),
            recent_actions=recent_actions,
        )
        if action_source == "gemini":
            action_source = "fallback"
    _register_action(action_text)

    translation_text = None
    translation_source = "fallback"
    translation_error = None
    translation_result = task_results.get("translation")
    if isinstance(translation_result, Exception):
        translation_error = str(translation_result)
        translation_text = cached_label
        translation_source = "fallback"
    elif translation_result:
        translation_text = _clean_translation_text(str(translation_result))
        translation_source = "gemini"
    else:
        translation_text = cached_label
        translation_source = "fallback"

    whisper_items: list[dict[str, str]] = []
    whisper_source = "none"
    whisper_error = None
    if signal_terms:
        whisper_result = task_results.get("whisper")
        if isinstance(whisper_result, Exception):
            whisper_error = str(whisper_result)
        elif whisper_result:
            whisper_items = whisper_result
            whisper_source = "gemini"

    pain_extraction: list[dict[str, Any]] = []
    pain_extraction_error = None
    extraction_result = task_results.get("pain_extraction")
    if isinstance(extraction_result, Exception):
        pain_extraction_error = str(extraction_result)
    elif extraction_result:
        pain_extraction = _filter_pain_signals_by_score(extraction_result)
        try:
            pain_extraction = _apply_pain_signal_embeddings(
                pain_extraction,
                PROJECT_ID,
                VERTEXAI_LOCATION,
                VERTEXAI_EMBEDDING_MODEL,
            )
        except Exception as exc:  # noqa: BLE001
            pain_extraction_error = str(exc)

    action_steps, action_steps_source, action_steps_error = _build_action_steps(
        query,
        cached_label,
        cached_summary,
        cached_policy.get("name"),
        action_text,
        recent_actions=recent_actions,
    )

    policy_payload = None
    policy_result = task_results.get("policy_select")
    if catalog and not isinstance(policy_result, Exception) and policy_result:
        policy_id = policy_result
        if policy_id and policy_id.lower() != "none":
            policy_item = next((entry for entry in catalog if entry.get("id") == policy_id), None)
            if policy_item:
                policy_payload = {
                    "id": policy_item.get("id"),
                    "name": policy_item.get("name"),
                    "summary": policy_item.get("summary"),
                    "scope": policy_item.get("scope"),
                    "url": policy_item.get("url"),
                    "source": "gemini",
                    "score": None,
                    "error": None,
                }
    elif catalog_error:
        policy_payload = {
            **cached_policy,
            "error": catalog_error,
        }

    cached_payload.update(
        {
            "night_action": action_text,
            "night_action_source": action_source,
            "night_action_error": action_error,
            "night_translation": translation_text,
            "night_translation_source": translation_source,
            "night_translation_error": translation_error,
            "whisper_stream": whisper_items,
            "whisper_stream_source": whisper_source,
            "whisper_stream_error": whisper_error,
            "action_steps": action_steps,
            "action_steps_source": action_steps_source,
            "action_steps_error": action_steps_error,
            "pain_extraction": pain_extraction,
            "pain_extraction_error": pain_extraction_error,
            "night_signal": night_signal_snapshot,
        }
    )
    if policy_payload:
        cached_payload["policy"] = policy_payload

    _set_cached_search(query, cached_payload)
    return SearchExtrasResponse(
        query=query,
        night_action=action_text,
        night_action_source=action_source,
        night_action_error=action_error,
        night_translation=translation_text,
        night_translation_source=translation_source,
        night_translation_error=translation_error,
        whisper_stream=whisper_items,
        whisper_stream_source=whisper_source,
        whisper_stream_error=whisper_error,
        action_steps=action_steps,
        action_steps_source=action_steps_source,
        action_steps_error=action_steps_error,
        pain_extraction=pain_extraction,
        pain_extraction_error=pain_extraction_error,
        policy=policy_payload,
        night_signal=night_signal_snapshot,
    )


@app.get("/api/night-seeds", response_model=NightSeedsResponse)
async def night_seeds() -> NightSeedsResponse:
    now = datetime.now(timezone.utc)
    cached_at = SEED_CACHE.get("at")
    if cached_at and (now - cached_at).total_seconds() < SEED_CACHE_TTL_SEC:
        seeds = SEED_CACHE.get("seeds", [])
        seeds = [seed for seed in seeds if _is_seed_candidate(seed)]
        if not seeds:
            return NightSeedsResponse(
                seeds=[],
                generated_at=cached_at.isoformat(),
                source=SEED_CACHE.get("source", "cache"),
                error=SEED_CACHE.get("error") or "No high-signal seeds after filtering.",
            )
        labels = _align_display_labels(seeds, SEED_CACHE.get("labels") or [])
        SEED_CACHE.update(
            {
                "seeds": seeds,
                "labels": labels,
            }
        )
        items = [SeedItem(raw=raw, display=display) for raw, display in zip(seeds, labels)]
        return NightSeedsResponse(
            seeds=items,
            generated_at=cached_at.isoformat(),
            source=SEED_CACHE.get("source", "cache"),
            error=SEED_CACHE.get("error"),
        )

    source = "night-signal-mcp" if NIGHT_SIGNAL_MCP_URL else "none"
    error = None
    mcp_error = None
    seeds: list[str] = []
    terms_with_counts: list[dict[str, Any]] = []
    if NIGHT_SIGNAL_MCP_URL:
        try:
            terms_with_counts = await _fetch_night_signal_terms_mcp_with_counts(
                NIGHT_SIGNAL_MCP_URL,
                NIGHT_SIGNAL_WINDOW_MIN,
                NIGHT_SIGNAL_TOP_LIMIT,
                NIGHT_SIGNAL_NIGHT_ONLY,
            )
            seeds = _filter_seed_terms_by_signal(terms_with_counts)
        except Exception as exc:  # noqa: BLE001
            mcp_error = str(exc)

    if not seeds:
        error = mcp_error or "No high-signal seeds after filtering."
        seeds = []

    labels: list[str] = []
    if seeds:
        try:
            labels = _fetch_display_labels_gcp(
                PROJECT_ID,
                VERTEXAI_LOCATION,
                VERTEXAI_MODEL,
                seeds,
            )
        except Exception as exc:  # noqa: BLE001
            labels = seeds
            error = error or str(exc)

    labels = _align_display_labels(seeds, labels)
    SEED_CACHE.update(
        {
            "at": now,
            "seeds": seeds,
            "labels": labels,
            "source": source,
            "error": error,
        }
    )

    items = [SeedItem(raw=raw, display=display) for raw, display in zip(seeds, labels)]
    return NightSeedsResponse(
        seeds=items,
        generated_at=now.isoformat(),
        source=source,
        error=error,
    )


STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

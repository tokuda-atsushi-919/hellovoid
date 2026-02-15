import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import DeckGL from "@deck.gl/react";
import { ContourLayer, HexagonLayer, ScreenGridLayer } from "@deck.gl/aggregation-layers";
import { Map } from "react-map-gl/maplibre";
import "maplibre-gl/dist/maplibre-gl.css";

const MAP_STYLE = "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json";
const TOKYO_BOUNDS = [
  [139.56, 35.54],
  [139.92, 35.83]
];

const INITIAL_VIEW_STATE = {
  latitude: 35.6895,
  longitude: 139.6917,
  zoom: 10.7,
  pitch: 0,
  bearing: 0
};

const VOID_BADGES = {
  LOW_VOID: { label: "Low Void", color: "#6ad5ff" },
  DEEP_VOID: { label: "Deep Void", color: "#b2c4ff" },
  UNKNOWN: { label: "Unknown", color: "#6c5c56" }
};
const TRAIL_DECAY_MS = 42000;
const TRAIL_MAX = 6;
const ADDITIVE_BLEND = {
  blend: true,
  blendFunc: [770, 1],
  blendEquation: 32774
};
const HEAT_COLORS_GLOW = [
  [90, 0, 8],
  [150, 25, 10],
  [205, 55, 15],
  [245, 140, 35],
  [255, 205, 90]
];
const HEAT_COLORS_CORE = [
  [195, 20, 8],
  [245, 85, 18],
  [255, 150, 40],
  [255, 210, 85],
  [255, 240, 170]
];
const HEAT_COLORS_HALO = [
  [30, 70, 140],
  [65, 120, 210],
  [120, 170, 255],
  [180, 215, 255],
  [230, 245, 255]
];
const HEAT_COLORS_MIST = [
  [18, 35, 90],
  [40, 75, 140],
  [70, 120, 190],
  [120, 170, 220],
  [190, 225, 255]
];
const SEED_SOURCE_LABELS = {
  "night-signal-mcp": "実測(MCP)",
  gemini: "生成(Gemini)",
  fallback: "固定シード",
  cache: "キャッシュ",
  error: "取得失敗",
  unknown: "不明"
};
const SUBLIMATION_SPLITS = { core: 0.35, halo: 0.7 };
const MIST_DRIFT = { lon: 0.0023, lat: 0.0016 };
const NOW_WINDOW_MIN = 15;
const NEAR_RADIUS_KM = 3;
const COUNT_SCALE = 50;
const TREND_THRESHOLD = 0.08;
const SEED_REFRESH_MIN_MS = 300000;

const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
const toTokyoTime = (date) =>
  date.toLocaleTimeString("ja-JP", {
    timeZone: "Asia/Tokyo",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false
  });
const pseudoNoise = (seed) => {
  const raw = Math.sin(seed) * 43758.5453123;
  return raw - Math.floor(raw);
};
const driftPoint = (point, phase) => {
  const seed = point.lat * 12.9898 + point.lon * 78.233;
  const jitterLon = pseudoNoise(seed + phase) - 0.5;
  const jitterLat = pseudoNoise(seed * 1.37 + phase * 1.19) - 0.5;
  const [minLon, minLat] = TOKYO_BOUNDS[0];
  const [maxLon, maxLat] = TOKYO_BOUNDS[1];
  return {
    ...point,
    lon: clamp(point.lon + jitterLon * MIST_DRIFT.lon, minLon, maxLon),
    lat: clamp(point.lat + jitterLat * MIST_DRIFT.lat, minLat, maxLat)
  };
};
const distanceKm = (latA, lonA, latB, lonB) => {
  const toRad = (deg) => (deg * Math.PI) / 180;
  const dLat = toRad(latB - latA);
  const dLon = toRad(lonB - lonA);
  const baseLat = toRad(latA);
  const targetLat = toRad(latB);
  const sinLat = Math.sin(dLat / 2);
  const sinLon = Math.sin(dLon / 2);
  const a = sinLat * sinLat + Math.cos(baseLat) * Math.cos(targetLat) * sinLon * sinLon;
  return 6371 * (2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a)));
};
const buildEstimateRange = (value) => {
  const low = Math.max(5, Math.round(value * 0.85));
  const high = Math.max(low + 3, Math.round(value * 1.15));
  return { low, high };
};

function App() {
  const [seeds, setSeeds] = useState([]);
  const [activeIndex, setActiveIndex] = useState(0);
  const [autoCycle, setAutoCycle] = useState(true);
  const [result, setResult] = useState(null);
  const [points, setPoints] = useState([]);
  const [heatHistory, setHeatHistory] = useState([]);
  const [trailTick, setTrailTick] = useState(0);
  const [status, setStatus] = useState("idle");
  const [seedStatus, setSeedStatus] = useState("idle");
  const [seedError, setSeedError] = useState(null);
  const [layerMode, setLayerMode] = useState("hex");
  const [menuOpen, setMenuOpen] = useState(true);
  const [showControls, setShowControls] = useState(false);
  const [showDetails, setShowDetails] = useState(false);
  const [manualQuery, setManualQuery] = useState("");
  const [nowTick, setNowTick] = useState(0);
  const [countHistory, setCountHistory] = useState([]);
  const visitedSeedSet = useRef(new Set());
  const lastSeedRefreshAt = useRef(0);
  const extrasAbortRef = useRef(null);
  const latestQueryRef = useRef("");
  const [seedMeta, setSeedMeta] = useState({
    source: "unknown",
    generatedAt: null,
    error: null
  });

  const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || "";

  const runSearch = async (targetQuery) => {
    const trimmed = targetQuery.trim();
    if (!trimmed) {
      setResult(null);
      setPoints([]);
      setStatus("idle");
      return;
    }
    setStatus("loading");
    try {
      const response = await fetch(`${apiBaseUrl}/api/search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: trimmed })
      });
      if (!response.ok) {
        throw new Error(`Search failed: ${response.status}`);
      }
      const payload = await response.json();
      setResult(payload);
      setPoints(payload.points || []);
      setStatus("ready");
      latestQueryRef.current = trimmed;
      if (extrasAbortRef.current) {
        extrasAbortRef.current.abort();
      }
      const extrasController = new AbortController();
      extrasAbortRef.current = extrasController;
      fetch(`${apiBaseUrl}/api/search-extras`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: trimmed }),
        signal: extrasController.signal
      })
        .then((extraResponse) => {
          if (!extraResponse.ok) {
            throw new Error(`Extras failed: ${extraResponse.status}`);
          }
          return extraResponse.json();
        })
        .then((extras) => {
          if (latestQueryRef.current !== trimmed) {
            return;
          }
          setResult((prev) => {
            if (!prev) {
              return prev;
            }
            return {
              ...prev,
              ...extras,
              policy: extras.policy || prev.policy,
              night_signal: extras.night_signal || prev.night_signal
            };
          });
        })
        .catch((error) => {
          if (error.name !== "AbortError") {
            console.warn("Extras fetch failed", error);
          }
        });
    } catch (error) {
      setStatus("error");
      setResult({
        display_label: trimmed,
        judgement: { void_level: "UNKNOWN", error: error.message }
      });
      setPoints([]);
    }
  };

  const shuffleSeeds = (items) => {
    const next = [...items];
    for (let i = next.length - 1; i > 0; i -= 1) {
      const swap = Math.floor(Math.random() * (i + 1));
      [next[i], next[swap]] = [next[swap], next[i]];
    }
    return next;
  };

  const handleManualSearch = () => {
    const trimmed = manualQuery.trim();
    if (!trimmed) {
      return;
    }
    setAutoCycle(false);
    runSearch(trimmed);
  };

  const refreshSeeds = useCallback(async (force = false) => {
    const now = Date.now();
    if (!force && now - lastSeedRefreshAt.current < SEED_REFRESH_MIN_MS) {
      return;
    }
    setSeedStatus("loading");
    setSeedError(null);
    try {
      const response = await fetch(`${apiBaseUrl}/api/night-seeds`);
      if (!response.ok) {
        throw new Error(`Seed fetch failed: ${response.status}`);
      }
      const payload = await response.json();
      const seedItems = shuffleSeeds(payload.seeds || []);
      setSeedMeta({
        source: payload.source || "unknown",
        generatedAt: payload.generated_at || null,
        error: payload.error || null
      });
      setSeeds(seedItems);
      if (seedItems.length) {
        setActiveIndex(Math.floor(Math.random() * seedItems.length));
      } else {
        setActiveIndex(0);
      }
      setSeedStatus("ready");
      lastSeedRefreshAt.current = now;
    } catch (error) {
      setSeedStatus("error");
      setSeedError(error.message);
      setSeedMeta({
        source: "error",
        generatedAt: null,
        error: error.message
      });
    }
  }, [apiBaseUrl]);

  useEffect(() => {
    refreshSeeds(true);
  }, [refreshSeeds]);

  useEffect(() => {
    visitedSeedSet.current = new Set();
  }, [seeds]);

  useEffect(() => {
    if (!seeds.length) {
      return;
    }
    const activeSeed = seeds[activeIndex];
    if (activeSeed?.raw) {
      visitedSeedSet.current.add(activeSeed.raw);
      if (visitedSeedSet.current.size >= seeds.length) {
        visitedSeedSet.current = new Set();
        refreshSeeds();
      }
      runSearch(activeSeed.raw);
    }
  }, [activeIndex, seeds]);

  useEffect(() => {
    if (!autoCycle || seeds.length < 2) {
      return;
    }
    const handle = setInterval(() => {
      setActiveIndex((prev) => (prev + 1) % seeds.length);
    }, 9000);
    return () => clearInterval(handle);
  }, [autoCycle, seeds]);

  useEffect(() => {
    const handle = setInterval(() => {
      setNowTick((prev) => prev + 1);
    }, 30000);
    return () => clearInterval(handle);
  }, []);

  useEffect(() => {
    const handle = setInterval(() => {
      setTrailTick((prev) => prev + 1);
    }, 1000);
    return () => clearInterval(handle);
  }, []);

  useEffect(() => {
    if (!points.length) {
      return;
    }
    setHeatHistory((prev) => {
      const now = Date.now();
      const next = [
        { points, at: now },
        ...prev.filter((entry) => now - entry.at < TRAIL_DECAY_MS)
      ];
      return next.slice(0, TRAIL_MAX);
    });
  }, [points]);

  const heatBuckets = useMemo(() => {
    if (!heatHistory.length) {
      return { core: [], halo: [], mist: [] };
    }
    const now = Date.now();
    const buckets = { core: [], halo: [], mist: [] };
    heatHistory.forEach((entry) => {
      const age = now - entry.at;
      const ratio = age / TRAIL_DECAY_MS;
      if (ratio < 0 || ratio > 1) {
        return;
      }
      const decay = Math.pow(1 - ratio, 2.2);
      const weightScale = 0.18 + 0.82 * decay;
      const bucketKey =
        ratio < SUBLIMATION_SPLITS.core
          ? "core"
          : ratio < SUBLIMATION_SPLITS.halo
            ? "halo"
            : "mist";
      entry.points.forEach((point) => {
        const baseWeight = point.weight * weightScale;
        const adjustedWeight =
          bucketKey === "core"
            ? baseWeight
            : bucketKey === "halo"
              ? baseWeight * 0.82
              : baseWeight * 0.6;
        buckets[bucketKey].push({ ...point, weight: adjustedWeight });
      });
    });
    return buckets;
  }, [heatHistory, trailTick]);

  const layers = useMemo(() => {
    const { core, halo, mist } = heatBuckets;
    if (!core.length && !halo.length && !mist.length) {
      return [];
    }
    const driftPhase = trailTick * 0.6;
    const driftedMist = mist.map((point) => driftPoint(point, driftPhase));
    const contourData = halo.length ? halo : core;
    const contourLayer = contourData.length
      ? new ContourLayer({
          id: "void-contours",
          data: contourData,
          cellSize: 200,
          getPosition: (d) => [d.lon, d.lat],
          getWeight: (d) => d.weight,
          contours: [
            { threshold: 0.8, color: [130, 190, 255, 110], strokeWidth: 1.1 },
            { threshold: 1.6, color: [170, 220, 255, 170], strokeWidth: 1.6 }
          ],
          parameters: ADDITIVE_BLEND
        })
      : null;
    if (layerMode === "screen") {
      const screenLayers = [];
      if (driftedMist.length) {
        screenLayers.push(
          new ScreenGridLayer({
            id: "void-screen-mist",
            data: driftedMist,
            cellSizePixels: 110,
            colorRange: HEAT_COLORS_MIST,
            getPosition: (d) => [d.lon, d.lat],
            getWeight: (d) => d.weight,
            opacity: 0.12,
            parameters: ADDITIVE_BLEND
          })
        );
      }
      if (halo.length) {
        screenLayers.push(
          new ScreenGridLayer({
            id: "void-screen-halo",
            data: halo,
            cellSizePixels: 72,
            colorRange: HEAT_COLORS_HALO,
            getPosition: (d) => [d.lon, d.lat],
            getWeight: (d) => d.weight,
            opacity: 0.24,
            parameters: ADDITIVE_BLEND
          })
        );
      }
      if (core.length) {
        screenLayers.push(
          new ScreenGridLayer({
            id: "void-screen-glow",
            data: core,
            cellSizePixels: 60,
            colorRange: HEAT_COLORS_GLOW,
            getPosition: (d) => [d.lon, d.lat],
            getWeight: (d) => d.weight,
            opacity: 0.22,
            parameters: ADDITIVE_BLEND
          }),
          new ScreenGridLayer({
            id: "void-screen-core",
            data: core,
            cellSizePixels: 32,
            colorRange: HEAT_COLORS_CORE,
            getPosition: (d) => [d.lon, d.lat],
            getWeight: (d) => d.weight,
            opacity: 0.6
          })
        );
      }
      if (contourLayer) {
        screenLayers.push(contourLayer);
      }
      return screenLayers;
    }
    const hexLayers = [];
    if (driftedMist.length) {
      hexLayers.push(
        new HexagonLayer({
          id: "void-hex-mist",
          data: driftedMist,
          radius: 720,
          colorRange: HEAT_COLORS_MIST,
          getPosition: (d) => [d.lon, d.lat],
          getWeight: (d) => d.weight,
          extruded: false,
          opacity: 0.12,
          pickable: false,
          parameters: ADDITIVE_BLEND
        })
      );
    }
    if (halo.length) {
      hexLayers.push(
        new HexagonLayer({
          id: "void-hex-halo",
          data: halo,
          radius: 520,
          colorRange: HEAT_COLORS_HALO,
          getPosition: (d) => [d.lon, d.lat],
          getWeight: (d) => d.weight,
          extruded: false,
          opacity: 0.22,
          pickable: false,
          parameters: ADDITIVE_BLEND
        })
      );
    }
    if (core.length) {
      hexLayers.push(
        new HexagonLayer({
          id: "void-hex-glow",
          data: core,
          radius: 380,
          colorRange: HEAT_COLORS_GLOW,
          getPosition: (d) => [d.lon, d.lat],
          getWeight: (d) => d.weight,
          extruded: false,
          opacity: 0.2,
          pickable: false,
          parameters: ADDITIVE_BLEND
        }),
        new HexagonLayer({
          id: "void-hex",
          data: core,
          radius: 230,
          colorRange: HEAT_COLORS_CORE,
          getPosition: (d) => [d.lon, d.lat],
          getWeight: (d) => d.weight,
          extruded: false,
          opacity: 0.6,
          pickable: false
        })
      );
    }
    if (contourLayer) {
      hexLayers.push(contourLayer);
    }
    return hexLayers;
  }, [heatBuckets, layerMode, trailTick]);

  const badge = VOID_BADGES[result?.judgement?.void_level] || VOID_BADGES.UNKNOWN;
  const activeSeed = seeds[activeIndex];
  const seedSourceLabel = useMemo(() => {
    if (!seedMeta?.source) {
      return SEED_SOURCE_LABELS.unknown;
    }
    return SEED_SOURCE_LABELS[seedMeta.source] || seedMeta.source;
  }, [seedMeta]);
  const seedUpdatedLabel = useMemo(() => {
    if (!seedMeta?.generatedAt) {
      return "-";
    }
    const parsed = new Date(seedMeta.generatedAt);
    if (Number.isNaN(parsed.getTime())) {
      return "-";
    }
    return parsed.toLocaleString("ja-JP", { timeZone: "Asia/Tokyo" });
  }, [seedMeta]);
  const signalQuality = useMemo(() => {
    if (!result) {
      return { score: 0, level: "-" };
    }
    let score = 0.1;
    if (result?.judgement?.summary) {
      score += 0.25;
    }
    if ((result?.judgement?.result_count ?? 0) > 0) {
      score += 0.2;
    }
    if (result?.gov && result.gov.gov_worsening !== null && result.gov.gov_worsening !== undefined) {
      score += 0.15;
    }
    if (result?.policy?.source && !["none", "default"].includes(result.policy.source)) {
      score += 0.15;
    }
    if (result?.location?.basis) {
      const basis = String(result.location.basis);
      if (!basis.includes("フォールバック") && basis !== "unknown") {
        score += 0.1;
      }
    }
    if (result?.location?.method && result.location.method !== "未生成") {
      score += 0.05;
    }
    score = Math.min(1, score);
    const level = score >= 0.75 ? "高" : score >= 0.5 ? "中" : "低";
    return { score, level };
  }, [result]);
  const nightSignal = result?.night_signal || {};
  const signalCount = Number.isFinite(nightSignal?.matched_count)
    ? nightSignal.matched_count
    : null;
  const nowWindowLabel = useMemo(() => {
    const windowMin = nightSignal?.window_min || NOW_WINDOW_MIN;
    const now = new Date();
    const start = new Date(now.getTime() - windowMin * 60 * 1000);
    return `${toTokyoTime(start)}-${toTokyoTime(now)}`;
  }, [nowTick, nightSignal?.window_min]);
  const nowEstimate = useMemo(() => {
    if (!points.length || !signalCount) {
      return null;
    }
    let sumLat = 0;
    let sumLon = 0;
    points.forEach((point) => {
      sumLat += point.lat;
      sumLon += point.lon;
    });
    const centerLat = sumLat / points.length;
    const centerLon = sumLon / points.length;
    let nearPoints = 0;
    points.forEach((point) => {
      const distance = distanceKm(centerLat, centerLon, point.lat, point.lon);
      if (distance <= NEAR_RADIUS_KM) {
        nearPoints += 1;
      }
    });
    const totalCount = clamp(Math.round(signalCount * COUNT_SCALE), 12, 1200);
    const ratio = Math.min(1, Math.max(0.05, nearPoints / points.length));
    const nearCount = clamp(Math.round(totalCount * ratio), 6, totalCount);
    return {
      observedCount: signalCount,
      totalCount,
      totalRange: buildEstimateRange(totalCount),
      nearRange: buildEstimateRange(nearCount),
      center: { lat: centerLat, lon: centerLon }
    };
  }, [points, signalCount]);
  useEffect(() => {
    if (!signalCount) {
      return;
    }
    setCountHistory((prev) => [signalCount, ...prev].slice(0, 4));
  }, [signalCount]);
  const trend = useMemo(() => {
    if (countHistory.length < 2) {
      return { icon: "–", label: "揺れ待ち", tone: "flat" };
    }
    const [latest, ...rest] = countHistory;
    const avg = rest.reduce((sum, value) => sum + value, 0) / rest.length;
    if (!avg) {
      return { icon: "–", label: "揺れ待ち", tone: "flat" };
    }
    const diff = (latest - avg) / avg;
    if (diff > TREND_THRESHOLD) {
      return { icon: "↑", label: "増加中", tone: "up" };
    }
    if (diff < -TREND_THRESHOLD) {
      return { icon: "↓", label: "減少", tone: "down" };
    }
    return { icon: "→", label: "横ばい", tone: "flat" };
  }, [countHistory]);
  const locationBasis = useMemo(() => {
    const basis = result?.location?.basis;
    if (!basis) {
      return "-";
    }
    const dataset = result?.location?.dataset;
    return dataset ? `${basis} (${dataset})` : basis;
  }, [result]);
  const policySignals = result?.judgement?.policy_signals;
  const summarySources = result?.judgement?.summary_sources || [];
  const painSignals = result?.pain_extraction || [];
  const summaryFallback = useMemo(() => {
    if (summarySources.length) {
      return null;
    }
    if (!result?.judgement?.summary) {
      return "要約が未取得のため出典がありません";
    }
    return "出典を取得できませんでした";
  }, [result, summarySources]);
  const topWards = useMemo(() => {
    const weights = result?.location?.ward_weights;
    if (!Array.isArray(weights) || !weights.length) {
      return "";
    }
    return [...weights]
      .sort((a, b) => (b.weight || 0) - (a.weight || 0))
      .slice(0, 3)
      .map((entry) => entry.name)
      .join(" / ");
  }, [result]);
  const nowLabel = result?.display_label || activeSeed?.display || "痛み";
  const overlayMessage = useMemo(() => {
    if (!result?.display_label && !activeSeed?.display) {
      return "夜の気配を待機中";
    }
    return `「${nowLabel}」の気配が動いています。`;
  }, [nowLabel, result?.display_label, activeSeed?.display]);
  const translationLine = result?.night_translation;
  const whisperStream = Array.isArray(result?.whisper_stream)
    ? result.whisper_stream.filter((item) => item?.text && String(item.text).trim())
    : [];
  const actionSteps = result?.action_steps || {};
  const actionNow = actionSteps.now || result?.night_action || "今夜の一歩を抽出中...";
  const actionSoon = actionSteps.soon || "明日の一歩を抽出中...";
  const actionPolicy = actionSteps.policy || "";

  return (
    <div className="app-shell">
      <section className="map-stage">
        <DeckGL
          initialViewState={INITIAL_VIEW_STATE}
          controller={false}
          layers={layers}
        >
          <Map
            reuseMaps
            mapStyle={MAP_STYLE}
            maxBounds={TOKYO_BOUNDS}
            minZoom={10.2}
            maxZoom={13.8}
            interactive={false}
          />
        </DeckGL>
        <div className="map-veil" />
        <div className="quiet-banner">
          <div>これは、あなた一人の弱さとは言い切れない。</div>
          <div>今夜、似た揺れがこの街にある。</div>
        </div>

        {!menuOpen && (
          <button
            className="panel-handle"
            onClick={() => setMenuOpen(true)}
          >
            Pulse Menu
          </button>
        )}
        {menuOpen && (
          <div className="floating-panel panel-left">
            <div className="panel-brand">
              <div className="brand-title">
                Hello<span>,</span> Void.
              </div>
              <div className="status-chip">TOKYO 23</div>
            </div>
            <div className="panel-copy">
              夜の検索は未処理の熱。攻撃ではなく接続の信号です。
              ここに集まる気配は、今夜の小さな行動へ変わっていく。
            </div>

            <div className="seed-header">
              <div className="seed-title">Night Signal Console</div>
              <div className="seed-controls">
                <button
                  className="seed-refresh"
                  onClick={() => refreshSeeds(true)}
                >
                  Refresh
                </button>
                <button
                  className="panel-close"
                  onClick={() => setMenuOpen(false)}
                >
                  Hide
                </button>
              </div>
            </div>
            <div className="seed-list">
              {seeds.map((seed, idx) => (
                <button
                  key={seed.raw + idx}
                  className={`seed-item ${idx === activeIndex ? "active" : ""}`}
                  onClick={() => setActiveIndex(idx)}
                >
                  {seed.display}
                </button>
              ))}
              {!seeds.length && (
                <div className="seed-empty">
                  {seedStatus === "loading" && "Loading night seeds..."}
                  {seedStatus === "error" && `Seed error: ${seedError}`}
                  {seedStatus === "idle" && "Awaiting seeds"}
                  {seedStatus === "ready" && "痛みの種が見つかりません"}
                </div>
              )}
            </div>

            <div className="manual-search">
              <div className="manual-title">Manual Query</div>
              <div className="manual-controls">
                <input
                  className="manual-input"
                  value={manualQuery}
                  onChange={(event) => setManualQuery(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      handleManualSearch();
                    }
                  }}
                  placeholder="痛みワードを入力"
                />
                <button className="manual-button" onClick={handleManualSearch}>
                  Search
                </button>
              </div>
            </div>

            <div className="panel-toggle">
              <div className="panel-toggle-title">Controls</div>
              <button
                className="panel-toggle-button"
                onClick={() => setShowControls((prev) => !prev)}
              >
                {showControls ? "Hide" : "Show"}
              </button>
            </div>

            {showControls && (
              <>
                <div className="panel-footer">
                  <div className="label-chip">
                  {status === "loading" && "Scanning signals..."}
                  {status === "ready" && "Signal refreshed"}
                  {status === "error" && "Search failed"}
                  {status === "idle" && "Auto-search running"}
                  </div>
                  <label className="auto-toggle">
                    <input
                      type="checkbox"
                      checked={autoCycle}
                      onChange={(event) => setAutoCycle(event.target.checked)}
                    />
                  Auto cycle signals
                  </label>
                </div>

                <div className="panel-grid">
                  <div className="panel-mini">
                    <div className="panel-mini-title">Layer Mode</div>
                    <label>
                      <input
                        type="radio"
                        name="layer"
                        value="hex"
                        checked={layerMode === "hex"}
                        onChange={() => setLayerMode("hex")}
                      />
                      Hexagon
                    </label>
                    <label>
                      <input
                        type="radio"
                        name="layer"
                        value="screen"
                        checked={layerMode === "screen"}
                        onChange={() => setLayerMode("screen")}
                      />
                      Screen Grid
                    </label>
                  </div>
                  <div className="panel-mini">
                    <div className="panel-mini-title">Engine</div>
                    <div>Agent Builder</div>
                    <div>Gemini (GCP)</div>
                  </div>
                  <div className="panel-mini">
                    <div className="panel-mini-title">Signal Source</div>
                    <div>Seeds: {seedSourceLabel}</div>
                    <div>Updated: {seedUpdatedLabel}</div>
                    {seedMeta?.error && (
                      <div className="panel-mini-note">Seed note: {seedMeta.error}</div>
                    )}
                  </div>
                </div>
              </>
            )}
          </div>
        )}

        <div className="floating-panel panel-right">
          <div className="panel-header">
            <div className="panel-title">Void Verdict</div>
            <div className="label-chip" style={{ background: badge.color, color: "white" }}>
              {badge.label}
            </div>
          </div>
          <div className="now-card">
            <div className="now-title">半径×時間のいま</div>
            <div className="now-window">{nowWindowLabel}</div>
            {nowEstimate ? (
              <>
                <div className="now-origin">
                  起点: 揺れの重心 (観測点の重心)
                </div>
                <div className="now-origin">
                  観測: {nowEstimate.observedCount}件
                  {nightSignal?.matched_term && ` / 該当語: ${nightSignal.matched_term}`}
                </div>
                <div className="now-line">
                  <span>半径{NEAR_RADIUS_KM}kmで「{nowLabel}」</span>
                  <span>
                    推定 {nowEstimate.nearRange.low}〜{nowEstimate.nearRange.high}人
                  </span>
                </div>
                <div className="now-line">
                  <span>東京全体</span>
                  <span>
                    推定 {nowEstimate.totalRange.low}〜{nowEstimate.totalRange.high}人
                  </span>
                </div>
                <div className={`trend-chip ${trend.tone}`}>
                  {trend.icon} {trend.label}
                </div>
              </>
            ) : (
              <div className="now-empty">揺れを計測中</div>
            )}
          </div>
          <div className="signal-card">
            <div className="signal-title">Signal Title</div>
            <div className="signal-body">
              {result?.display_label || activeSeed?.display || "解析中..."}
            </div>
            <div className={`signal-translation ${translationLine ? "" : "ghost"}`}>
              {translationLine || "一行の翻訳を生成中..."}
            </div>
          </div>
          <div className="whisper-card">
            <div className="whisper-title">同時刻の微かな声</div>
            {whisperStream.length ? (
              <div className="whisper-list">
                {whisperStream.slice(0, 6).map((item, idx) => (
                  <div key={`${item.time}-${idx}`} className="whisper-item">
                    <div className="whisper-time">{item.time}</div>
                    <div className="whisper-text">{item.text}</div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="whisper-empty">声を生成中</div>
            )}
          </div>
          <div className="steps-card">
            <div className="steps-title">今夜の一歩</div>
            <div className="step-item">
              <div className="step-label">今すぐ (30秒〜3分)</div>
              <div className="step-body">{actionNow}</div>
            </div>
            <div className="step-item">
              <div className="step-label">明日 (軽い接触)</div>
              <div className="step-body">{actionSoon}</div>
            </div>
            <div className="step-item">
              <div className="step-label">制度 (必要なら)</div>
              {result?.policy?.url ? (
                <div className="step-body">
                  <div className="step-policy-line">
                    {actionPolicy || `制度「${result.policy.name}」を1分だけ開く`}
                  </div>
                  <a
                    className="policy-link"
                    href={result.policy.url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    公式ページを開く
                  </a>
                  {result.policy.summary && (
                    <div className="policy-summary">{result.policy.summary}</div>
                  )}
                </div>
              ) : (
                <div className="step-empty">制度の導線を探索中</div>
              )}
              {result?.policy?.error && (
                <div className="policy-note">Policy note: {result.policy.error}</div>
              )}
            </div>
          </div>
          <div className="detail-toggle">
            <div className="detail-title">詳細</div>
            <button
              className="detail-button"
              onClick={() => setShowDetails((prev) => !prev)}
            >
              {showDetails ? "Hide" : "Show"}
            </button>
          </div>

          {showDetails && (
            <>
              <div className="pain-card">
                <div className="pain-title">Pain Extraction</div>
                {painSignals.length ? (
                  <div className="pain-list">
                    {painSignals.slice(0, 4).map((item, idx) => (
                      <div key={`${item.pain_term}-${idx}`} className="pain-item">
                        <div className="pain-term">{item.pain_term}</div>
                        <div className="pain-meta">
                          <span>強度 {Math.round((item.intensity || 0) * 100)}%</span>
                          {item.novelty_score !== undefined && item.novelty_score !== null && (
                            <span>新規性 {Math.round(item.novelty_score * 100)}%</span>
                          )}
                          {item.category && <span>{item.category}</span>}
                        </div>
                        {item.evidence && <div className="pain-evidence">{item.evidence}</div>}
                        {(item.location_hint || item.actor) && (
                          <div className="pain-hint">
                            {[item.location_hint, item.actor].filter(Boolean).join(" / ")}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="pain-empty">
                    {result?.pain_extraction_error ? `痛み抽出エラー: ${result.pain_extraction_error}` : "抽出待機中"}
                  </div>
                )}
              </div>
              <div className="evidence-card">
                <div className="evidence-title">Evidence Trace</div>
                <div className="evidence-row">
                  <span>信号強度(内部)</span>
                  <span>
                    {signalQuality.level} {Math.round(signalQuality.score * 100)}%
                  </span>
                </div>
                <div className="evidence-row">
                  <span>政策カバレッジ</span>
                  <span>
                    {policySignals?.specific_action ? "具体策あり" : "具体策なし"}
                    {policySignals?.score !== undefined ? ` / score ${policySignals.score}` : ""}
                  </span>
                </div>
                <div className="evidence-row">
                  <span>地理根拠</span>
                  <span>{locationBasis}</span>
                </div>
                <div className="evidence-row">
                  <span>種生成</span>
                  <span>{seedSourceLabel}</span>
                </div>
                {result?.judgement?.source_errors?.length ? (
                  <div className="evidence-note">
                    Source note: {result.judgement.source_errors[0]}
                  </div>
                ) : null}
              </div>
              <div className="detail-card">
                <div className="detail-card-title">Signal Meta</div>
                <div className="result-meta">
                  <div>
                    <strong>表示ラベル:</strong> {result?.display_label || activeSeed?.display || "-"}
                  </div>
                  <div>
                    <strong>検索語:</strong> {result?.query || activeSeed?.raw || "-"}
                  </div>
                  <div>
                    <strong>結果数:</strong> {result?.judgement?.result_count ?? "-"}
                  </div>
                  <div>
                    <strong>要約:</strong> {result?.judgement?.summary || "-"}
                  </div>
                  {summarySources.length ? (
                    <div className="citation-block">
                      <strong>出典:</strong>
                      <div className="citation-list">
                        {summarySources.slice(0, 4).map((item, idx) => (
                          <a
                            key={`${item.uri}-${idx}`}
                            href={item.uri}
                            target="_blank"
                            rel="noreferrer"
                            className="citation-link"
                          >
                            {item.title || item.uri}
                          </a>
                        ))}
                      </div>
                    </div>
                  ) : summaryFallback ? (
                    <div className="citation-empty">{summaryFallback}</div>
                  ) : null}
                  {result?.location?.category_label && (
                    <div>
                      <strong>カテゴリ:</strong>{" "}
                      {result.location.category_label}
                      {result?.location?.pain_score !== undefined
                        ? ` / ${Math.round(result.location.pain_score * 100)}%`
                        : ""}
                    </div>
                  )}
                  <div className="result-muted">
                    <strong>e-Stat:</strong>{" "}
                    {result?.gov?.gov_report_name
                      ? `${result.gov.gov_report_name} / ${result.gov.gov_stat_value ?? "-"} ${result.gov.gov_stat_unit ?? ""}`
                      : "-"}
                  </div>
                  <div className="result-muted">
                    <strong>e-Stat動向:</strong>{" "}
                    {result?.gov?.gov_worsening === null || result?.gov?.gov_worsening === undefined
                      ? "-"
                      : result.gov.gov_worsening
                        ? "悪化"
                        : "改善/横ばい"}
                  </div>
                  {result?.gov?.gov_error && (
                    <div className="result-muted">
                      <strong>e-Stat Error:</strong> {result.gov.gov_stat_note || result.gov.gov_error}
                    </div>
                  )}
                  <div className="result-muted">
                    <strong>政策ソース:</strong> {result?.policy?.source || "-"}
                  </div>
                  <div>
                    <strong>位置根拠:</strong>{" "}
                    {result?.location?.method
                      ? `${result.location.method} / ${result.location.basis || "-"}`
                      : "-"}
                  </div>
                  {result?.location?.mention_source && (
                    <div className="result-muted">
                      <strong>区名抽出:</strong> {result.location.mention_source}
                    </div>
                  )}
                  {result?.location?.rationale && (
                    <div>
                      <strong>根拠説明:</strong> {result.location.rationale}
                    </div>
                  )}
                  <div>
                    <strong>分布上位:</strong> {topWards || "-"}
                  </div>
                  {result?.location?.note && (
                    <div className="result-muted">
                      <strong>Location Note:</strong> {result.location.note}
                    </div>
                  )}
                  {result?.location?.mention_error && (
                    <div className="result-muted">
                      <strong>Location Extract Error:</strong> {result.location.mention_error}
                    </div>
                  )}
                  {result?.judgement?.error && (
                    <div>
                      <strong>Error:</strong> {result.judgement.error}
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </div>

        <div className="map-overlay">
          {overlayMessage}
        </div>
      </section>
    </div>
  );
}

export default App;

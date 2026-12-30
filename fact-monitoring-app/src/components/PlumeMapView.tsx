import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/api";
import type { MapStatePayload, PlumePrediction, TagRecord } from "@/types";

const BASE_LAYERS: Record<string, { label: string; url: string; attribution: string; maxZoom: number }> = {
  osm: {
    label: "Street (OSM)",
    url: "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
    attribution: "&copy; OpenStreetMap contributors",
    maxZoom: 19,
  },
  light: {
    label: "Light map",
    url: "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
    attribution: "Tiles &copy; Esri",
    maxZoom: 16,
  },
  satellite: {
    label: "Satellite",
    url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attribution: "Tiles &copy; Esri",
    maxZoom: 19,
  },
};

const STABILITY_LABELS: Record<string, string> = {
  A: "A · Very unstable",
  B: "B · Unstable",
  C: "C · Slightly unstable",
  D: "D · Neutral",
  E: "E · Slightly stable",
  F: "F · Stable (tight plume)",
};

function fmtDist(m: number): string {
  if (!m) return "0 m";
  if (m >= 1000) return `${(m / 1000).toFixed(2)} km`;
  return `${Math.round(m)} m`;
}

function zoneColor(zone: string): string {
  if (zone === "critical") return "#d6453b";
  if (zone === "high") return "#e68523";
  if (zone === "advisory") return "#c9a016";
  return "#1f7a4f";
}

function tagMarkerColor(t: TagRecord): string {
  if (!t.isPlumeSource) return "#0a8fd1";
  if (!t.isHardwareLive) return "#6b7a84";
  if (t.fault || t.value >= t.highHigh) return "#d6453b";
  if (t.value >= t.limit) return "#e68523";
  return "#1f7a4f";
}

export function PlumeMapView({ canManageReceptors = true }: { canManageReceptors?: boolean }) {
  const mapElRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const tileLayerRef = useRef<L.TileLayer | null>(null);
  const plumeLayerRef = useRef<L.LayerGroup | null>(null);
  const markerLayerRef = useRef<L.LayerGroup | null>(null);
  const ringLayerRef = useRef<L.LayerGroup | null>(null);
  const receptorLayerRef = useRef<L.LayerGroup | null>(null);

  const [mapState, setMapState] = useState<MapStatePayload | null>(null);
  const [prediction, setPrediction] = useState<PlumePrediction | null>(null);
  const [baseLayerKey, setBaseLayerKey] = useState<string>("osm");
  const [mode, setMode] = useState<"live" | "simulated">("simulated");
  const [selectedTag, setSelectedTag] = useState<string>("AT1002");
  const [chemical, setChemical] = useState<string>("NH3");
  const [releaseRateGs, setReleaseRateGs] = useState<number>(250);
  const [releaseHeightM, setReleaseHeightM] = useState<number>(3);
  const [windSpeedMs, setWindSpeedMs] = useState<number>(3.0);
  const [windDirFromDeg, setWindDirFromDeg] = useState<number>(270);
  const [stabilityClass, setStabilityClass] = useState<string>("D");
  const [terrain, setTerrain] = useState<"urban" | "rural">("urban");
  const [horizonMinutes, setHorizonMinutes] = useState<number | null>(null);
  const [useStackFlow, setUseStackFlow] = useState<boolean>(false);
  const [customOrigin, setCustomOrigin] = useState<{ lat: number; lon: number } | null>(null);
  const [pickMode, setPickMode] = useState<"none" | "source" | "receptor">("none");
  const [newRecName, setNewRecName] = useState("");
  const [newRecKind, setNewRecKind] = useState("muster");
  const [newRecLatLng, setNewRecLatLng] = useState<{ lat: number; lon: number } | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [running, setRunning] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const loadState = useCallback(async (refreshWeather = false) => {
    setLoading(true);
    setError(null);
    try {
      const state = await api.getMapState(refreshWeather);
      setMapState(state);
      if (refreshWeather || !prediction) {
        setWindSpeedMs(state.weather.windSpeedMs);
        setWindDirFromDeg(state.weather.windDirFromDeg);
        setStabilityClass(state.weather.stabilityClass);
      }
      if (!prediction && state.plumeSources.length > 0) {
        const preferred =
          state.plumeSources.find((t) => t.tag === "AT1002") ||
          state.plumeSources.find((t) => t.isHardwareLive) ||
          state.plumeSources[0];
        setSelectedTag(preferred.tag);
        if (preferred.chemical) setChemical(preferred.chemical);
        setReleaseHeightM(preferred.releaseHeightM ?? 4);
        const chemDef = state.chemicals.find((c) => c.code === (preferred.chemical || "NH3"));
        if (chemDef) setReleaseRateGs(chemDef.defaultRateGs);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load map state");
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    loadState(false);
  }, [loadState]);

  const activeSourceTag = useMemo(
    () => mapState?.tags.find((t) => t.tag === selectedTag) ?? null,
    [mapState, selectedTag]
  );

  const activeChemInfo = useMemo(
    () => mapState?.chemicals.find((c) => c.code === chemical) ?? null,
    [mapState, chemical]
  );

  const runPrediction = useCallback(async () => {
    if (!mapState) return;
    setRunning(true);
    setError(null);
    try {
      const pred = await api.predictPlume({
        mode,
        tag: customOrigin ? null : selectedTag,
        originLat: customOrigin?.lat ?? null,
        originLon: customOrigin?.lon ?? null,
        chemical,
        releaseRateGs,
        releaseHeightM,
        windSpeedMs,
        windDirFromDeg,
        stabilityClass,
        terrain,
        horizonMinutes,
        useStackFlow,
      });
      setPrediction(pred);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Prediction failed");
    } finally {
      setRunning(false);
    }
  }, [
    mapState,
    mode,
    customOrigin,
    selectedTag,
    chemical,
    releaseRateGs,
    releaseHeightM,
    windSpeedMs,
    windDirFromDeg,
    stabilityClass,
    terrain,
    horizonMinutes,
    useStackFlow,
  ]);

  // Auto-run prediction when inputs change (debounced lightly)
  useEffect(() => {
    if (!mapState) return;
    const t = window.setTimeout(() => {
      runPrediction();
    }, 180);
    return () => window.clearTimeout(t);
  }, [mapState, runPrediction]);

  // Initialize Leaflet map once
  useEffect(() => {
    if (!mapElRef.current || mapRef.current) return;
    const map = L.map(mapElRef.current, {
      center: [10.0769, 76.2994],
      zoom: 14,
      zoomControl: true,
    });
    const base = BASE_LAYERS.osm;
    tileLayerRef.current = L.tileLayer(base.url, {
      attribution: base.attribution,
      maxZoom: base.maxZoom,
    }).addTo(map);
    ringLayerRef.current = L.layerGroup().addTo(map);
    plumeLayerRef.current = L.layerGroup().addTo(map);
    receptorLayerRef.current = L.layerGroup().addTo(map);
    markerLayerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;

    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Switch base tiles
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (tileLayerRef.current) {
      map.removeLayer(tileLayerRef.current);
    }
    const base = BASE_LAYERS[baseLayerKey] ?? BASE_LAYERS.osm;
    tileLayerRef.current = L.tileLayer(base.url, {
      attribution: base.attribution,
      maxZoom: base.maxZoom,
    }).addTo(map);
  }, [baseLayerKey]);

  // Map click handler for picking custom leak origin or adding receptor
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const handler = (e: L.LeafletMouseEvent) => {
      if (pickMode === "source") {
        setCustomOrigin({ lat: e.latlng.lat, lon: e.latlng.lng });
        setPickMode("none");
      } else if (pickMode === "receptor") {
        setNewRecLatLng({ lat: e.latlng.lat, lon: e.latlng.lng });
        setPickMode("none");
      }
    };
    map.on("click", handler);
    mapElRef.current?.style.setProperty("cursor", pickMode === "none" ? "" : "crosshair");
    return () => {
      map.off("click", handler);
    };
  }, [pickMode]);

  // Draw sensor markers
  useEffect(() => {
    const layer = markerLayerRef.current;
    if (!layer || !mapState) return;
    layer.clearLayers();
    for (const t of mapState.tags) {
      if (t.lat == null || t.lon == null) continue;
      const color = tagMarkerColor(t);
      const isSelected = !customOrigin && t.tag === selectedTag;
      const icon = L.divIcon({
        className: "plume-pin-wrap",
        html: `<div class="plume-pin ${isSelected ? "selected" : ""}" style="border-color:${color}">
          <span style="background:${color}"></span>
          <b>${t.tag}</b>
        </div>`,
        iconSize: [74, 22],
        iconAnchor: [10, 11],
      });
      const marker = L.marker([t.lat, t.lon], { icon }).addTo(layer);
      marker.bindPopup(
        `<div style="font-size:12px;line-height:1.45">
          <strong>${t.tag}</strong> · ${t.param}<br/>
          ${t.plant} · ${t.area}<br/>
          Reading: <b>${t.online ? `${t.value} ${t.unit}` : "Offline"}</b><br/>
          Height: ${t.releaseHeightM ?? 0} m · Chem: ${t.chemical || "—"}<br/>
          GPS: ${t.lat.toFixed(5)}, ${t.lon.toFixed(5)}
        </div>`
      );
      marker.on("click", () => {
        if (t.isPlumeSource) {
          setCustomOrigin(null);
          setSelectedTag(t.tag);
          if (t.chemical) setChemical(t.chemical);
          setReleaseHeightM(t.releaseHeightM ?? 4);
        }
      });
    }
    if (customOrigin) {
      const customIcon = L.divIcon({
        className: "plume-pin-wrap",
        html: `<div class="plume-pin selected" style="border-color:#d6453b">
          <span style="background:#d6453b"></span>
          <b>LEAK PT</b>
        </div>`,
        iconSize: [74, 22],
        iconAnchor: [10, 11],
      });
      L.marker([customOrigin.lat, customOrigin.lon], { icon: customIcon })
        .bindPopup(`Custom leak origin: ${customOrigin.lat.toFixed(5)}, ${customOrigin.lon.toFixed(5)}`)
        .addTo(layer);
    }
  }, [mapState, selectedTag, customOrigin]);

  // Draw plume contours, distance rings, wind arrow, and receptor impact pins
  useEffect(() => {
    const pLayer = plumeLayerRef.current;
    const rLayer = ringLayerRef.current;
    const recLayer = receptorLayerRef.current;
    if (!pLayer || !rLayer || !recLayer || !prediction) return;

    pLayer.clearLayers();
    rLayer.clearLayers();
    recLayer.clearLayers();

    const origin: [number, number] = [prediction.inputs.originLat, prediction.inputs.originLon];

    // Distance rings centered on active source
    for (const radius of [250, 500, 1000, 2000, 5000]) {
      L.circle(origin, {
        radius,
        color: "#6b8594",
        weight: 1,
        dashArray: "4 4",
        fill: false,
        interactive: false,
      }).addTo(rLayer);
      const labelLat = origin[0] + radius / 111320.0;
      L.marker([labelLat, origin[1]], {
        interactive: false,
        icon: L.divIcon({
          className: "plume-ring-label",
          html: `<span>${radius >= 1000 ? `${radius / 1000} km` : `${radius} m`}</span>`,
          iconSize: [44, 14],
          iconAnchor: [22, 7],
        }),
      }).addTo(rLayer);
    }

    // GeoJSON iso-concentration polygons
    if (prediction.geojson.features.length > 0) {
      L.geoJSON(prediction.geojson as GeoJSON.FeatureCollection, {
        style: (feature) => {
          const props = feature?.properties ?? {};
          return {
            color: props.color ?? "#e68523",
            weight: 1.6,
            fillColor: props.color ?? "#e68523",
            fillOpacity: props.fillOpacity ?? 0.25,
          };
        },
        onEachFeature: (feature, layer) => {
          const p = feature.properties;
          layer.bindPopup(
            `<div style="font-size:12px;line-height:1.45">
              <strong>${p.shortLabel}</strong> — ${p.label}<br/>
              Threshold: <b>${p.thresholdPpm} ppm</b> (${p.thresholdMgM3} mg/m³)<br/>
              Max Reach: <b>${fmtDist(p.maxReachM)}</b><br/>
              Area: <b>${Number(p.areaKm2).toFixed(3)} km²</b>
            </div>`
          );
        },
      }).addTo(pLayer);
    }

    // Wind direction vector arrow
    if (prediction.windArrow.length === 2) {
      const start: [number, number] = [prediction.windArrow[0][1], prediction.windArrow[0][0]];
      const end: [number, number] = [prediction.windArrow[1][1], prediction.windArrow[1][0]];
      L.polyline([start, end], {
        color: "#0e2a3a",
        weight: 2,
        dashArray: "6 5",
        interactive: false,
      }).addTo(pLayer);
      L.circleMarker(end, {
        radius: 4.5,
        color: "#0e2a3a",
        fillColor: "#0a8fd1",
        fillOpacity: 1,
        weight: 1.5,
        interactive: false,
      })
        .bindTooltip(`Wind → ${prediction.inputs.windDirToCompass} (${prediction.inputs.windSpeedMs} m/s)`)
        .addTo(pLayer);
    }

    // Receptor markers colored by impact zone
    for (const r of prediction.receptors) {
      const col = zoneColor(r.zone);
      const recIcon = L.divIcon({
        className: "plume-rec-wrap",
        html: `<div class="plume-rec" style="background:${col}" title="${r.name}"></div>`,
        iconSize: [12, 12],
        iconAnchor: [6, 6],
      });
      L.marker([r.lat, r.lon], { icon: recIcon })
        .bindPopup(
          `<div style="font-size:12px;line-height:1.45">
            <strong>${r.name}</strong> (${r.kind})<br/>
            Zone: <b style="color:${col}">${r.zoneLabel}</b><br/>
            Distance: ${fmtDist(r.distanceM)} ${r.etaMinutes !== null ? `· ETA ${r.etaMinutes} min` : ""}<br/>
            Est. conc: <b>${r.concentrationPpm} ppm</b> (${r.concentrationMgM3} mg/m³)
          </div>`
        )
        .addTo(recLayer);
    }
  }, [prediction]);

  const handleSelectSource = (tagName: string) => {
    setCustomOrigin(null);
    setSelectedTag(tagName);
    const t = mapState?.tags.find((x) => x.tag === tagName);
    if (t) {
      if (t.chemical) {
        setChemical(t.chemical);
        const ch = mapState?.chemicals.find((c) => c.code === t.chemical);
        if (ch) setReleaseRateGs(ch.defaultRateGs);
      }
      setReleaseHeightM(t.releaseHeightM ?? 4);
      setUseStackFlow(false);
    }
  };

  const handleAddReceptor = async () => {
    if (!newRecName.trim() || !newRecLatLng) return;
    try {
      await api.createReceptor({
        name: newRecName.trim(),
        kind: newRecKind,
        lat: newRecLatLng.lat,
        lon: newRecLatLng.lon,
      });
      setNewRecName("");
      setNewRecLatLng(null);
      await loadState(false);
      await runPrediction();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save receptor");
    }
  };

  const handleDeleteReceptor = async (id?: number) => {
    if (!id) return;
    try {
      await api.deleteReceptor(id);
      await loadState(false);
      await runPrediction();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete receptor");
    }
  };

  const fitToSource = () => {
    const map = mapRef.current;
    if (!map || !prediction) return;
    map.setView([prediction.inputs.originLat, prediction.inputs.originLon], 14);
  };

  const critZone = prediction?.zones.find((z) => z.id === "critical");
  const highZone = prediction?.zones.find((z) => z.id === "high");
  const advZone = prediction?.zones.find((z) => z.id === "advisory");

  return (
    <div className="plume-view">
      {/* Top Mode & Weather Strip */}
      <section className="panel plume-topbar">
        <div className="plume-mode-group">
          <div className="period-tabs">
            <button
              className={mode === "live" ? "active" : ""}
              onClick={() => {
                setMode("live");
                if (mapState) {
                  setWindSpeedMs(mapState.weather.windSpeedMs);
                  setWindDirFromDeg(mapState.weather.windDirFromDeg);
                  setStabilityClass(mapState.weather.stabilityClass);
                }
              }}
            >
              Live weather
            </button>
            <button
              className={mode === "simulated" ? "active" : ""}
              onClick={() => setMode("simulated")}
            >
              Drill / What-if
            </button>
          </div>
          <span className={`plume-mode-badge ${mode === "live" ? "live" : "sim"}`}>
            {mode === "live" ? "LIVE WEATHER" : "SIMULATED DRILL"}
          </span>
          {mapState && (
            <span className="plume-wx-meta">
              {mapState.weather.sourceLabel} · Wind{" "}
              <strong>
                {mapState.weather.windSpeedMs} m/s from {mapState.weather.windDirFromCompass} (
                {mapState.weather.windDirFromDeg}°)
              </strong>{" "}
              · Class <strong>{mapState.weather.stabilityClass}</strong> · {mapState.weather.temperatureC}°C
            </span>
          )}
        </div>
        <div className="plume-top-actions">
          <div className="period-tabs">
            {Object.entries(BASE_LAYERS).map(([key, cfg]) => (
              <button
                key={key}
                className={baseLayerKey === key ? "active" : ""}
                onClick={() => setBaseLayerKey(key)}
              >
                {cfg.label}
              </button>
            ))}
          </div>
          <button className="export-button" onClick={() => loadState(true)} disabled={loading}>
            Refresh weather
          </button>
          <button className="export-button" onClick={fitToSource}>
            Center site
          </button>
        </div>
      </section>

      <div className="plume-disclaimer">
        <strong>Screening estimate only:</strong> Steady-state flat-terrain Gaussian plume (zero external API keys; pure Python + <code>numpy</code>). Placeholder GPS coordinates are seeded for FACT Udyogamandal — verify exact coordinates before operational use. Not a substitute for ALOHA / AERMOD / CALPUFF.
      </div>

      {error && <div className="plume-error">{error}</div>}

      {/* Main Split Layout: Controls | Leaflet Map */}
      <section className="plume-workspace">
        <aside className="panel plume-controls">
          <div className="panel-head">
            <div>
              <h2>Dispersion scenario</h2>
            </div>
            <span className="plume-calc-state">{running ? "Computing…" : "Exact"}</span>
          </div>

          <div className="plume-form">
            <label>
              <span>Source tag</span>
              <select
                value={customOrigin ? "__custom__" : selectedTag}
                onChange={(e) => {
                  if (e.target.value !== "__custom__") handleSelectSource(e.target.value);
                }}
              >
                {(mapState?.plumeSources ?? []).map((t) => (
                  <option key={t.tag} value={t.tag}>
                    {t.tag} — {t.param} ({t.isHardwareLive ? "Live" : "Offline"})
                  </option>
                ))}
                {customOrigin && <option value="__custom__">Custom map point</option>}
              </select>
            </label>

            <div className="plume-inline-actions">
              <button
                className={`export-button ${pickMode === "source" ? "plume-btn-active" : ""}`}
                onClick={() => setPickMode(pickMode === "source" ? "none" : "source")}
              >
                {pickMode === "source" ? "Click on map…" : "Pick leak point"}
              </button>
              {customOrigin && (
                <button className="export-button" onClick={() => setCustomOrigin(null)}>
                  Reset to tag
                </button>
              )}
            </div>

            <label>
              <span>Chemical / Threshold set</span>
              <select
                value={chemical}
                onChange={(e) => {
                  const code = e.target.value;
                  setChemical(code);
                  const ch = mapState?.chemicals.find((c) => c.code === code);
                  if (ch) setReleaseRateGs(ch.defaultRateGs);
                }}
              >
                {(mapState?.chemicals ?? []).map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.name} · {c.reference}
                  </option>
                ))}
              </select>
            </label>

            {activeChemInfo && (
              <div className="plume-presets">
                {activeChemInfo.scenarios.map((sc) => (
                  <button
                    key={sc.label}
                    className={releaseRateGs === sc.rateGs ? "active" : ""}
                    onClick={() => {
                      setUseStackFlow(false);
                      setReleaseRateGs(sc.rateGs);
                    }}
                  >
                    {sc.label}
                  </button>
                ))}
              </div>
            )}

            <label>
              <span>
                Release rate Q — <strong>{releaseRateGs} g/s</strong> ({(releaseRateGs * 3.6).toFixed(0)} kg/hr)
              </span>
              <input
                type="number"
                min={0}
                max={100000}
                step={5}
                value={releaseRateGs}
                disabled={useStackFlow}
                onChange={(e) => setReleaseRateGs(Math.max(0, Number(e.target.value) || 0))}
              />
            </label>

            {activeSourceTag?.flueFlowM3S && activeSourceTag.online && (
              <label className="plume-check">
                <input
                  type="checkbox"
                  checked={useStackFlow}
                  onChange={(e) => setUseStackFlow(e.target.checked)}
                />
                <span>
                  Calculate Q from live stack flow ({activeSourceTag.flueFlowM3S} m³/s)
                </span>
              </label>
            )}

            <div className="plume-two-col">
              <label>
                <span>Release height (m)</span>
                <input
                  type="number"
                  min={0}
                  max={500}
                  value={releaseHeightM}
                  onChange={(e) => setReleaseHeightM(Math.max(0, Number(e.target.value) || 0))}
                />
              </label>
              <label>
                <span>Terrain roughness</span>
                <select value={terrain} onChange={(e) => setTerrain(e.target.value as "urban" | "rural")}>
                  <option value="urban">Urban / Industrial</option>
                  <option value="rural">Rural / Open</option>
                </select>
              </label>
            </div>

            <div className="plume-divider" />

            <label>
              <span>
                Wind speed — <strong>{mode === "live" ? mapState?.weather.windSpeedMs ?? windSpeedMs : windSpeedMs} m/s</strong>
              </span>
              <input
                type="range"
                min={0.5}
                max={15}
                step={0.5}
                disabled={mode === "live"}
                value={mode === "live" ? mapState?.weather.windSpeedMs ?? windSpeedMs : windSpeedMs}
                onChange={(e) => setWindSpeedMs(Number(e.target.value))}
              />
            </label>

            <label>
              <span>
                Wind FROM direction —{" "}
                <strong>
                  {mode === "live" ? mapState?.weather.windDirFromDeg ?? windDirFromDeg : windDirFromDeg}°
                </strong>{" "}
                (plume travels → {prediction?.inputs.windDirToCompass ?? "—"})
              </span>
              <input
                type="range"
                min={0}
                max={359}
                step={1}
                disabled={mode === "live"}
                value={mode === "live" ? mapState?.weather.windDirFromDeg ?? windDirFromDeg : windDirFromDeg}
                onChange={(e) => setWindDirFromDeg(Number(e.target.value))}
              />
            </label>

            <label>
              <span>Pasquill–Gifford stability</span>
              <select
                disabled={mode === "live"}
                value={mode === "live" ? mapState?.weather.stabilityClass ?? stabilityClass : stabilityClass}
                onChange={(e) => setStabilityClass(e.target.value)}
              >
                {Object.entries(STABILITY_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>

            <label>
              <span>Forecast travel horizon</span>
              <div className="period-tabs plume-horizon-tabs">
                {[
                  { label: "Steady", val: null },
                  { label: "T+15m", val: 15 },
                  { label: "T+30m", val: 30 },
                  { label: "T+60m", val: 60 },
                ].map((opt) => (
                  <button
                    key={opt.label}
                    className={horizonMinutes === opt.val ? "active" : ""}
                    onClick={() => setHorizonMinutes(opt.val)}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </label>

            {canManageReceptors && (
              <>
                <div className="plume-divider" />
                <div className="plume-add-rec">
                  <div className="plume-rec-head">
                    <span>Add muster point / receptor</span>
                    <button
                      className={`export-button ${pickMode === "receptor" ? "plume-btn-active" : ""}`}
                      onClick={() => setPickMode(pickMode === "receptor" ? "none" : "receptor")}
                    >
                      {pickMode === "receptor" ? "Click map…" : "Pick coords"}
                    </button>
                  </div>
                  {newRecLatLng && (
                    <div className="plume-rec-form">
                      <small>
                        Selected: {newRecLatLng.lat.toFixed(5)}, {newRecLatLng.lon.toFixed(5)}
                      </small>
                      <input
                        placeholder="Name (e.g. Gate 2 / School)"
                        value={newRecName}
                        onChange={(e) => setNewRecName(e.target.value)}
                      />
                      <div className="plume-two-col">
                        <select value={newRecKind} onChange={(e) => setNewRecKind(e.target.value)}>
                          <option value="muster">Muster point</option>
                          <option value="gate">Gate</option>
                          <option value="school">School</option>
                          <option value="hospital">Hospital</option>
                          <option value="residential">Residential</option>
                          <option value="custom">Custom</option>
                        </select>
                        <button className="report-button" onClick={handleAddReceptor}>
                          Save
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        </aside>

        <div className="panel plume-map-card">
          <div ref={mapElRef} className="plume-leaflet-map" />
          <div className="plume-map-legend">
            <span><i style={{ background: "#d6453b" }} /> {critZone?.shortLabel ?? "Critical"}</span>
            <span><i style={{ background: "#e68523" }} /> {highZone?.shortLabel ?? "High"}</span>
            <span><i style={{ background: "#e5be2e" }} /> {advZone?.shortLabel ?? "Advisory"}</span>
            <span><i className="leg-dot" style={{ background: "#1f7a4f" }} /> Normal Tag</span>
            <span><i className="leg-dot" style={{ background: "#0a8fd1" }} /> ETP Water</span>
            <span className="plume-leg-right">
              {prediction ? `Plume → ${prediction.inputs.windDirToCompass} (${prediction.inputs.windDirToDeg}°)` : ""}
            </span>
          </div>
        </div>
      </section>

      {/* Summary KPI Strip */}
      {prediction && (
        <>
          <section className="kpi-grid plume-kpis">
            <article className="kpi">
              <div>
                <span>PLUME DIRECTION</span>
                <strong>→ {prediction.inputs.windDirToCompass}</strong>
                <small>
                  From {prediction.inputs.windDirFromCompass} ({prediction.inputs.windDirFromDeg}°) ·{" "}
                  {prediction.inputs.windSpeedMs} m/s
                </small>
              </div>
            </article>
            <article className="kpi">
              <div>
                <span>PEAK GROUND CONC.</span>
                <strong>
                  {prediction.peak.concentrationPpm.toLocaleString(undefined, { maximumFractionDigits: 1 })}{" "}
                  <sup>ppm</sup>
                </strong>
                <small>at {fmtDist(prediction.peak.distanceM)} downwind</small>
              </div>
            </article>
            <article className="kpi">
              <div>
                <span>{critZone?.shortLabel ?? "CRITICAL"} REACH</span>
                <strong style={{ color: "#c23a30" }}>{fmtDist(critZone?.maxReachM ?? 0)}</strong>
                <small>{(critZone?.areaKm2 ?? 0).toFixed(3)} km² area</small>
              </div>
            </article>
            <article className="kpi">
              <div>
                <span>{advZone?.shortLabel ?? "ADVISORY"} AREA</span>
                <strong>{(advZone?.areaKm2 ?? 0).toFixed(3)} <sup>km²</sup></strong>
                <small>reach {fmtDist(advZone?.maxReachM ?? 0)}</small>
              </div>
            </article>
          </section>

          {prediction.warnings.length > 0 && (
            <div className="plume-warnings">
              {prediction.warnings.map((w, i) => (
                <div key={i}>⚠ {w}</div>
              ))}
            </div>
          )}

          <section className="plume-tables-grid">
            <article className="panel">
              <div className="panel-head">
                <div>
                  <h2>Threshold zone summary ({prediction.inputs.reference})</h2>
                </div>
              </div>
              <div className="alarm-table-wrap">
                <table className="alarm-history-table rpt-table">
                  <thead>
                    <tr>
                      <th>ZONE</th>
                      <th>THRESHOLD</th>
                      <th>REACH</th>
                      <th>STEADY REACH</th>
                      <th>MAX HALF-WIDTH</th>
                      <th>AREA</th>
                    </tr>
                  </thead>
                  <tbody>
                    {prediction.zones.map((z) => (
                      <tr key={z.id}>
                        <td>
                          <span className="plume-zone-tag" style={{ color: zoneColor(z.id) }}>
                            <i style={{ background: z.color }} />
                            <strong>{z.shortLabel}</strong>
                          </span>
                          <small>{z.label}</small>
                        </td>
                        <td>
                          {z.thresholdPpm} ppm
                          <small>{z.thresholdMgM3} mg/m³</small>
                        </td>
                        <td><strong>{fmtDist(z.maxReachM)}</strong></td>
                        <td>{fmtDist(z.steadyStateReachM)}</td>
                        <td>{fmtDist(z.maxHalfWidthM)}</td>
                        <td>{z.areaKm2.toFixed(4)} km²</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>

            <article className="panel">
              <div className="panel-head">
                <div>
                  <h2>Receptor &amp; muster point impact</h2>
                </div>
              </div>
              <div className="alarm-table-wrap">
                <table className="alarm-history-table rpt-table">
                  <thead>
                    <tr>
                      <th>RECEPTOR</th>
                      <th>DIST.</th>
                      <th>ETA</th>
                      <th>EST. CONC.</th>
                      <th>ZONE</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {prediction.receptors.map((r) => (
                      <tr key={r.id ?? r.name}>
                        <td>
                          <strong>{r.name}</strong>
                          <small>{r.kind}</small>
                        </td>
                        <td>{fmtDist(r.distanceM)}</td>
                        <td>{r.etaMinutes !== null ? `${r.etaMinutes} min` : "—"}</td>
                        <td>
                          {r.concentrationPpm} ppm
                          <small>{r.concentrationMgM3} mg/m³</small>
                        </td>
                        <td>
                          <span
                            className="plume-zone-badge"
                            style={{ color: zoneColor(r.zone), borderColor: zoneColor(r.zone) }}
                          >
                            {r.zoneLabel}
                          </span>
                        </td>
                        <td>
                          {canManageReceptors && r.id && (
                            <button
                              className="row-ack"
                              onClick={() => handleDeleteReceptor(r.id)}
                              title="Remove receptor"
                            >
                              ×
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>
          </section>
        </>
      )}
    </div>
  );
}

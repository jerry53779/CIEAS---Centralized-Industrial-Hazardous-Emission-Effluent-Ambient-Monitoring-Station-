"""Deterministic Gaussian Plume Atmospheric Dispersion Engine (pure Python + numpy).

Produces screening-level GeoJSON iso-concentration contour polygons (AEGL-1/2/3 or %LEL zones),
downwind reach, affected area (km^2), compass sector, and receptor impact checks.

NOTE: Steady-state flat-terrain Gaussian plume is a decision-support screening estimate.
It does NOT model building downwash, complex terrain, or heavy-gas slumping (e.g., cold pressurized NH3/LPG).
For high-consequence emergency response, cross-check with ALOHA / AERMOD / CALPUFF.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from backend.weather import compass_label

# Reference chemical thresholds (published EPA AEGL 60-min / NIOSH / %LEL screening values)
# Concentrations in mg/m^3 at 25 C, 1 atm: mg/m^3 = ppm * MW / 24.45
CHEMICALS: dict[str, dict[str, Any]] = {
    "NH3": {
        "code": "NH3",
        "name": "Ammonia (NH₃)",
        "mw": 17.031,
        "displayUnit": "ppm",
        "reference": "EPA AEGL (60-min)",
        "denseGasNote": "Cold pressurized/liquid NH₃ may behave heavier-than-air near the source before dispersing buoyantly.",
        "zones": [
            {"id": "critical", "label": "AEGL-3 (Life-threatening)", "shortLabel": "AEGL-3", "ppm": 1100.0, "mg_m3": round(1100.0 * 17.031 / 24.45, 2), "color": "#d6453b", "fillOpacity": 0.42},
            {"id": "high", "label": "AEGL-2 (Evacuate / Escape-impairing)", "shortLabel": "AEGL-2", "ppm": 160.0, "mg_m3": round(160.0 * 17.031 / 24.45, 2), "color": "#e68523", "fillOpacity": 0.28},
            {"id": "advisory", "label": "AEGL-1 (Notable discomfort)", "shortLabel": "AEGL-1", "ppm": 30.0, "mg_m3": round(30.0 * 17.031 / 24.45, 2), "color": "#e5be2e", "fillOpacity": 0.18},
        ],
        "scenarios": [
            {"label": "Small flange leak (50 g/s)", "rateGs": 50.0},
            {"label": "Medium valve rupture (250 g/s)", "rateGs": 250.0},
            {"label": "Large line rupture (1,000 g/s)", "rateGs": 1000.0},
        ],
        "defaultRateGs": 250.0,
    },
    "SO2": {
        "code": "SO2",
        "name": "Sulfur Dioxide (SO₂)",
        "mw": 64.066,
        "displayUnit": "ppm",
        "reference": "EPA AEGL (60-min)",
        "denseGasNote": "SO₂ is denser than air (~2.2×); elevated hot stack plumes normally disperse buoyantly via stack rise.",
        "zones": [
            {"id": "critical", "label": "AEGL-3 (Life-threatening)", "shortLabel": "AEGL-3", "ppm": 30.0, "mg_m3": round(30.0 * 64.066 / 24.45, 2), "color": "#d6453b", "fillOpacity": 0.42},
            {"id": "high", "label": "AEGL-2 (Irreversible / Evacuate)", "shortLabel": "AEGL-2", "ppm": 0.75, "mg_m3": round(0.75 * 64.066 / 24.45, 2), "color": "#e68523", "fillOpacity": 0.28},
            {"id": "advisory", "label": "AEGL-1 (Mild irritation)", "shortLabel": "AEGL-1", "ppm": 0.20, "mg_m3": round(0.20 * 64.066 / 24.45, 2), "color": "#e5be2e", "fillOpacity": 0.18},
        ],
        "scenarios": [
            {"label": "Normal stack (15 g/s)", "rateGs": 15.0},
            {"label": "Elevated emission (60 g/s)", "rateGs": 60.0},
            {"label": "Scrubber bypass (250 g/s)", "rateGs": 250.0},
        ],
        "defaultRateGs": 60.0,
    },
    "NOx": {
        "code": "NOx",
        "name": "Nitrogen Oxides (NO₂ eq.)",
        "mw": 46.0055,
        "displayUnit": "ppm",
        "reference": "EPA AEGL (60-min, NO₂)",
        "denseGasNote": "Hot stack NOx disperses via stack height; ground-level conversion between NO and NO₂ varies with ozone/sunlight.",
        "zones": [
            {"id": "critical", "label": "AEGL-3 (Life-threatening)", "shortLabel": "AEGL-3", "ppm": 20.0, "mg_m3": round(20.0 * 46.0055 / 24.45, 2), "color": "#d6453b", "fillOpacity": 0.42},
            {"id": "high", "label": "AEGL-2 (Escape-impairing)", "shortLabel": "AEGL-2", "ppm": 12.0, "mg_m3": round(12.0 * 46.0055 / 24.45, 2), "color": "#e68523", "fillOpacity": 0.28},
            {"id": "advisory", "label": "AEGL-1 (Advisory irritation)", "shortLabel": "AEGL-1", "ppm": 0.50, "mg_m3": round(0.50 * 46.0055 / 24.45, 2), "color": "#e5be2e", "fillOpacity": 0.18},
        ],
        "scenarios": [
            {"label": "Normal stack (12 g/s)", "rateGs": 12.0},
            {"label": "High load upset (50 g/s)", "rateGs": 50.0},
            {"label": "Major NOx release (200 g/s)", "rateGs": 200.0},
        ],
        "defaultRateGs": 50.0,
    },
    "HC_CH4": {
        "code": "HC_CH4",
        "name": "Hydrocarbon Gas (CH₄ eq. / %LEL)",
        "mw": 16.043,
        "displayUnit": "%LEL",
        "reference": "LEL Screening (100% LEL = 50,000 ppm)",
        "denseGasNote": "Heavier hydrocarbons (LPG/C3+) can slump and pool low; methane is buoyant. Treat %LEL alerts conservatively.",
        "zones": [
            {"id": "critical", "label": "50% LEL (Ignition Hazard)", "shortLabel": "50% LEL", "ppm": 25000.0, "mg_m3": round(25000.0 * 16.043 / 24.45, 2), "color": "#d6453b", "fillOpacity": 0.42},
            {"id": "high", "label": "25% LEL (Evacuate & Isolate)", "shortLabel": "25% LEL", "ppm": 12500.0, "mg_m3": round(12500.0 * 16.043 / 24.45, 2), "color": "#e68523", "fillOpacity": 0.28},
            {"id": "advisory", "label": "10% LEL (Gas Alarm Advisory)", "shortLabel": "10% LEL", "ppm": 5000.0, "mg_m3": round(5000.0 * 16.043 / 24.45, 2), "color": "#e5be2e", "fillOpacity": 0.18},
        ],
        "scenarios": [
            {"label": "Minor seal leak (200 g/s)", "rateGs": 200.0},
            {"label": "Moderate vapor leak (1,000 g/s)", "rateGs": 1000.0},
            {"label": "Major pipe rupture (5,000 g/s)", "rateGs": 5000.0},
        ],
        "defaultRateGs": 1000.0,
    },
}


def _briggs_sigmas(x_m: np.ndarray, stability: str, terrain: str = "urban") -> tuple[np.ndarray, np.ndarray]:
    """Standard Briggs (1973) sigma_y(x) and sigma_z(x) dispersion coefficients in meters."""
    x = np.maximum(x_m, 1.0)
    sc = stability.upper()
    if sc not in ("A", "B", "C", "D", "E", "F"):
        sc = "D"

    if terrain == "rural":
        if sc == "A":
            sy = 0.22 * x * np.power(1.0 + 0.0001 * x, -0.5)
            sz = 0.20 * x
        elif sc == "B":
            sy = 0.16 * x * np.power(1.0 + 0.0001 * x, -0.5)
            sz = 0.12 * x
        elif sc == "C":
            sy = 0.11 * x * np.power(1.0 + 0.0001 * x, -0.5)
            sz = 0.08 * x * np.power(1.0 + 0.0002 * x, -0.5)
        elif sc == "D":
            sy = 0.08 * x * np.power(1.0 + 0.0001 * x, -0.5)
            sz = 0.06 * x * np.power(1.0 + 0.0015 * x, -0.5)
        elif sc == "E":
            sy = 0.06 * x * np.power(1.0 + 0.0001 * x, -0.5)
            sz = 0.03 * x * np.power(1.0 + 0.0003 * x, -1.0)
        else:  # F
            sy = 0.04 * x * np.power(1.0 + 0.0001 * x, -0.5)
            sz = 0.016 * x * np.power(1.0 + 0.0003 * x, -1.0)
    else:
        # Urban (McElroy-Pooler / Briggs industrial complex default)
        if sc in ("A", "B"):
            sy = 0.32 * x * np.power(1.0 + 0.0004 * x, -0.5)
            sz = 0.24 * x * np.power(1.0 + 0.001 * x, 0.5)
        elif sc == "C":
            sy = 0.22 * x * np.power(1.0 + 0.0004 * x, -0.5)
            sz = 0.20 * x
        elif sc == "D":
            sy = 0.16 * x * np.power(1.0 + 0.0004 * x, -0.5)
            sz = 0.14 * x * np.power(1.0 + 0.0003 * x, -0.5)
        else:  # E, F
            sy = 0.11 * x * np.power(1.0 + 0.0004 * x, -0.5)
            sz = 0.08 * x * np.power(1.0 + 0.0015 * x, -0.5)

    return np.maximum(sy, 0.1), np.maximum(sz, 0.1)


def _xy_to_lonlat(
    x_downwind: np.ndarray,
    y_crosswind: np.ndarray,
    origin_lat: float,
    origin_lon: float,
    wind_dir_from_deg: float,
) -> list[list[float]]:
    """Transform downwind (x, y) meters into GeoJSON [lon, lat] coordinates."""
    # Meteorological wind_dir_from is where wind blows FROM; plume travels TO +180 deg clockwise from North.
    theta_to = math.radians((wind_dir_from_deg + 180.0) % 360.0)
    sin_t = math.sin(theta_to)
    cos_t = math.cos(theta_to)

    # Downwind unit vector: (east=sin_t, north=cos_t); crosswind left-hand: (east=-cos_t, north=sin_t)
    east_m = x_downwind * sin_t - y_crosswind * cos_t
    north_m = x_downwind * cos_t + y_crosswind * sin_t

    m_per_lat = 111320.0
    m_per_lon = 111320.0 * max(math.cos(math.radians(origin_lat)), 0.01)

    lats = origin_lat + north_m / m_per_lat
    lons = origin_lon + east_m / m_per_lon
    return [[round(float(lo), 6), round(float(la), 6)] for lo, la in zip(lons, lats)]


def _lonlat_to_xy(
    lat: float,
    lon: float,
    origin_lat: float,
    origin_lon: float,
    wind_dir_from_deg: float,
) -> tuple[float, float]:
    """Inverse transform receptor (lat, lon) to downwind (x, y) meters relative to source."""
    m_per_lat = 111320.0
    m_per_lon = 111320.0 * max(math.cos(math.radians(origin_lat)), 0.01)
    east_m = (lon - origin_lon) * m_per_lon
    north_m = (lat - origin_lat) * m_per_lat

    theta_to = math.radians((wind_dir_from_deg + 180.0) % 360.0)
    sin_t = math.sin(theta_to)
    cos_t = math.cos(theta_to)

    x_down = east_m * sin_t + north_m * cos_t
    y_cross = -east_m * cos_t + north_m * sin_t
    return x_down, y_cross


def _centerline_conc_mg_m3(
    x_m: np.ndarray,
    q_gs: float,
    u_ms: float,
    h_m: float,
    z_m: float,
    stability: str,
    terrain: str,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute centerline concentration C(x, 0, z) in mg/m^3 (Q in g/s -> *1000 mg/s) and sigma_y."""
    sy, sz = _briggs_sigmas(x_m, stability, terrain)
    q_mg_s = q_gs * 1000.0
    vert = np.exp(-0.5 * np.square((z_m - h_m) / sz)) + np.exp(-0.5 * np.square((z_m + h_m) / sz))
    c0 = (q_mg_s / (2.0 * math.pi * u_ms * sy * sz)) * vert
    return c0, sy


def compute_plume_prediction(
    *,
    origin_lat: float,
    origin_lon: float,
    chemical_code: str = "NH3",
    release_rate_gs: float = 250.0,
    release_height_m: float = 4.0,
    wind_speed_ms: float = 3.0,
    wind_dir_from_deg: float = 270.0,
    stability_class: str = "D",
    terrain: str = "urban",
    receptor_height_m: float = 1.5,
    max_distance_m: float = 10000.0,
    horizon_minutes: int | None = None,
    receptors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run deterministic Gaussian plume model and return GeoJSON contours + zone stats + receptor impacts."""
    chem_key = chemical_code if chemical_code in CHEMICALS else "NH3"
    chem = CHEMICALS[chem_key]
    q = max(0.0, float(release_rate_gs))
    u_input = max(0.0, float(wind_speed_ms))
    u = max(u_input, 0.5)  # Numerical floor for calm wind stability
    h = max(0.0, float(release_height_m))
    z = max(0.0, float(receptor_height_m))
    wd_from = float(wind_dir_from_deg) % 360.0
    wd_to = (wd_from + 180.0) % 360.0
    sc = stability_class.upper() if stability_class.upper() in ("A", "B", "C", "D", "E", "F") else "D"
    terr = "rural" if terrain == "rural" else "urban"

    warnings: list[str] = []
    if u_input < 1.0:
        warnings.append(
            f"Calm wind ({u_input:.1f} m/s) floored to 0.5 m/s: Gaussian plume accuracy degrades below 1.0 m/s; treat plume radius conservatively."
        )
    if chem.get("denseGasNote"):
        warnings.append(chem["denseGasNote"])

    # Log-spaced grid gives high resolution near the source AND accurate far-field tails up to max_distance_m
    x_max = max(500.0, min(float(max_distance_m), 25000.0))
    if horizon_minutes is not None and horizon_minutes > 0:
        horizon_dist = u * float(horizon_minutes) * 60.0
        x_eval_max = max(50.0, min(x_max, horizon_dist))
    else:
        horizon_dist = None
        x_eval_max = x_max

    xs = np.unique(np.concatenate([
        np.geomspace(5.0, min(x_eval_max, 500.0), 140) if x_eval_max > 5.0 else np.array([5.0]),
        np.linspace(min(x_eval_max, 500.0), x_eval_max, 180) if x_eval_max > 500.0 else np.array([x_eval_max]),
    ]))
    c0, sy = _centerline_conc_mg_m3(xs, q, u, h, z, sc, terr)

    # Also compute steady-state peak downwind distance & conc without horizon clip
    xs_full = np.geomspace(5.0, x_max, 360)
    c0_full, _ = _centerline_conc_mg_m3(xs_full, q, u, h, z, sc, terr)
    peak_idx = int(np.argmax(c0_full)) if len(c0_full) else 0
    peak_mg_m3 = float(c0_full[peak_idx]) if len(c0_full) else 0.0
    peak_dist_m = float(xs_full[peak_idx]) if len(xs_full) else 0.0
    peak_ppm = peak_mg_m3 * 24.45 / chem["mw"]

    features: list[dict[str, Any]] = []
    zone_summaries: list[dict[str, Any]] = []

    # Render from outer (advisory) to inner (critical) so red sits visibly on top
    for zone in reversed(chem["zones"]):
        thresh = float(zone["mg_m3"])
        mask = (q > 0) & (c0 >= thresh)
        idx = np.where(mask)[0]

        # Compute unclipped steady-state max reach for reporting
        full_idx = np.where((q > 0) & (c0_full >= thresh))[0]
        steady_reach_m = float(xs_full[full_idx[-1]]) if len(full_idx) else 0.0

        if len(idx) < 2:
            zone_summaries.append({
                "id": zone["id"],
                "label": zone["label"],
                "shortLabel": zone["shortLabel"],
                "thresholdMgM3": thresh,
                "thresholdPpm": zone["ppm"],
                "color": zone["color"],
                "maxReachM": round(float(xs[idx[-1]]), 0) if len(idx) else 0.0,
                "steadyStateReachM": round(steady_reach_m, 0),
                "maxHalfWidthM": 0.0,
                "areaKm2": 0.0,
                "clippedByHorizon": False,
                "exceeded": len(full_idx) > 0,
            })
            continue

        xz = xs[idx]
        c0z = c0[idx]
        syz = sy[idx]
        ratio = np.maximum(c0z / thresh, 1.0)
        half_w = syz * np.sqrt(2.0 * np.log(ratio))

        # Exact area (km^2) = integral of 2 * y_max(x) dx
        area_m2 = float(np.trapezoid(2.0 * half_w, xz)) if hasattr(np, "trapezoid") else float(np.trapz(2.0 * half_w, xz))
        area_km2 = area_m2 / 1_000_000.0
        reach_m = float(xz[-1])
        max_hw_m = float(np.max(half_w))
        clipped = horizon_dist is not None and steady_reach_m > horizon_dist

        # Downsample slightly for crisp lightweight GeoJSON
        if len(xz) > 90:
            sel = np.unique(np.linspace(0, len(xz) - 1, 90, dtype=int))
            xz_p, hw_p = xz[sel], half_w[sel]
        else:
            xz_p, hw_p = xz, half_w

        # Close cleanly at tip (0 width) and near start if touching origin
        upper_x = xz_p
        upper_y = hw_p
        lower_x = xz_p[::-1]
        lower_y = -hw_p[::-1]
        poly_x = np.concatenate([upper_x, np.array([xz_p[-1]]) if not clipped else np.array([]), lower_x])
        poly_y = np.concatenate([upper_y, np.array([0.0]) if not clipped else np.array([]), lower_y])
        ring = _xy_to_lonlat(poly_x, poly_y, origin_lat, origin_lon, wd_from)
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])

        features.append({
            "type": "Feature",
            "properties": {
                "zoneId": zone["id"],
                "label": zone["label"],
                "shortLabel": zone["shortLabel"],
                "thresholdMgM3": thresh,
                "thresholdPpm": zone["ppm"],
                "color": zone["color"],
                "fillOpacity": zone["fillOpacity"],
                "maxReachM": round(reach_m, 0),
                "areaKm2": round(area_km2, 4),
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [ring],
            },
        })

        zone_summaries.append({
            "id": zone["id"],
            "label": zone["label"],
            "shortLabel": zone["shortLabel"],
            "thresholdMgM3": thresh,
            "thresholdPpm": zone["ppm"],
            "color": zone["color"],
            "maxReachM": round(reach_m, 0),
            "steadyStateReachM": round(steady_reach_m, 0),
            "maxHalfWidthM": round(max_hw_m, 0),
            "areaKm2": round(area_km2, 4),
            "clippedByHorizon": clipped,
            "exceeded": True,
        })

    # Reorder summary Critical -> High -> Advisory for readability
    zone_summaries.reverse()

    # Check receptors inside plume
    receptor_impacts: list[dict[str, Any]] = []
    for rec in receptors or []:
        rlat, rlon = float(rec["lat"]), float(rec["lon"])
        x_d, y_c = _lonlat_to_xy(rlat, rlon, origin_lat, origin_lon, wd_from)
        dist_m = math.hypot(x_d, y_c)
        conc_mg = 0.0
        zone_hit = "safe"
        zone_label = "Below Advisory"
        eta_min: float | None = None

        if x_d > 1.0 and q > 0 and (horizon_dist is None or x_d <= horizon_dist):
            x_arr = np.array([x_d])
            c_center, sy_r = _centerline_conc_mg_m3(x_arr, q, u, h, z, sc, terr)
            conc_mg = float(c_center[0]) * math.exp(-0.5 * (y_c / float(sy_r[0])) ** 2)
            eta_min = round((x_d / u) / 60.0, 1)
            for zone in chem["zones"]:  # critical -> high -> advisory
                if conc_mg >= float(zone["mg_m3"]):
                    zone_hit = zone["id"]
                    zone_label = zone["shortLabel"]
                    break

        conc_ppm = conc_mg * 24.45 / chem["mw"]
        receptor_impacts.append({
            "id": rec.get("id"),
            "name": rec["name"],
            "kind": rec.get("kind", "custom"),
            "lat": rlat,
            "lon": rlon,
            "distanceM": round(dist_m, 0),
            "downwindM": round(x_d, 0),
            "concentrationMgM3": round(conc_mg, 3),
            "concentrationPpm": round(conc_ppm, 3),
            "zone": zone_hit,
            "zoneLabel": zone_label,
            "etaMinutes": eta_min,
        })

    # Centerline arrow end point for visual clarity
    arrow_len = max(600.0, min(x_eval_max, max([z_["maxReachM"] for z_ in zone_summaries] + [800.0]) * 1.15))
    arrow_coords = _xy_to_lonlat(np.array([0.0, arrow_len]), np.array([0.0, 0.0]), origin_lat, origin_lon, wd_from)

    return {
        "disclaimer": (
            "Screening / decision-support estimate only (steady-state flat-terrain Gaussian plume). "
            "Not a substitute for ALOHA/AERMOD/CALPUFF or emergency-response authority."
        ),
        "warnings": warnings,
        "inputs": {
            "originLat": round(origin_lat, 6),
            "originLon": round(origin_lon, 6),
            "chemical": chem["code"],
            "chemicalName": chem["name"],
            "reference": chem["reference"],
            "releaseRateGs": round(q, 2),
            "releaseRateKgHr": round(q * 3.6, 2),
            "releaseHeightM": round(h, 1),
            "windSpeedMs": round(u_input, 2),
            "windDirFromDeg": round(wd_from, 1),
            "windDirFromCompass": compass_label(wd_from),
            "windDirToDeg": round(wd_to, 1),
            "windDirToCompass": compass_label(wd_to),
            "stabilityClass": sc,
            "terrain": terr,
            "horizonMinutes": horizon_minutes,
        },
        "peak": {
            "concentrationMgM3": round(peak_mg_m3, 2),
            "concentrationPpm": round(peak_ppm, 2),
            "distanceM": round(peak_dist_m, 0),
        },
        "zones": zone_summaries,
        "geojson": {
            "type": "FeatureCollection",
            "features": features,
        },
        "windArrow": arrow_coords,
        "receptors": sorted(
            receptor_impacts,
            key=lambda r: ({"critical": 0, "high": 1, "advisory": 2, "safe": 3}[r["zone"]], r["distanceM"]),
        ),
    }


def list_chemicals() -> list[dict[str, Any]]:
    return [
        {
            "code": c["code"],
            "name": c["name"],
            "displayUnit": c["displayUnit"],
            "reference": c["reference"],
            "defaultRateGs": c["defaultRateGs"],
            "scenarios": c["scenarios"],
            "zones": [
                {"id": z["id"], "shortLabel": z["shortLabel"], "label": z["label"], "ppm": z["ppm"], "mgM3": z["mg_m3"], "color": z["color"]}
                for z in c["zones"]
            ],
        }
        for c in CHEMICALS.values()
    ]

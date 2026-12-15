import { useEffect, useState } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import type { TagRecord, TagTrendResponse } from "@/types";

export function TagDetailView({
  item,
  onBack,
  onEdit,
}: {
  item: TagRecord;
  onBack: () => void;
  onEdit?: (tag: TagRecord) => void;
}) {
  const [trend, setTrend] = useState<TagTrendResponse | null>(null);

  useEffect(() => {
    let active = true;
    const load = () => {
      api
        .getTrends(item.tag, "8H")
        .then((res) => {
          if (active) setTrend(res);
        })
        .catch(() => {});
    };
    load();
    const id = window.setInterval(load, 5000);
    return () => {
      active = false;
      window.clearInterval(id);
    };
  }, [item.tag]);

  const points = trend?.points.length
    ? trend.points.map((p) => p.value)
    : [item.value];
  const max = Math.max(item.limit * 1.25, ...points, 1);
  const denom = Math.max(points.length - 1, 1);
  const path = points
    .map((value, index) => `${55 + index * (770 / denom)},${218 - (value / max) * 165}`)
    .join(" ");
  const limitY = 218 - (item.limit / max) * 165;
  const labels =
    trend && trend.points.length >= 5
      ? [0, 0.25, 0.5, 0.75, 1].map((f, idx) =>
          idx === 4
            ? "NOW"
            : trend.points[Math.min(trend.points.length - 1, Math.floor(f * (trend.points.length - 1)))].label
        )
      : ["03:00", "05:00", "07:00", "09:00", "NOW"];

  return (
    <div className="tag-detail-view">
      <button className="back-link" onClick={onBack}>
        <span>‹</span> Back to all tags
      </button>

      <section className="instrument-hero panel">
        <div className="instrument-identity">
          <div className={`instrument-glyph ${item.online ? "online" : "offline"}`}>
            <Icon name="activity" size={25} />
          </div>
          <div>
            <span>
              INSTRUMENT TAG {item.isHardwareLive ? "· UNO R4 HARDWARE" : ""}
            </span>
            <h2>{item.tag}</h2>
            <p>
              {item.param} · {item.area}
            </p>
          </div>
        </div>
        <div className="instrument-hero-status">
          <span className={`connection-state ${item.online ? "online" : "offline"}`}>
            <i />
            {item.online ? "Online" : "Offline"}
          </span>
          <div>
            <small>LAST DATA RECEIVED</small>
            <strong className={!item.online ? "stale" : ""}>{item.lastSeen}</strong>
          </div>
          {onEdit && (
            <button
              type="button"
              className="row-ack"
              style={{ width: "auto", padding: "0 10px", height: "29px" }}
              onClick={() => onEdit(item)}
            >
              Edit limits
            </button>
          )}
          <button aria-label="Options">
            <Icon name="more" />
          </button>
        </div>
      </section>

      <section className="instrument-kpis">
        <article className="panel primary-reading">
          <span>CURRENT READING</span>
          <div>
            <strong>{item.online ? item.value.toLocaleString() : "—"}</strong>
            <small>{item.unit}</small>
          </div>
          <em
            className={
              item.value >= item.limit ? "warning" : item.online ? "normal" : "offline"
            }
          >
            {!item.online
              ? "NO SIGNAL"
              : item.value >= item.limit
              ? "HIGH LIMIT"
              : "WITHIN NORMAL RANGE"}
          </em>
        </article>
        <article className="panel">
          <span>SIGNAL QUALITY</span>
          <strong className={item.online ? "green-text" : "red-text"}>{item.quality}</strong>
          <small>{item.online ? "Stable Modbus response" : "Connection timeout"}</small>
        </article>
        <article className="panel">
          <span>LOOP CURRENT</span>
          <strong>
            {item.online ? item.ma.toFixed(2) : "0.00"} <small>mA</small>
          </strong>
          <small>Expected range 4–20 mA</small>
        </article>
        <article className="panel">
          <span>CALIBRATION</span>
          <strong className={item.calibration.includes("due") ? "amber-text" : "green-text"}>
            {item.calibration}
          </strong>
          <small>
            {item.calibration.includes("due") ? "Service attention required" : "Certificate verified"}
          </small>
        </article>
      </section>

      <section className="instrument-content-grid">
        <article className="panel instrument-chart-card">
          <div className="instrument-card-head">
            <div>
              <span>RECENT SIGNAL HISTORY</span>
              <h2>Last 8 hours</h2>
            </div>
            <div className="trend-live">
              <i /> LIVE
            </div>
          </div>
          <div className="instrument-chart">
            <svg viewBox="0 0 880 270" preserveAspectRatio="none">
              <defs>
                <linearGradient id="instrumentFill" x1="0" y1="0" x2="0" y2="1">
                  <stop stopColor="#39d2c0" stopOpacity=".25" />
                  <stop offset="1" stopColor="#39d2c0" stopOpacity="0" />
                </linearGradient>
              </defs>
              {[53, 94, 135, 176, 218].map((y) => (
                <line key={y} x1="55" y1={y} x2="825" y2={y} className="gridline" />
              ))}
              <line x1="55" y1={limitY} x2="825" y2={limitY} className="limit-line" />
              <text x="815" y={limitY - 7} textAnchor="end" className="limit-text">
                HIGH · {item.limit} {item.unit}
              </text>
              {item.online && (
                <>
                  <polygon points={`${path} 825,218 55,218`} fill="url(#instrumentFill)" />
                  <polyline points={path} className="full-trend-line" />
                  <circle
                    cx="825"
                    cy={218 - ((points.at(-1) ?? item.value) / max) * 165}
                    r="5"
                    className="end-dot"
                  />
                </>
              )}
              {!item.online && (
                <text x="440" y="140" textAnchor="middle" className="no-signal-text">
                  NO LIVE DATA · LAST RECEIVED {item.lastSeen.toUpperCase()}
                </text>
              )}
              {labels.map((label, index) => (
                <text
                  key={`${label}-${index}`}
                  x={55 + index * 192.5}
                  y="250"
                  textAnchor={index === 0 ? "start" : index === 4 ? "end" : "middle"}
                >
                  {label}
                </text>
              ))}
            </svg>
          </div>
        </article>

        <aside className="panel instrument-summary">
          <div className="instrument-card-head">
            <div>
              <span>INSTRUMENT SUMMARY</span>
              <h2>Configuration</h2>
            </div>
          </div>
          <dl>
            <div>
              <dt>Plant</dt>
              <dd>{item.plant}</dd>
            </div>
            <div>
              <dt>Area / section</dt>
              <dd>{item.area}</dd>
            </div>
            <div>
              <dt>Parameter</dt>
              <dd>{item.param}</dd>
            </div>
            <div>
              <dt>Modbus register</dt>
              <dd>{item.register}</dd>
            </div>
            <div>
              <dt>Engineering range</dt>
              <dd>
                {item.lrv ?? 0} – {item.urv ?? (item.highHigh * 1.5).toFixed(1)} {item.unit}
              </dd>
            </div>
            {item.limitLow !== null && item.limitLow !== undefined && (
              <div>
                <dt>Low alarm</dt>
                <dd className="amber-text">
                  {item.limitLow} {item.unit}
                </dd>
              </div>
            )}
            <div>
              <dt>High alarm</dt>
              <dd className="amber-text">
                {item.limit} {item.unit}
              </dd>
            </div>
            <div>
              <dt>High-high alarm</dt>
              <dd className="red-text">
                {item.highHigh} {item.unit}
              </dd>
            </div>
            {item.isHardwareLive && (
              <div>
                <dt>Hardware channel</dt>
                <dd>
                  Board {item.board ?? 1} · {item.pin || "A0"}
                </dd>
              </div>
            )}
            <div>
              <dt>Scan interval</dt>
              <dd>5 seconds</dd>
            </div>
          </dl>
        </aside>
      </section>
    </div>
  );
}

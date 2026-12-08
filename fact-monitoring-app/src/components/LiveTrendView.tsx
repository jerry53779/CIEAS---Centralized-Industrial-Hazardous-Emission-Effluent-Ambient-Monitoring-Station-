import { useEffect, useState } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import type { TagRecord, TagTrendResponse } from "@/types";

export function LiveTrendView({
  sensors,
  selected,
  onSelect,
}: {
  sensors: TagRecord[];
  selected: TagRecord;
  onSelect: (sensor: TagRecord) => void;
}) {
  const [range, setRange] = useState("8H");
  const [paused, setPaused] = useState(false);
  const [tagFilter, setTagFilter] = useState("");
  const [trendData, setTrendData] = useState<TagTrendResponse | null>(null);

  useEffect(() => {
    let active = true;
    const load = () => {
      api
        .getTrends(selected.tag, range)
        .then((res) => {
          if (active) setTrendData(res);
        })
        .catch(() => {});
    };
    load();
    if (paused) return () => { active = false; };
    const id = window.setInterval(load, 5000);
    return () => {
      active = false;
      window.clearInterval(id);
    };
  }, [selected.tag, range, paused]);

  const filteredList = sensors.filter((s) =>
    `${s.tag} ${s.param} ${s.area}`.toLowerCase().includes(tagFilter.trim().toLowerCase())
  );

  const points = trendData?.points.length
    ? trendData.points
    : [{ time: "NOW", label: "NOW", value: selected.value, ma: selected.ma, raw: selected.raw, fault: selected.fault }];
  const values = points.map((p) => p.value);
  const max = Math.max(selected.limit * 1.22, ...values, 1);
  const denom = Math.max(values.length - 1, 1);
  const path = values
    .map((value, index) => `${58 + index * (802 / denom)},${245 - (value / max) * 190}`)
    .join(" ");
  const limitY = 245 - (selected.limit / max) * 190;
  const average = trendData?.stats.average ?? selected.value;
  const minimum = trendData?.stats.minimum ?? selected.value;
  const maximum = trendData?.stats.maximum ?? selected.value;
  const loopCurrent = trendData?.stats.loopCurrentMa ?? selected.ma;

  const axisLabels = (() => {
    if (points.length <= 1) return ["NOW", "NOW", "NOW", "NOW", "NOW", "NOW"];
    return [0, 0.2, 0.4, 0.6, 0.8, 1].map((frac, idx) =>
      idx === 5 ? "NOW" : points[Math.min(points.length - 1, Math.floor(frac * (points.length - 1)))].label
    );
  })();

  return (
    <div className="full-trend-layout">
      <aside className="trend-tags panel">
        <div className="subview-head">
          <div>
            <span>AVAILABLE SIGNALS</span>
            <h2>Live tags</h2>
          </div>
          <b>{sensors.length}</b>
        </div>
        <label className="tag-search">
          <Icon name="search" size={15} />
          <input
            value={tagFilter}
            onChange={(e) => setTagFilter(e.target.value)}
            placeholder="Filter tags..."
          />
        </label>
        <div className="trend-tag-list">
          {filteredList.map((sensor) => (
            <button
              key={sensor.tag}
              className={sensor.tag === selected.tag ? "active" : ""}
              onClick={() => onSelect(sensor)}
            >
              <i className={sensor.online ? sensor.tone : "offline"} />
              <span>
                <strong>{sensor.tag}</strong>
                <small>
                  {sensor.param}
                  <br />
                  {sensor.area}
                </small>
              </span>
              <b>
                {sensor.online ? sensor.value.toLocaleString() : "—"}
                <small>{sensor.unit}</small>
              </b>
            </button>
          ))}
        </div>
      </aside>

      <section className="trend-workspace">
        <article className="panel full-chart-panel">
          <div className="full-chart-head">
            <div>
              <div className="signal-title">
                <i className={selected.online ? selected.tone : "offline"} />
                <span>
                  <b>
                    {selected.tag}
                    {selected.isHardwareLive ? " · UNO R4 LIVE" : ""}
                  </b>
                  <small>
                    {selected.param} · {selected.area}
                  </small>
                </span>
              </div>
            </div>
            <div className="chart-actions">
              <div className="range-switch">
                {["1H", "8H", "24H", "7D"].map((item) => (
                  <button
                    key={item}
                    className={range === item ? "active" : ""}
                    onClick={() => setRange(item)}
                  >
                    {item}
                  </button>
                ))}
              </div>
              <button
                className={`pause-button ${paused ? "paused" : ""}`}
                onClick={() => setPaused(!paused)}
              >
                {paused ? "Resume live" : "Pause live"}
              </button>
            </div>
          </div>

          <div className="full-stats">
            <div>
              <span>LIVE VALUE</span>
              <strong>
                {selected.online ? selected.value.toLocaleString() : "—"} <small>{selected.unit}</small>
              </strong>
              <em className={selected.online ? selected.tone : "offline"}>
                ● {!selected.online ? "Offline" : selected.tone === "warning" ? "High" : "Normal"}
              </em>
            </div>
            <div>
              <span>{range} AVERAGE</span>
              <strong>
                {selected.online ? average.toFixed(selected.value > 100 ? 0 : 2) : "—"} <small>{selected.unit}</small>
              </strong>
            </div>
            <div>
              <span>MINIMUM</span>
              <strong>
                {selected.online ? minimum.toFixed(selected.value > 100 ? 0 : 2) : "—"} <small>{selected.unit}</small>
              </strong>
            </div>
            <div>
              <span>MAXIMUM</span>
              <strong>
                {selected.online ? maximum.toFixed(selected.value > 100 ? 0 : 2) : "—"} <small>{selected.unit}</small>
              </strong>
            </div>
            <div>
              <span>HIGH LIMIT</span>
              <strong className="amber-text">
                {selected.limit.toLocaleString()} <small>{selected.unit}</small>
              </strong>
            </div>
          </div>

          <div className="full-chart">
            <div className="chart-unit">{selected.unit}</div>
            <svg viewBox="0 0 920 300" preserveAspectRatio="none">
              <defs>
                <linearGradient id="fullChartFill" x1="0" y1="0" x2="0" y2="1">
                  <stop stopColor="#39d2c0" stopOpacity=".32" />
                  <stop offset="1" stopColor="#39d2c0" stopOpacity=".01" />
                </linearGradient>
              </defs>
              {[55, 102, 150, 197, 245].map((y) => (
                <line key={y} x1="58" y1={y} x2="860" y2={y} className="gridline" />
              ))}
              {[58, 218, 378, 538, 698, 860].map((x) => (
                <line key={x} x1={x} y1="40" x2={x} y2="245" className="gridline vertical" />
              ))}
              <line x1="58" y1={limitY} x2="860" y2={limitY} className="limit-line" />
              <text x="850" y={limitY - 8} textAnchor="end" className="limit-text">
                HIGH LIMIT · {selected.limit} {selected.unit}
              </text>
              {selected.online ? (
                <>
                  <polygon points={`${path} 860,245 58,245`} fill="url(#fullChartFill)" />
                  <polyline points={path} className="full-trend-line" />
                  {values.map((value, index) =>
                    index % Math.max(1, Math.floor(values.length / 8)) === 0 ? (
                      <circle
                        key={index}
                        cx={58 + index * (802 / denom)}
                        cy={245 - (value / max) * 190}
                        r="2.5"
                        className="sample-dot"
                      />
                    ) : null
                  )}
                  <circle
                    cx="860"
                    cy={245 - ((values.at(-1) ?? selected.value) / max) * 190}
                    r="5"
                    className="end-dot"
                  />
                </>
              ) : (
                <text x="459" y="150" textAnchor="middle" className="no-signal-text">
                  NO LIVE DATA · SENSOR OFFLINE (NOT CONNECTED TO MQTT)
                </text>
              )}
              <text x="48" y="59" textAnchor="end">
                {max.toFixed(0)}
              </text>
              <text x="48" y="106" textAnchor="end">
                {(max * 0.75).toFixed(0)}
              </text>
              <text x="48" y="154" textAnchor="end">
                {(max * 0.5).toFixed(0)}
              </text>
              <text x="48" y="201" textAnchor="end">
                {(max * 0.25).toFixed(0)}
              </text>
              <text x="48" y="249" textAnchor="end">
                0
              </text>
              {axisLabels.map((label, index) => (
                <text
                  key={`${label}-${index}`}
                  x={58 + index * 160}
                  y="276"
                  textAnchor={index === 0 ? "start" : index === 5 ? "end" : "middle"}
                >
                  {label}
                </text>
              ))}
            </svg>
            <div className="chart-legend">
              <span>
                <i /> Live process value
              </span>
              <span>
                <i className="limit" /> Configured high limit
              </span>
              <span className="sample-rate">
                Sample rate: 5 seconds · {paused ? "Display paused" : `Streaming live (${trendData?.source ?? "db"})`}
              </span>
            </div>
          </div>
        </article>

        <div className="trend-bottom-grid">
          <article className="panel health-card">
            <div>
              <span>LOOP CURRENT</span>
              <strong>
                {loopCurrent.toFixed(2)} <small>mA</small>
              </strong>
            </div>
            <div className="loop-gauge">
              <i />
              <b style={{ left: `${Math.min(96, Math.max(4, ((loopCurrent - 4) / 16) * 100))}%` }} />
            </div>
            <div className="health-card-footer">
              <span>4 mA</span>
              <em>{!selected.online ? "Offline" : selected.fault ? "Loop fault" : "Healthy signal"}</em>
              <span>20 mA</span>
            </div>
          </article>

          <article className="panel health-card">
            <div>
              <span>DATA QUALITY</span>
              <strong>
                {(trendData?.stats.dataQualityPct ?? (selected.online ? 100 : 0)).toFixed(2)}
                <small>%</small>
              </strong>
            </div>
            <div className="quality-bars">
              {[10, 14, 16, 13, 17, 15, 18, 18, 16, 19, 17, 20, 19, 21, 20, 22].map((height, index) => (
                <i key={index} style={{ height }} />
              ))}
            </div>
            <div className="health-card-footer">
              <span>{points.length} samples in window</span>
              <em>Historian synced</em>
            </div>
          </article>

          <article className="panel health-card signal-detail">
            <span>INSTRUMENT DETAIL</span>
            <dl>
              <div>
                <dt>Modbus register</dt>
                <dd>{selected.register}</dd>
              </div>
              <div>
                <dt>Last update</dt>
                <dd>{selected.lastSeen}</dd>
              </div>
              <div>
                <dt>Raw 12-bit ADC</dt>
                <dd>{selected.raw !== null ? `${selected.raw} / 4095` : "Simulated"}</dd>
              </div>
              <div>
                <dt>Scan quality</dt>
                <dd className={selected.fault ? "red-text" : "green-text"}>
                  {selected.fault ? "FAULT" : "GOOD"}
                </dd>
              </div>
            </dl>
          </article>
        </div>
      </section>
    </div>
  );
}

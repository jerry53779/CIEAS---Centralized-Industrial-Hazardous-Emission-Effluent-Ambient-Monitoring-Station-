import { useCallback, useEffect, useState } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import type { ArchivedReport, ReportData, ReportPeriod, ReportSensor } from "@/types";

function todayIstIso(): string {
  const now = new Date();
  const istMs = now.getTime() + 5.5 * 60 * 60 * 1000;
  return new Date(istMs).toISOString().slice(0, 10);
}

function statusClass(status: string): string {
  if (status === "Compliant") return "rpt-compliant";
  if (status === "Transient Excursion") return "rpt-excursion";
  if (status === "Non-Compliant") return "rpt-noncompliant";
  return "rpt-nodata";
}

function formatNum(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return Number(v).toLocaleString(undefined, { maximumFractionDigits: digits });
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function SensorTrendSvg({ sensor, period }: { sensor: ReportSensor; period: ReportPeriod }) {
  const pts = (sensor.buckets ?? []).filter((b) => b.sampleCount > 0 && b.avg !== null);
  if (!pts.length) return null;

  const width = 720;
  const height = 195;
  const padL = 44;
  const padR = 16;
  const padT = 18;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const maxData = Math.max(...pts.map((p) => p.max ?? p.avg ?? 0));
  const minData = Math.min(...pts.map((p) => p.min ?? p.avg ?? 0));
  const limitH = sensor.limitHigh;
  const limitHH = sensor.limitHighHigh;
  const limitLow = sensor.limitLow ?? null;

  const yMax = Math.max(maxData, limitH) * 1.16 || 1;
  const yMin = Math.min(minData, limitLow !== null ? limitLow : 0, 0);
  const ySpan = Math.max(yMax - yMin, 1);
  const xFor = (i: number) =>
    pts.length === 1 ? padL + plotW / 2 : padL + (i / (pts.length - 1)) * plotW;
  const yFor = (v: number) => padT + plotH - ((v - yMin) / ySpan) * plotH;

  const avgPoints = pts.map((p, i) => `${xFor(i).toFixed(1)},${yFor(p.avg ?? 0).toFixed(1)}`).join(" ");
  const upperEnv = pts.map((p, i) => `${xFor(i).toFixed(1)},${yFor(p.max ?? p.avg ?? 0).toFixed(1)}`);
  const lowerEnv = [...pts]
    .reverse()
    .map((p, i) => `${xFor(pts.length - 1 - i).toFixed(1)},${yFor(p.min ?? p.avg ?? 0).toFixed(1)}`);
  const envPolygon = [...upperEnv, ...lowerEnv].join(" ");

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => yMin + f * ySpan);
  const xStep = Math.max(1, Math.floor(pts.length / 8));
  const xTickIdx = pts.map((_, i) => i).filter((i) => i % xStep === 0 || i === pts.length - 1);

  return (
    <div className="rpt-chart-card">
      <div className="rpt-chart-title">
        <strong>
          {sensor.tag} — {sensor.param}
        </strong>
        <span>
          {sensor.area} · {period === "daily" ? "15-min buckets" : "Daily buckets"} · {sensor.unit}
        </span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="rpt-svg" role="img" aria-label={`${sensor.tag} trend chart`}>
        {yTicks.map((t, i) => (
          <g key={i}>
            <line x1={padL} y1={yFor(t)} x2={width - padR} y2={yFor(t)} className="rpt-grid" />
            <text x={padL - 6} y={yFor(t) + 3} textAnchor="end" className="rpt-axis-text">
              {formatNum(t, t >= 100 ? 0 : 1)}
            </text>
          </g>
        ))}

        {pts.length > 1 ? (
          <>
            <polygon points={envPolygon} fill="rgba(10, 143, 209, 0.14)" />
            <polyline points={avgPoints} fill="none" stroke="#0a8fd1" strokeWidth="1.9" />
          </>
        ) : (
          <line
            x1={xFor(0)}
            y1={yFor(pts[0].min ?? pts[0].avg ?? 0)}
            x2={xFor(0)}
            y2={yFor(pts[0].max ?? pts[0].avg ?? 0)}
            stroke="#0a8fd1"
            strokeWidth="4"
            strokeOpacity="0.45"
          />
        )}

        {pts.map((p, i) => (
          <circle key={p.key} cx={xFor(i)} cy={yFor(p.avg ?? 0)} r={pts.length === 1 ? 4.5 : 2.2} fill="#0a8fd1" />
        ))}

        <line x1={padL} y1={yFor(limitH)} x2={width - padR} y2={yFor(limitH)} stroke="#c9822a" strokeWidth="1.3" strokeDasharray="5 4" />
        <text x={width - padR} y={Math.max(12, yFor(limitH) - 4)} textAnchor="end" className="rpt-limit-h">
          HIGH {formatNum(limitH, 1)}
        </text>

        {limitHH <= yMax && (
          <>
            <line x1={padL} y1={yFor(limitHH)} x2={width - padR} y2={yFor(limitHH)} stroke="#c23a30" strokeWidth="1.1" strokeDasharray="2 3" />
            <text x={width - padR} y={Math.max(12, yFor(limitHH) - 4)} textAnchor="end" className="rpt-limit-hh">
              HH {formatNum(limitHH, 1)}
            </text>
          </>
        )}

        {limitLow !== null && (
          <>
            <line x1={padL} y1={yFor(limitLow)} x2={width - padR} y2={yFor(limitLow)} stroke="#7b61b8" strokeWidth="1.1" strokeDasharray="4 4" />
            <text x={padL + 4} y={yFor(limitLow) - 4} textAnchor="start" className="rpt-axis-text">
              LOW {formatNum(limitLow, 1)}
            </text>
          </>
        )}

        {xTickIdx.map((i) => (
          <text key={i} x={xFor(i)} y={height - 12} textAnchor="middle" className="rpt-axis-text">
            {pts[i].label}
          </text>
        ))}
      </svg>
      <div className="rpt-chart-legend">
        <span><i className="leg-avg" /> Bucket Avg</span>
        <span><i className="leg-env" /> Min–Max Envelope</span>
        <span><i className="leg-h" /> High Limit ({formatNum(limitH, 1)} {sensor.unit})</span>
      </div>
    </div>
  );
}

export function ReportsView({
  globalPlant,
  lockedPlant,
}: {
  globalPlant?: string;
  lockedPlant?: string | null;
}) {
  const [period, setPeriod] = useState<ReportPeriod>("daily");
  const [targetDate, setTargetDate] = useState<string>(todayIstIso());
  const [shift, setShift] = useState<string>("All");
  const [plant, setPlant] = useState<string>(lockedPlant || globalPlant || "All facilities");
  const [report, setReport] = useState<ReportData | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [archive, setArchive] = useState<ArchivedReport[]>([]);
  const [archiving, setArchiving] = useState<boolean>(false);
  const [toast, setToast] = useState<string | null>(null);

  const loadArchive = useCallback(() => {
    api.getReportArchive().then((r) => setArchive(r.files)).catch(() => {});
  }, []);

  const loadPreview = useCallback(() => {
    setLoading(true);
    setError(null);
    const effectiveDate = period === "monthly" ? targetDate.slice(0, 7) : targetDate.slice(0, 10);
    api
      .getReportPreview({
        period,
        date: effectiveDate,
        plant,
        shift: period === "daily" ? shift : "All",
      })
      .then((data) => {
        setReport(data);
        setLoading(false);
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Failed to load report preview");
        setLoading(false);
      });
  }, [period, targetDate, plant, shift]);

  useEffect(() => {
    loadPreview();
  }, [loadPreview]);

  useEffect(() => {
    loadArchive();
  }, [loadArchive]);

  const effectiveDate = period === "monthly" ? targetDate.slice(0, 7) : targetDate.slice(0, 10);
  const exportDocxUrl = api.getReportExportUrl({
    period,
    date: effectiveDate,
    plant,
    shift: period === "daily" ? shift : "All",
    format: "docx",
  });
  const exportPdfUrl = api.getReportExportUrl({
    period,
    date: effectiveDate,
    plant,
    shift: period === "daily" ? shift : "All",
    format: "pdf",
  });

  const handleSaveArchive = async (fmt: "pdf" | "docx") => {
    setArchiving(true);
    setToast(null);
    try {
      const res = await api.archiveReport({
        period,
        date: effectiveDate,
        plant,
        shift: period === "daily" ? shift : "All",
        format: fmt,
      });
      setToast(`Archived ${res.file.filename}`);
      loadArchive();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Archive save failed");
    } finally {
      setArchiving(false);
    }
  };

  const plantsList = report?.meta.availablePlants ?? ["All facilities", "Ammonia Plant", "Captive Power Plant"];
  const snapshotInstruments = report
    ? report.registerSummary.instruments.filter(
        (x) => x.status.startsWith("Live") || x.calibration.toLowerCase().includes("due")
      ).slice(0, 20)
    : [];

  return (
    <div className="reports-view">
      {/* Controls Toolbar (hidden during print) */}
      <section className="panel rpt-controls no-print">
        <div className="alarm-toolbar rpt-toolbar-wrap">
          <div className="rpt-filter-group">
            <div className="period-tabs">
              {(["daily", "weekly", "monthly"] as ReportPeriod[]).map((p) => (
                <button
                  key={p}
                  className={period === p ? "active" : ""}
                  onClick={() => {
                    setPeriod(p);
                    if (p === "monthly" && targetDate.length > 7) {
                      setTargetDate(targetDate.slice(0, 7));
                    } else if (p !== "monthly" && targetDate.length === 7) {
                      setTargetDate(`${targetDate}-01`);
                    }
                  }}
                >
                  {p.charAt(0).toUpperCase() + p.slice(1)}
                </button>
              ))}
            </div>

            <input
              type={period === "monthly" ? "month" : "date"}
              className="rpt-input"
              value={period === "monthly" ? targetDate.slice(0, 7) : targetDate.slice(0, 10)}
              onChange={(e) => setTargetDate(e.target.value)}
              aria-label="Report target date"
            />

            {period === "daily" && (
              <select
                className="rpt-select"
                value={shift}
                onChange={(e) => setShift(e.target.value)}
                aria-label="Select shift"
              >
                <option value="All">All shifts (A/B/C)</option>
                <option value="A">Shift A (06:00–14:00)</option>
                <option value="B">Shift B (14:00–22:00)</option>
                <option value="C">Shift C (22:00–06:00)</option>
              </select>
            )}

            <select
              className="rpt-select"
              value={lockedPlant || plant}
              disabled={Boolean(lockedPlant)}
              onChange={(e) => setPlant(e.target.value)}
              aria-label="Select plant filter"
            >
              {(lockedPlant ? [lockedPlant] : plantsList).map((pl) => (
                <option key={pl} value={pl}>
                  {pl}
                </option>
              ))}
            </select>
          </div>

          <div className="rpt-action-group">
            <button className="export-button" onClick={loadPreview} disabled={loading}>
              {loading ? "Refreshing..." : "Refresh Preview"}
            </button>
            <a className="export-button rpt-btn-link" href={exportDocxUrl}>
              Download DOCX
            </a>
            <a className="report-button rpt-btn-link" href={exportPdfUrl}>
              Download PDF
            </a>
            <button className="export-button" onClick={() => window.print()}>
              Print Preview
            </button>
            <button
              className="export-button"
              onClick={() => handleSaveArchive("pdf")}
              disabled={archiving}
              title="Save a timestamped PDF copy to backend reports archive"
            >
              {archiving ? "Saving..." : "Archive PDF"}
            </button>
          </div>
        </div>
        {(error || toast) && (
          <div className={`rpt-banner-msg ${error ? "err" : "ok"}`}>
            {error || toast}
          </div>
        )}
      </section>

      {/* Formal Printable Report Sheet */}
      {loading && !report ? (
        <section className="panel rpt-loading">Computing exact SQL/Python telemetry aggregations…</section>
      ) : report ? (
        <article className="panel report-sheet">
          {/* Letterhead */}
          <header className="rpt-letterhead">
            <div className="rpt-logo-box">
              <img src="/fact-logo.jpg" alt="FACT — Pioneers in Progress" />
            </div>
            <div className="rpt-title-box">
              <h2>{report.meta.title.toUpperCase()}</h2>
              <p>
                {report.meta.stationName} · Site Code: <strong>{report.meta.siteCode}</strong> · Ref:{" "}
                <code>{report.meta.docRef}</code>
              </p>
            </div>
          </header>

          {/* Meta Grid */}
          <div className="rpt-meta-grid">
            <div>
              <small>REPORTING PERIOD</small>
              <strong>{report.meta.periodDisplay}</strong>
            </div>
            <div>
              <small>FACILITY FILTER</small>
              <strong>{report.meta.plant}</strong>
            </div>
            <div>
              <small>SHIFT SCOPE</small>
              <strong>{report.meta.shiftLabel}</strong>
            </div>
            <div>
              <small>OPERATOR ON DUTY</small>
              <strong>
                {report.meta.operatorName} ({report.meta.operatorEmployeeId})
              </strong>
            </div>
            <div>
              <small>WINDOW (IST)</small>
              <strong>
                {report.meta.startLocal.slice(0, 16)} – {report.meta.endLocal.slice(0, 16)}
              </strong>
            </div>
            <div>
              <small>DATA SOURCE</small>
              <strong>
                {report.meta.dataSource.toUpperCase()} ({report.meta.scanIntervalSeconds}s cadence)
              </strong>
            </div>
            <div>
              <small>FIRST / LAST SAMPLE</small>
              <strong>
                {report.meta.firstDataAt || "—"} → {report.meta.lastDataAt || "—"}
              </strong>
            </div>
            <div>
              <small>GENERATED AT</small>
              <strong>{report.meta.generatedAt}</strong>
            </div>
          </div>

          {report.meta.fallbackNote && (
            <div className="rpt-fallback-note no-print">
              Using local SQLite telemetry fallback ({report.meta.fallbackNote}).
            </div>
          )}

          {/* Section 1: KPI Strip */}
          <section className="rpt-section">
            <h3 className="rpt-sec-title">1. Executive Summary &amp; KPI Scorecard</h3>
            <div className="rpt-kpi-strip">
              <div>
                <small>TOTAL SAMPLES</small>
                <strong>{report.kpis.totalSamples.toLocaleString()}</strong>
                <span>{report.kpis.avgAvailabilityPct.toFixed(1)}% avg availability</span>
              </div>
              <div>
                <small>ACTIVE CHANNELS</small>
                <strong>
                  {report.kpis.reportingChannels} / {report.kpis.activeChannels}
                </strong>
                <span>{report.kpis.noDataCount} no-data</span>
              </div>
              <div>
                <small>OVERALL COMPLIANCE</small>
                <strong>
                  {report.kpis.overallCompliancePct !== null
                    ? `${report.kpis.overallCompliancePct.toFixed(2)}%`
                    : "—"}
                </strong>
                <span>{report.kpis.totalBreaches} breach(es)</span>
              </div>
              <div>
                <small>ALARMS IN PERIOD</small>
                <strong>
                  {report.kpis.activeAlarms} / {report.kpis.totalAlarms}
                </strong>
                <span>{report.kpis.unacknowledgedAlarms} unacknowledged</span>
              </div>
              <div>
                <small>DATA SOURCE</small>
                <strong>{report.kpis.dataSource.toUpperCase()}</strong>
                <span>{report.kpis.windowRows.toLocaleString()} DB rows</span>
              </div>
            </div>
          </section>

          {/* Section 2: Deterministic Observations */}
          <section className="rpt-section">
            <h3 className="rpt-sec-title">2. Deterministic Observations &amp; Compliance Notes</h3>
            <p className="rpt-summary-text">{report.observations.executiveSummary}</p>
            <ul className="rpt-obs-list">
              {report.observations.channelNotes.map((note, idx) => (
                <li key={idx}>{note}</li>
              ))}
            </ul>
            <h4 className="rpt-sub-title">Priority Attention &amp; Maintenance Items</h4>
            <ul className="rpt-obs-list rpt-attention-list">
              {report.observations.attentionItems.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          </section>

          {/* Section 3: Channel Telemetry Table */}
          <section className="rpt-section">
            <h3 className="rpt-sec-title">3. Channel-Wise Telemetry &amp; Limit Compliance</h3>
            <div className="alarm-table-wrap">
              <table className="alarm-history-table rpt-table">
                <thead>
                  <tr>
                    <th>TAG</th>
                    <th>PARAMETER / AREA</th>
                    <th>UNIT</th>
                    <th>SAMPLES</th>
                    <th>AVAIL.</th>
                    <th>MIN</th>
                    <th>AVG</th>
                    <th>MAX (PEAK AT)</th>
                    <th>H / HH LIMIT</th>
                    <th>BREACH (H/HH/L)</th>
                    <th>FAULTS</th>
                    <th>IN-LIMIT %</th>
                    <th>STATUS</th>
                  </tr>
                </thead>
                <tbody>
                  {report.sensors.map((s) => (
                    <tr key={s.tag}>
                      <td>
                        <strong className="directory-tag">{s.tag}</strong>
                        <small>
                          B{s.board} · {s.pin || "—"}
                        </small>
                      </td>
                      <td>
                        <strong>{s.param}</strong>
                        <small>{s.area}</small>
                      </td>
                      <td>{s.unit}</td>
                      <td>{s.sampleCount.toLocaleString()}</td>
                      <td>{s.dataAvailabilityPct.toFixed(1)}%</td>
                      <td>{formatNum(s.min)}</td>
                      <td>
                        <strong>{formatNum(s.avg)}</strong>
                      </td>
                      <td>
                        <strong>{formatNum(s.max)}</strong>
                        {s.maxAt && <small>{s.maxAt.slice(5, 19)}</small>}
                      </td>
                      <td>
                        {formatNum(s.limitHigh, 1)} / {formatNum(s.limitHighHigh, 1)}
                      </td>
                      <td>
                        {s.highBreachCount} / {s.highHighBreachCount} / {s.lowBreachCount}
                      </td>
                      <td>{s.faultCount}</td>
                      <td>{s.pctWithinLimits !== null ? `${s.pctWithinLimits.toFixed(2)}%` : "—"}</td>
                      <td>
                        <span className={`rpt-status-pill ${statusClass(s.status)}`}>{s.status}</span>
                      </td>
                    </tr>
                  ))}
                  {!report.sensors.length && (
                    <tr>
                      <td colSpan={13} style={{ textAlign: "center", padding: 20 }}>
                        No live hardware channels match the selected facility filter.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {/* Section 4: Period Breakdown */}
          <section className="rpt-section">
            <h3 className="rpt-sec-title">
              {report.meta.period === "daily"
                ? "4. Shift-Wise Breakdown (Shifts A / B / C)"
                : report.meta.period === "weekly"
                ? "4. Day-by-Day Weekly Matrix"
                : "4. Day-by-Day Monthly Matrix & Plant Rollup"}
            </h3>
            <div className="alarm-table-wrap">
              <table className="alarm-history-table rpt-table">
                <thead>
                  <tr>
                    <th>PERIOD</th>
                    <th>{report.meta.period === "daily" ? "WINDOW" : "DAY"}</th>
                    <th>SAMPLES</th>
                    <th>BREACHES</th>
                    <th>FAULTS</th>
                    <th>COMPLIANCE %</th>
                    {report.sensors.slice(0, 6).map((s) => (
                      <th key={s.tag}>{s.tag} AVG</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {report.periodBreakdown.map((br) => (
                    <tr key={br.key}>
                      <td>
                        <strong>{br.label}</strong>
                      </td>
                      <td>{br.window || br.weekday || "—"}</td>
                      <td>{br.sampleCount.toLocaleString()}</td>
                      <td>{br.breaches}</td>
                      <td>{br.faults}</td>
                      <td>{br.compliancePct !== null ? `${br.compliancePct.toFixed(2)}%` : "—"}</td>
                      {report.sensors.slice(0, 6).map((s) => {
                        const match = br.sensors.find((x) => x.tag === s.tag);
                        return <td key={s.tag}>{formatNum(match?.avg)}</td>;
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {report.meta.period === "monthly" && report.plantRollup.length > 0 && (
              <>
                <h4 className="rpt-sub-title" style={{ marginTop: 14 }}>
                  Plant-Wise Compliance Rollup
                </h4>
                <div className="alarm-table-wrap">
                  <table className="alarm-history-table rpt-table">
                    <thead>
                      <tr>
                        <th>PLANT / FACILITY</th>
                        <th>LIVE / TOTAL TAGS</th>
                        <th>SAMPLES</th>
                        <th>BREACHES</th>
                        <th>COMPLIANCE %</th>
                        <th>STATUS</th>
                      </tr>
                    </thead>
                    <tbody>
                      {report.plantRollup.map((pr) => (
                        <tr key={pr.plant}>
                          <td>
                            <strong>{pr.plant}</strong>
                          </td>
                          <td>
                            {pr.liveTags} / {pr.totalTags}
                          </td>
                          <td>{pr.sampleCount.toLocaleString()}</td>
                          <td>{pr.breaches}</td>
                          <td>{pr.compliancePct !== null ? `${pr.compliancePct.toFixed(2)}%` : "—"}</td>
                          <td>
                            <span className={`rpt-status-pill ${statusClass(pr.status)}`}>{pr.status}</span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </section>

          {/* Section 5: SVG Trend Charts */}
          <section className="rpt-section">
            <h3 className="rpt-sec-title">5. Process Trend Charts (with High Limit Reference)</h3>
            <div className="rpt-charts-grid">
              {report.sensors.map((s) => (
                <SensorTrendSvg key={s.tag} sensor={s} period={report.meta.period} />
              ))}
              {report.sensors.every((s) => s.sampleCount === 0) && (
                <p className="rpt-empty-note">No bucketed telemetry available to render trend charts for this period.</p>
              )}
            </div>
          </section>

          {/* Section 6: Alarms */}
          <section className="rpt-section">
            <h3 className="rpt-sec-title">
              6. Alarm &amp; Excursion Log (Total: {report.alarms.total} · Critical: {report.alarms.critical} · High:{" "}
              {report.alarms.high} · Advisory: {report.alarms.advisory})
            </h3>
            {report.alarms.items.length > 0 ? (
              <div className="alarm-table-wrap">
                <table className="alarm-history-table rpt-table">
                  <thead>
                    <tr>
                      <th>SEVERITY</th>
                      <th>DATE &amp; TIME</th>
                      <th>TAG</th>
                      <th>EVENT MESSAGE</th>
                      <th>AREA</th>
                      <th>VALUE</th>
                      <th>STATE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.alarms.items.map((a) => (
                      <tr key={a.id}>
                        <td>
                          <span className={`severity-badge ${a.level.toLowerCase()}`}>
                            <i />
                            {a.level}
                          </span>
                        </td>
                        <td>
                          <time>{a.createdAt}</time>
                        </td>
                        <td>
                          <strong className="directory-tag">{a.tag}</strong>
                        </td>
                        <td>{a.message}</td>
                        <td>{a.area}</td>
                        <td>{a.value}</td>
                        <td>{a.state}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="rpt-empty-note">No alarm events were logged within the selected report period.</p>
            )}
          </section>

          {/* Section 7: Calibration Snapshot + Sign-Off */}
          <section className="rpt-section">
            <h3 className="rpt-sec-title">7. Master Instrument &amp; Calibration Snapshot &amp; Sign-Off</h3>
            <p className="rpt-summary-text">
              <strong>Total Registered Tags:</strong> {report.registerSummary.totalTags} ·{" "}
              <strong>Live (MQTT):</strong> {report.registerSummary.liveCount} ·{" "}
              <strong>Offline:</strong> {report.registerSummary.offlineCount} ·{" "}
              <strong>Calibration Valid:</strong> {report.registerSummary.calibrationValidCount} ·{" "}
              <strong>Calibration Due:</strong> {report.registerSummary.calibrationDueCount}
            </p>
            <div className="alarm-table-wrap">
              <table className="alarm-history-table rpt-table">
                <thead>
                  <tr>
                    <th>TAG</th>
                    <th>PARAMETER</th>
                    <th>PLANT / AREA</th>
                    <th>REGISTER</th>
                    <th>H / HH LIMIT</th>
                    <th>SOURCE</th>
                    <th>CALIBRATION</th>
                  </tr>
                </thead>
                <tbody>
                  {snapshotInstruments.map((ins) => (
                    <tr key={ins.tag}>
                      <td>
                        <strong className="directory-tag">{ins.tag}</strong>
                      </td>
                      <td>{ins.param}</td>
                      <td>
                        {ins.plant} · {ins.area}
                      </td>
                      <td>{ins.register}</td>
                      <td>
                        {formatNum(ins.limitHigh, 1)} / {formatNum(ins.limitHighHigh, 1)}
                      </td>
                      <td>{ins.status}</td>
                      <td>
                        <span
                          className={`calibration-state ${
                            ins.calibration.toLowerCase().includes("due") ? "due" : ""
                          }`}
                        >
                          {ins.calibration}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="rpt-signoff-grid">
              <div>
                <header>Prepared By: Shift Supervisor</header>
                <div className="rpt-sig-body">
                  <div className="rpt-sig-line" />
                  <strong>{report.meta.operatorName}</strong>
                  <small>Employee ID: {report.meta.operatorEmployeeId}</small>
                </div>
              </div>
              <div>
                <header>Reviewed By: Senior Environmental Engineer</header>
                <div className="rpt-sig-body">
                  <div className="rpt-sig-line" />
                  <strong>Senior Environmental Engineer</strong>
                  <small>Central Monitoring &amp; Environment</small>
                </div>
              </div>
              <div>
                <header>Date / Signature &amp; Seal</header>
                <div className="rpt-sig-body">
                  <div className="rpt-sig-line" />
                  <strong>Date: {report.meta.generatedAt.slice(0, 10)}</strong>
                  <small>Ref: {report.meta.docRef}</small>
                </div>
              </div>
            </div>
          </section>
        </article>
      ) : null}

      {/* Optional Archive Panel (hidden during print) */}
      <section className="panel rpt-archive-panel no-print">
        <div className="panel-head">
          <div>
            <h2>Archived formal reports</h2>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="export-button" onClick={() => handleSaveArchive("docx")} disabled={archiving}>
              Archive DOCX
            </button>
            <button className="export-button" onClick={loadArchive}>
              Refresh
            </button>
          </div>
        </div>
        {archive.length > 0 ? (
          <div className="alarm-table-wrap">
            <table className="alarm-history-table rpt-table">
              <thead>
                <tr>
                  <th>FILENAME</th>
                  <th>FORMAT</th>
                  <th>SIZE</th>
                  <th>SAVED AT</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {archive.map((f) => (
                  <tr key={f.filename}>
                    <td>
                      <code>{f.filename}</code>
                    </td>
                    <td>{f.format.toUpperCase()}</td>
                    <td>{formatBytes(f.sizeBytes)}</td>
                    <td>{f.createdAt}</td>
                    <td>
                      <a
                        className="row-ack"
                        style={{ display: "inline-flex", alignItems: "center", textDecoration: "none" }}
                        href={`/api/reports/archive/${encodeURIComponent(f.filename)}`}
                      >
                        <Icon name="file" size={12} />&nbsp;Download
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="rpt-empty-note" style={{ padding: "14px 18px" }}>
            No archived reports saved yet. Use “Archive PDF” or “Archive DOCX” to store a copy in{" "}
            <code>fact-monitoring-app/reports/</code>.
          </p>
        )}
      </section>
    </div>
  );
}

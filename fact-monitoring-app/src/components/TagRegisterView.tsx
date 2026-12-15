import { useState } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import type { TagRecord } from "@/types";

export function TagRegisterView({
  tags,
  onOpen,
  onTagCreated,
}: {
  tags: TagRecord[];
  onOpen: (tag: TagRecord) => void;
  onTagCreated: () => void;
}) {
  const [filter, setFilter] = useState("");
  const [plantFilter, setPlantFilter] = useState("All plants");
  const [showAdd, setShowAdd] = useState(false);
  const [error, setError] = useState("");
  const [form, setForm] = useState({
    tag: "",
    param: "Gas analyzer",
    plant: "Ammonia Plant",
    area: "ETP Outlet 1",
    unit: "ppm",
    limit_high: "25",
    baseline_value: "12.5",
  });

  const plants = [...new Set(tags.map((item) => item.plant))];
  const visible = tags.filter(
    (item) =>
      (plantFilter === "All plants" || item.plant === plantFilter) &&
      `${item.tag} ${item.param} ${item.area}`.toLowerCase().includes(filter.toLowerCase())
  );

  const dueCount = tags.filter((t) => t.calibration.includes("due")).length;
  const liveCount = tags.filter((t) => t.isHardwareLive).length;
  const minReg = tags.length ? Math.min(...tags.map((t) => t.register)) : 40001;
  const maxReg = tags.length ? Math.max(...tags.map((t) => t.register)) : 40131;

  const submitTag = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await api.createTag({
        tag: form.tag,
        param: form.param,
        plant: form.plant,
        area: form.area,
        unit: form.unit,
        limit_high: Number(form.limit_high),
        baseline_value: Number(form.baseline_value),
      });
      setShowAdd(false);
      setForm({ ...form, tag: "" });
      onTagCreated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create tag");
    }
  };

  return (
    <div className="register-view">
      <section className="register-summary">
        <article className="panel">
          <span>REGISTERED TAGS</span>
          <strong>{tags.length}</strong>
          <small>Across 24 process screens</small>
        </article>
        <article className="panel">
          <span>MODBUS MAP</span>
          <strong>
            {minReg}–{maxReg}
          </strong>
          <small>{tags.length} mapped holding registers</small>
        </article>
        <article className="panel">
          <span>CALIBRATION</span>
          <strong className="amber-text">{dueCount} due</strong>
          <small>{tags.length - dueCount} certificates valid</small>
        </article>
        <article className="panel">
          <span>HARDWARE SOURCES</span>
          <strong>{liveCount}</strong>
          <small>UNO R4 live channels</small>
        </article>
      </section>

      {showAdd && (
        <section className="panel" style={{ padding: "16px 19px", marginBottom: "10px" }}>
          <form onSubmit={submitTag}>
            <div className="register-toolbar" style={{ padding: "0 0 12px", minHeight: "auto" }}>
              <div>
                <span>NEW INSTRUMENT</span>
                <h2>Register monitoring tag</h2>
              </div>
              <div className="register-actions">
                <button type="button" onClick={() => setShowAdd(false)}>
                  Cancel
                </button>
                <button type="submit" className="primary">
                  Save tag
                </button>
              </div>
            </div>
            {error && <p style={{ color: "var(--red)", fontSize: "12px" }}>{error}</p>}
            <div className="form-grid" style={{ paddingLeft: 0, marginTop: "12px" }}>
              <label>
                <span>Tag code</span>
                <input
                  required
                  placeholder="e.g. AT2610"
                  value={form.tag}
                  onChange={(e) => setForm({ ...form, tag: e.target.value })}
                />
              </label>
              <label>
                <span>Parameter</span>
                <input
                  required
                  value={form.param}
                  onChange={(e) => setForm({ ...form, param: e.target.value })}
                />
              </label>
              <label>
                <span>Plant</span>
                <input
                  required
                  value={form.plant}
                  onChange={(e) => setForm({ ...form, plant: e.target.value })}
                />
              </label>
              <label>
                <span>Area / section</span>
                <input
                  required
                  value={form.area}
                  onChange={(e) => setForm({ ...form, area: e.target.value })}
                />
              </label>
              <label>
                <span>Unit</span>
                <input
                  required
                  value={form.unit}
                  onChange={(e) => setForm({ ...form, unit: e.target.value })}
                />
              </label>
              <label>
                <span>High alarm limit</span>
                <input
                  required
                  type="number"
                  step="any"
                  value={form.limit_high}
                  onChange={(e) => setForm({ ...form, limit_high: e.target.value })}
                />
              </label>
            </div>
          </form>
        </section>
      )}

      <section className="panel master-register">
        <div className="register-toolbar">
          <div>
            <span>MASTER INSTRUMENT INDEX</span>
            <h2>Tag register & calibration audit</h2>
          </div>
          <div className="register-actions">
            <label>
              <Icon name="search" size={15} />
              <input
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder="Search tag or parameter"
              />
            </label>
            <select value={plantFilter} onChange={(e) => setPlantFilter(e.target.value)}>
              <option>All plants</option>
              {plants.map((plant) => (
                <option key={plant}>{plant}</option>
              ))}
            </select>
            <a
              href="/api/tags/export"
              style={{
                height: "30px",
                border: "1px solid var(--line)",
                borderRadius: "4px",
                background: "#0d1d27",
                color: "#a9bcc3",
                padding: "0 9px",
                fontSize: "12px",
                display: "inline-flex",
                alignItems: "center",
                textDecoration: "none",
              }}
            >
              Export register
            </a>
            <button className="primary" onClick={() => setShowAdd(!showAdd)}>
              Add new tag
            </button>
          </div>
        </div>

        <div className="register-info-bar">
          <span>
            <b>{visible.length}</b> instruments displayed
          </span>
          <span>Modbus TCP · 2 registers per IEEE-754 value · Big-endian</span>
        </div>

        <div className="master-register-wrap">
          <table className="master-register-table">
            <thead>
              <tr>
                <th>#</th>
                <th>TAG</th>
                <th>PLANT / SECTION</th>
                <th>PARAMETER</th>
                <th>MODBUS REG.</th>
                <th>ENG. RANGE</th>
                <th>HIGH / HIGH-HIGH</th>
                <th>LIVE VALUE</th>
                <th>CALIBRATION</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {visible.map((item) => (
                <tr key={item.tag} onClick={() => onOpen(item)}>
                  <td>{String(item.id).padStart(2, "0")}</td>
                  <td>
                    <strong className="directory-tag">{item.tag}</strong>
                    {item.isHardwareLive && (
                      <small className="hardware-chip">
                        UNO R4 · B{item.board ?? 1} {item.pin || ""}
                      </small>
                    )}
                  </td>
                  <td>
                    <strong>{item.plant}</strong>
                    <small>{item.area}</small>
                  </td>
                  <td>{item.param}</td>
                  <td>
                    <code>{item.register}</code>
                  </td>
                  <td>
                    {item.lrv ?? 0} – {item.urv ?? (item.highHigh * 1.5).toFixed(item.unit === "pH" ? 1 : 0)} {item.unit}
                  </td>
                  <td>
                    <span className="threshold-h">{item.limit}</span> /{" "}
                    <span className="threshold-hh">{item.highHigh}</span>
                  </td>
                  <td>
                    <strong className={item.online ? "live-register-value" : "stale"}>
                      {item.online ? `${item.value.toLocaleString()} ${item.unit}` : "No signal"}
                    </strong>
                  </td>
                  <td>
                    <span
                      className={`calibration-state ${item.calibration.includes("due") ? "due" : ""}`}
                    >
                      {item.calibration}
                    </span>
                  </td>
                  <td>
                    <Icon name="chevron" size={14} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

import { useEffect, useState } from "react";
import { api } from "@/api";
import { Icon, type IconName } from "@/components/Icon";
import type { NotificationRecipient, SystemConfig, TagRecord } from "@/types";

function Toggle({ enabled, onChange }: { enabled: boolean; onChange: () => void }) {
  return (
    <button
      type="button"
      className={`config-toggle ${enabled ? "enabled" : ""}`}
      onClick={onChange}
      aria-pressed={enabled}
    >
      <i />
    </button>
  );
}

interface SensorDraft {
  id: number | null;
  tag: string;
  param: string;
  plant: string;
  area: string;
  unit: string;
  lrv: string;
  urv: string;
  limit_low: string;
  limit_high: string;
  limit_high_high: string;
  board: string;
  pin: string;
  register: string;
  calibration: string;
  is_hardware_live: boolean;
  channel_key: string;
}

const emptyDraft = (): SensorDraft => ({
  id: null,
  tag: "",
  param: "Gas analyzer",
  plant: "Ammonia Plant",
  area: "ETP Outlet 1",
  unit: "ppm",
  lrv: "0",
  urv: "100",
  limit_low: "",
  limit_high: "25",
  limit_high_high: "30.5",
  board: "1",
  pin: "A0",
  register: "",
  calibration: "Valid",
  is_hardware_live: false,
  channel_key: "",
});

const draftFromTag = (t: TagRecord): SensorDraft => ({
  id: t.id,
  tag: t.tag,
  param: t.param,
  plant: t.plant,
  area: t.area,
  unit: t.unit,
  lrv: String(t.lrv ?? 0),
  urv: String(t.urv ?? 100),
  limit_low: t.limitLow !== null && t.limitLow !== undefined ? String(t.limitLow) : "",
  limit_high: String(t.limit),
  limit_high_high: String(t.highHigh),
  board: String(t.board ?? 1),
  pin: t.pin || "A0",
  register: String(t.register),
  calibration: t.calibration,
  is_hardware_live: t.isHardwareLive,
  channel_key: t.channelKey || (t.isHardwareLive ? t.tag : ""),
});

export function ConfigurationView({
  tags = [],
  initialTagToEdit,
  onTagsChanged,
  onConfigSaved,
}: {
  tags?: TagRecord[];
  initialTagToEdit?: TagRecord | null;
  onTagsChanged?: () => void;
  onConfigSaved?: (cfg: SystemConfig) => void;
}) {
  const [section, setSection] = useState(initialTagToEdit ? "Sensors & Limits" : "General");
  const [saved, setSaved] = useState(false);
  const [cfg, setCfg] = useState<SystemConfig | null>(null);

  const [sensorSearch, setSensorSearch] = useState("");
  const [sensorFilter, setSensorFilter] = useState("All");
  const [draft, setDraft] = useState<SensorDraft | null>(
    initialTagToEdit ? draftFromTag(initialTagToEdit) : null
  );
  const [sensorMsg, setSensorMsg] = useState("");
  const [sensorErr, setSensorErr] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.getConfig().then(setCfg).catch(() => {});
  }, []);

  useEffect(() => {
    if (initialTagToEdit) {
      setSection("Sensors & Limits");
      setDraft(draftFromTag(initialTagToEdit));
      setSensorErr("");
      setSensorMsg("");
    }
  }, [initialTagToEdit]);

  if (!cfg) {
    return (
      <div className="panel" style={{ padding: "24px" }}>
        Loading configuration...
      </div>
    );
  }

  const toggle = (key: keyof SystemConfig["toggles"]) =>
    setCfg({ ...cfg, toggles: { ...cfg.toggles, [key]: !cfg.toggles[key] } });

  const save = async () => {
    const updated = await api.saveConfig(cfg);
    setCfg(updated);
    onConfigSaved?.(updated);
    setSaved(true);
    window.setTimeout(() => setSaved(false), 2200);
  };

  const discard = () => {
    api.getConfig().then(setCfg).catch(() => {});
  };

  const updateRecipient = (index: number, patch: Partial<NotificationRecipient>) => {
    const list = [...(cfg.recipients ?? [])];
    list[index] = { ...list[index], ...patch };
    setCfg({ ...cfg, recipients: list });
  };

  const addRecipient = () => {
    const list = [...(cfg.recipients ?? [])];
    list.push({
      initials: "OP",
      name: "Control Room Operator",
      detail: "Official email · High and critical",
      tier: "Backup",
    });
    setCfg({ ...cfg, recipients: list });
  };

  const removeRecipient = (index: number) => {
    const list = [...(cfg.recipients ?? [])];
    list.splice(index, 1);
    setCfg({ ...cfg, recipients: list });
  };

  const filteredSensors = tags.filter((t) => {
    if (sensorFilter === "Live MQTT" && !t.isHardwareLive) return false;
    if (sensorFilter === "Offline" && t.online) return false;
    const q = sensorSearch.trim().toLowerCase();
    if (!q) return true;
    return `${t.tag} ${t.param} ${t.plant} ${t.area}`.toLowerCase().includes(q);
  });

  const saveSensor = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft) return;
    setSensorErr("");
    setSensorMsg("");
    setBusy(true);
    try {
      const limitHigh = Number(draft.limit_high);
      const limitHH = Number(draft.limit_high_high || (limitHigh * 1.22).toFixed(1));
      const lrvVal = Number(draft.lrv || 0);
      const urvVal = Number(draft.urv || 100);
      const limitLow = draft.limit_low.trim() !== "" ? Number(draft.limit_low) : null;
      const boardVal = Number(draft.board || 1);
      if (
        Number.isNaN(limitHigh) ||
        Number.isNaN(limitHH) ||
        Number.isNaN(lrvVal) ||
        Number.isNaN(urvVal) ||
        (limitLow !== null && Number.isNaN(limitLow))
      ) {
        throw new Error("Range and alarm limits must be valid numbers.");
      }

      const payload = {
        tag: draft.tag,
        param: draft.param,
        plant: draft.plant,
        area: draft.area,
        unit: draft.unit,
        lrv: lrvVal,
        urv: urvVal,
        limit_low: limitLow,
        limit_high: limitHigh,
        limit_high_high: limitHH,
        board: boardVal,
        pin: draft.is_hardware_live ? draft.pin : null,
        register: draft.register ? Number(draft.register) : undefined,
        calibration: draft.calibration,
        is_hardware_live: draft.is_hardware_live,
        channel_key: draft.is_hardware_live ? draft.channel_key || draft.tag : null,
      };

      if (draft.id === null) {
        await api.createTag(payload);
        setSensorMsg(`Added sensor ${draft.tag.toUpperCase()} & synced via MQTT`);
      } else {
        await api.updateTag(draft.id, payload);
        setSensorMsg(`Updated ${draft.tag.toUpperCase()} & published retained MQTT config`);
      }
      setDraft(null);
      onTagsChanged?.();
      window.setTimeout(() => setSensorMsg(""), 2500);
    } catch (err) {
      setSensorErr(err instanceof Error ? err.message : "Failed to save sensor");
    } finally {
      setBusy(false);
    }
  };

  const removeSensor = async (id: number, tagName: string) => {
    setSensorErr("");
    setBusy(true);
    try {
      await api.deleteTag(id);
      if (draft?.id === id) setDraft(null);
      setSensorMsg(`Deleted sensor ${tagName}`);
      onTagsChanged?.();
      window.setTimeout(() => setSensorMsg(""), 2500);
    } catch (err) {
      setSensorErr(err instanceof Error ? err.message : "Failed to delete sensor");
    } finally {
      setBusy(false);
    }
  };

  const menu: { name: string; icon: IconName; desc: string }[] = [
    { name: "General", icon: "settings", desc: "System identity and scan" },
    { name: "Sensors & Limits", icon: "layers", desc: "Edit tags, thresholds & MQTT" },
    { name: "Communication", icon: "radio", desc: "MQTT and Modbus TCP" },
    { name: "Historian", icon: "database", desc: "Storage and retention" },
    { name: "Notifications", icon: "bell", desc: "SMS and email dispatch" },
  ];

  const sectionSubtitle =
    section === "General"
      ? "Central monitoring station"
      : section === "Sensors & Limits"
      ? "Sensor thresholds & channel mapping"
      : section === "Communication"
      ? "Industrial communications"
      : section === "Historian"
      ? "Data historian"
      : "Alarm notifications";

  const sectionDesc =
    section === "General"
      ? "Set the station identity, system clock, and data scan behavior."
      : section === "Sensors & Limits"
      ? "Manually edit high/high-high alarm limits, parameters, units, Modbus registers, and live MQTT channels."
      : section === "Communication"
      ? "Configure MQTT broker, topic, and acquisition parameters."
      : section === "Historian"
      ? "Control automatic data capture, storage, and retention."
      : "Configure official alarm dispatch channels and escalation rules.";

  return (
    <div className="configuration-layout">
      <aside className="panel config-menu">
        <div>
          <span>SYSTEM SETTINGS</span>
          <h2>Configuration</h2>
        </div>
        <nav>
          {menu.map((item) => (
            <button
              key={item.name}
              className={section === item.name ? "active" : ""}
              onClick={() => setSection(item.name)}
            >
              <Icon name={item.icon} />
              <span>
                <strong>{item.name}</strong>
                <small>{item.desc}</small>
              </span>
              <Icon name="chevron" size={13} />
            </button>
          ))}
        </nav>
        <div className="config-health">
          <i />
          <span>
            <strong>Configuration valid</strong>
            <small>Last saved {cfg.lastSaved}</small>
          </span>
        </div>
      </aside>

      <section className="config-workspace">
        <article className="panel config-panel">
          <div className="config-panel-head">
            <div>
              <span>{section.toUpperCase()} SETTINGS</span>
              <h2>{sectionSubtitle}</h2>
              <p>{sectionDesc}</p>
            </div>
            <span className="config-version">CFG v4.2</span>
          </div>

          {section === "General" && (
            <div className="config-form">
              <div className="form-section">
                <div className="form-section-title">
                  <span>01</span>
                  <div>
                    <h3>Station identity</h3>
                    <p>Used in reports, alarms, and historian records.</p>
                  </div>
                </div>
                <div className="form-grid">
                  <label>
                    <span>Station name</span>
                    <input
                      value={cfg.stationName}
                      onChange={(e) => setCfg({ ...cfg, stationName: e.target.value })}
                    />
                  </label>
                  <label>
                    <span>Site code</span>
                    <input
                      value={cfg.siteCode}
                      onChange={(e) => setCfg({ ...cfg, siteCode: e.target.value })}
                    />
                  </label>
                  <label>
                    <span>Dashboard path</span>
                    <input
                      value={cfg.dashboardPath}
                      onChange={(e) => setCfg({ ...cfg, dashboardPath: e.target.value })}
                    />
                  </label>
                  <label>
                    <span>Time zone</span>
                    <select
                      value={cfg.timezone}
                      onChange={(e) => setCfg({ ...cfg, timezone: e.target.value })}
                    >
                      <option value="Asia/Kolkata · IST (UTC+05:30)">
                        Asia/Kolkata · IST (UTC+05:30)
                      </option>
                      <option value="UTC">UTC</option>
                    </select>
                  </label>
                </div>
              </div>
              <div className="form-section">
                <div className="form-section-title">
                  <span>02</span>
                  <div>
                    <h3>Acquisition cycle</h3>
                    <p>Controls how often all connected channels are evaluated.</p>
                  </div>
                </div>
                <div className="form-grid">
                  <label>
                    <span>Scan interval</span>
                    <div className="input-unit">
                      <input
                        type="number"
                        min={1}
                        value={cfg.scanInterval}
                        onChange={(e) => setCfg({ ...cfg, scanInterval: Number(e.target.value) })}
                      />
                      <b>seconds</b>
                    </div>
                  </label>
                  <label>
                    <span>Stale data timeout</span>
                    <div className="input-unit">
                      <input
                        type="number"
                        min={5}
                        value={cfg.staleTimeout}
                        onChange={(e) => setCfg({ ...cfg, staleTimeout: Number(e.target.value) })}
                      />
                      <b>seconds</b>
                    </div>
                  </label>
                </div>
                <div className="setting-row">
                  <div>
                    <strong>Detect stale instruments</strong>
                    <small>Mark tags offline when no value arrives before timeout.</small>
                  </div>
                  <Toggle enabled={cfg.toggles.stale} onChange={() => toggle("stale")} />
                </div>
              </div>
            </div>
          )}

          {section === "Sensors & Limits" && (
            <div className="config-form" style={{ paddingTop: "14px", paddingBottom: "18px" }}>
              <div
                className="register-toolbar"
                style={{ padding: "0 0 12px", minHeight: "auto", borderBottom: "1px solid var(--line-soft)" }}
              >
                <div>
                  <span>CONFIGURE INSTRUMENTS ({filteredSensors.length})</span>
                  <h2>Edit limits, units & MQTT mapping</h2>
                </div>
                <div className="register-actions">
                  <label>
                    <Icon name="search" size={15} />
                    <input
                      value={sensorSearch}
                      onChange={(e) => setSensorSearch(e.target.value)}
                      placeholder="Search tag, plant or parameter"
                    />
                  </label>
                  <select value={sensorFilter} onChange={(e) => setSensorFilter(e.target.value)}>
                    <option>All</option>
                    <option>Live MQTT</option>
                    <option>Offline</option>
                  </select>
                  <button
                    type="button"
                    className="primary"
                    onClick={() => {
                      setSensorErr("");
                      setDraft(emptyDraft());
                    }}
                  >
                    + Add sensor
                  </button>
                </div>
              </div>

              {sensorErr && (
                <p style={{ color: "var(--red)", fontSize: "12px", margin: "10px 0 0" }}>
                  {sensorErr}
                </p>
              )}
              {sensorMsg && (
                <p style={{ color: "var(--green)", fontSize: "12px", margin: "10px 0 0" }}>
                  {sensorMsg}
                </p>
              )}

              {draft && (
                <form
                  onSubmit={saveSensor}
                  style={{
                    marginTop: "14px",
                    padding: "16px",
                    border: "1px solid #1d4b5c",
                    borderRadius: "6px",
                    background: "#0a1922",
                  }}
                >
                  <div
                    className="register-toolbar"
                    style={{ padding: "0 0 12px", minHeight: "auto", borderBottom: "1px solid var(--line-soft)" }}
                  >
                    <div>
                      <span>{draft.id === null ? "NEW SENSOR" : `EDITING SENSOR #${draft.id}`}</span>
                      <h2>{draft.id === null ? "Add sensor to register" : draft.tag}</h2>
                    </div>
                    <div className="register-actions">
                      {draft.id !== null && (
                        <button
                          type="button"
                          disabled={busy}
                          style={{ borderColor: "#6e322e", color: "#f2857c" }}
                          onClick={() => removeSensor(draft.id!, draft.tag)}
                        >
                          Delete sensor
                        </button>
                      )}
                      <button type="button" onClick={() => setDraft(null)}>
                        Cancel
                      </button>
                      <button type="submit" className="primary" disabled={busy}>
                        {busy ? "Saving..." : "Save sensor"}
                      </button>
                    </div>
                  </div>

                  <div className="form-grid" style={{ paddingLeft: 0, marginTop: "14px" }}>
                    <label>
                      <span>Tag code</span>
                      <input
                        required
                        placeholder="e.g. AT2608"
                        value={draft.tag}
                        onChange={(e) => setDraft({ ...draft, tag: e.target.value })}
                      />
                    </label>
                    <label>
                      <span>Parameter name</span>
                      <input
                        required
                        value={draft.param}
                        onChange={(e) => setDraft({ ...draft, param: e.target.value })}
                      />
                    </label>
                    <label>
                      <span>Plant</span>
                      <input
                        required
                        value={draft.plant}
                        onChange={(e) => setDraft({ ...draft, plant: e.target.value })}
                      />
                    </label>
                    <label>
                      <span>Area / section</span>
                      <input
                        required
                        value={draft.area}
                        onChange={(e) => setDraft({ ...draft, area: e.target.value })}
                      />
                    </label>
                    <label>
                      <span>Engineering unit</span>
                      <input
                        required
                        value={draft.unit}
                        onChange={(e) => setDraft({ ...draft, unit: e.target.value })}
                      />
                    </label>
                    <label>
                      <span>Modbus holding register</span>
                      <input
                        type="number"
                        placeholder="Auto"
                        value={draft.register}
                        onChange={(e) => setDraft({ ...draft, register: e.target.value })}
                      />
                    </label>
                    <label>
                      <span>Lower Range Value (LRV · 4 mA)</span>
                      <div className="input-unit">
                        <input
                          required
                          type="number"
                          step="any"
                          value={draft.lrv}
                          onChange={(e) => setDraft({ ...draft, lrv: e.target.value })}
                        />
                        <b>{draft.unit || "unit"}</b>
                      </div>
                    </label>
                    <label>
                      <span>Upper Range Value (URV · 20 mA)</span>
                      <div className="input-unit">
                        <input
                          required
                          type="number"
                          step="any"
                          value={draft.urv}
                          onChange={(e) => setDraft({ ...draft, urv: e.target.value })}
                        />
                        <b>{draft.unit || "unit"}</b>
                      </div>
                    </label>
                    <label>
                      <span>Low alarm limit (optional)</span>
                      <div className="input-unit">
                        <input
                          type="number"
                          step="any"
                          placeholder="None"
                          value={draft.limit_low}
                          onChange={(e) => setDraft({ ...draft, limit_low: e.target.value })}
                        />
                        <b>{draft.unit || "unit"}</b>
                      </div>
                    </label>
                    <label>
                      <span>High alarm limit</span>
                      <div className="input-unit">
                        <input
                          required
                          type="number"
                          step="any"
                          value={draft.limit_high}
                          onChange={(e) => setDraft({ ...draft, limit_high: e.target.value })}
                        />
                        <b>{draft.unit || "unit"}</b>
                      </div>
                    </label>
                    <label>
                      <span>High-high (Critical) limit</span>
                      <div className="input-unit">
                        <input
                          required
                          type="number"
                          step="any"
                          value={draft.limit_high_high}
                          onChange={(e) => setDraft({ ...draft, limit_high_high: e.target.value })}
                        />
                        <b>{draft.unit || "unit"}</b>
                      </div>
                    </label>
                    <label>
                      <span>Arduino Board</span>
                      <select
                        value={draft.board}
                        onChange={(e) => setDraft({ ...draft, board: e.target.value })}
                      >
                        <option value="1">Board 1 (UNO R4 #1 · fact/uc)</option>
                        <option value="2">Board 2 (UNO R4 #2 · fact/uc2)</option>
                      </select>
                    </label>
                    <label>
                      <span>Analog Pin (A0–A5)</span>
                      <select
                        value={draft.pin}
                        onChange={(e) => setDraft({ ...draft, pin: e.target.value })}
                      >
                        {["A0", "A1", "A2", "A3", "A4", "A5"].map((p) => (
                          <option key={p} value={p}>
                            {p}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      <span>Calibration status</span>
                      <select
                        value={draft.calibration}
                        onChange={(e) => setDraft({ ...draft, calibration: e.target.value })}
                      >
                        <option value="Valid">Valid</option>
                        <option value="Calibration due">Calibration due</option>
                      </select>
                    </label>
                    <label>
                      <span>MQTT JSON channel key (when live)</span>
                      <input
                        disabled={!draft.is_hardware_live}
                        placeholder="e.g. AT2608, AT2605, AT2126, HC901G"
                        value={draft.channel_key}
                        onChange={(e) => setDraft({ ...draft, channel_key: e.target.value })}
                      />
                    </label>
                  </div>

                  <div className="setting-row" style={{ marginLeft: 0, marginTop: "14px" }}>
                    <div>
                      <strong>Active MQTT live sensor</strong>
                      <small>
                        Enable to read live values from MQTT/historian; disable to keep sensor offline.
                      </small>
                    </div>
                    <Toggle
                      enabled={draft.is_hardware_live}
                      onChange={() =>
                        setDraft({
                          ...draft,
                          is_hardware_live: !draft.is_hardware_live,
                          channel_key:
                            !draft.is_hardware_live && !draft.channel_key
                              ? draft.tag
                              : draft.channel_key,
                        })
                      }
                    />
                  </div>
                </form>
              )}

              <div className="master-register-wrap" style={{ marginTop: "14px", maxHeight: "410px" }}>
                <table className="master-register-table" style={{ minWidth: "820px" }}>
                  <thead>
                    <tr>
                      <th>TAG</th>
                      <th>PARAMETER / PLANT</th>
                      <th>BOARD / PIN</th>
                      <th>RANGE (LRV–URV)</th>
                      <th>LOW / HIGH / HH</th>
                      <th>STATUS</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredSensors.map((item) => (
                      <tr
                        key={item.id}
                        style={{
                          background: draft?.id === item.id ? "#0e2b3a" : undefined,
                        }}
                      >
                        <td>
                          <strong className="directory-tag">{item.tag}</strong>
                          {item.isHardwareLive && <small className="hardware-chip">MQTT LIVE</small>}
                        </td>
                        <td>
                          <strong>{item.param}</strong>
                          <small>
                            {item.plant} · {item.area}
                          </small>
                        </td>
                        <td>
                          {item.isHardwareLive ? (
                            <code>
                              B{item.board ?? 1} · {item.pin || "—"}
                            </code>
                          ) : (
                            <span>—</span>
                          )}
                        </td>
                        <td>
                          {item.lrv ?? 0} – {item.urv ?? 100} {item.unit}
                        </td>
                        <td>
                          <span>{item.limitLow ?? "—"}</span> /{" "}
                          <span className="threshold-h">{item.limit}</span> /{" "}
                          <span className="threshold-hh">{item.highHigh}</span>
                        </td>
                        <td>
                          <span className={`connection-state ${item.online ? "online" : "offline"}`}>
                            <i />
                            {item.online ? "Online" : "Offline"}
                          </span>
                        </td>
                        <td>
                          <button
                            type="button"
                            className="row-ack"
                            onClick={() => {
                              setSensorErr("");
                              setDraft(draftFromTag(item));
                            }}
                          >
                            Edit
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {section === "Communication" && (
            <div className="config-form">
              <div className="form-section">
                <div className="form-section-title">
                  <span>01</span>
                  <div>
                    <h3>MQTT broker</h3>
                    <p>Eclipse Mosquitto connection for UNO R4 instrument data.</p>
                  </div>
                </div>
                <div className="form-grid">
                  <label>
                    <span>Broker address</span>
                    <input
                      value={cfg.brokerAddress}
                      onChange={(e) => setCfg({ ...cfg, brokerAddress: e.target.value })}
                    />
                  </label>
                  <label>
                    <span>Port</span>
                    <input
                      type="number"
                      value={cfg.brokerPort}
                      onChange={(e) => setCfg({ ...cfg, brokerPort: Number(e.target.value) })}
                    />
                  </label>
                  <label>
                    <span>Primary MQTT topic</span>
                    <input
                      value={cfg.mqttTopic ?? "fact/uc/tcp/registers"}
                      onChange={(e) => setCfg({ ...cfg, mqttTopic: e.target.value })}
                    />
                  </label>
                  <label>
                    <span>Client ID</span>
                    <input
                      value={cfg.clientId}
                      onChange={(e) => setCfg({ ...cfg, clientId: e.target.value })}
                    />
                  </label>
                  <label>
                    <span>Keepalive</span>
                    <div className="input-unit">
                      <input
                        type="number"
                        value={cfg.keepalive}
                        onChange={(e) => setCfg({ ...cfg, keepalive: Number(e.target.value) })}
                      />
                      <b>seconds</b>
                    </div>
                  </label>
                </div>
                <div className="setting-row">
                  <div>
                    <strong>Automatic connection</strong>
                    <small>Reconnect to the broker whenever the service starts.</small>
                  </div>
                  <Toggle
                    enabled={cfg.toggles.autoConnect}
                    onChange={() => toggle("autoConnect")}
                  />
                </div>
                <div className="setting-row">
                  <div>
                    <strong>TLS encryption</strong>
                    <small>Require encrypted broker communication.</small>
                  </div>
                  <Toggle enabled={cfg.toggles.tls} onChange={() => toggle("tls")} />
                </div>
              </div>
              <div className="form-section compact">
                <div className="form-section-title">
                  <span>02</span>
                  <div>
                    <h3>Topics & protocol</h3>
                  </div>
                </div>
                <div className="topic-list">
                  <code>{cfg.mqttTopic ?? "fact/uc/tcp/registers"}</code>
                  <code>fact/uc/tcp/status</code>
                  <code>fact/uc/iot/#</code>
                  <span>MQTT 3.1.1 · QoS 1</span>
                </div>
              </div>
            </div>
          )}

          {section === "Historian" && (
            <div className="config-form">
              <div className="form-section">
                <div className="form-section-title">
                  <span>01</span>
                  <div>
                    <h3>Storage policy</h3>
                    <p>Time-series capture in Supabase & local SQLite backup.</p>
                  </div>
                </div>
                <div className="setting-row">
                  <div>
                    <strong>Automatic historian writes</strong>
                    <small>Store a complete channel snapshot every write interval.</small>
                  </div>
                  <Toggle enabled={cfg.toggles.autoLog} onChange={() => toggle("autoLog")} />
                </div>
                <div className="form-grid">
                  <label>
                    <span>Storage target</span>
                    <input
                      value={cfg.storageFile}
                      onChange={(e) => setCfg({ ...cfg, storageFile: e.target.value })}
                    />
                  </label>
                  <label>
                    <span>Retention period</span>
                    <select
                      value={String(cfg.retentionDays)}
                      onChange={(e) => setCfg({ ...cfg, retentionDays: Number(e.target.value) })}
                    >
                      <option value="365">365 days</option>
                      <option value="180">180 days</option>
                    </select>
                  </label>
                  <label>
                    <span>Write interval</span>
                    <div className="input-unit">
                      <input
                        type="number"
                        value={cfg.writeInterval}
                        onChange={(e) => setCfg({ ...cfg, writeInterval: Number(e.target.value) })}
                      />
                      <b>seconds</b>
                    </div>
                  </label>
                  <label>
                    <span>Maximum disk usage</span>
                    <div className="input-unit">
                      <input
                        type="number"
                        value={cfg.maxDiskGb}
                        onChange={(e) => setCfg({ ...cfg, maxDiskGb: Number(e.target.value) })}
                      />
                      <b>GB</b>
                    </div>
                  </label>
                </div>
              </div>
              <div className="historian-capacity">
                <div>
                  <span>STORAGE UTILIZATION</span>
                  <strong>
                    6.8 GB <small>of {cfg.maxDiskGb} GB</small>
                  </strong>
                </div>
                <div className="capacity-bar">
                  <i />
                </div>
                <em>34% used · approximately 243 days remaining</em>
              </div>
            </div>
          )}

          {section === "Notifications" && (
            <div className="config-form">
              <div className="form-section">
                <div className="form-section-title">
                  <span>01</span>
                  <div>
                    <h3>Dispatch channels</h3>
                    <p>Notify responsible officials when alarm limits are breached.</p>
                  </div>
                </div>
                <div className="setting-row">
                  <div>
                    <strong>GSM SMS notifications</strong>
                    <small>Dispatch concise critical and high alarm messages.</small>
                  </div>
                  <Toggle enabled={cfg.toggles.sms} onChange={() => toggle("sms")} />
                </div>
                <div className="setting-row">
                  <div>
                    <strong>Official email notifications</strong>
                    <small>Send full alarm detail and process context by email.</small>
                  </div>
                  <Toggle enabled={cfg.toggles.email} onChange={() => toggle("email")} />
                </div>
              </div>
              <div className="form-section">
                <div className="form-section-title" style={{ justifyContent: "space-between" }}>
                  <div style={{ display: "flex", gap: "11px", alignItems: "flex-start" }}>
                    <span
                      style={{
                        width: "23px",
                        height: "23px",
                        display: "grid",
                        placeItems: "center",
                        borderRadius: "4px",
                        background: "#083d51",
                        color: "#49c5ee",
                        font: '600 11px "IBM Plex Sans"',
                      }}
                    >
                      02
                    </span>
                    <div>
                      <h3>Escalation recipients</h3>
                    </div>
                  </div>
                  <button
                    type="button"
                    className="row-ack"
                    onClick={addRecipient}
                    style={{ marginLeft: "auto" }}
                  >
                    + Add recipient
                  </button>
                </div>
                <div className="recipient-list">
                  {(cfg.recipients ?? []).map((rec, idx) => (
                    <div
                      key={idx}
                      style={{
                        gridTemplateColumns: "46px 1fr 1fr 90px 64px",
                        gap: "8px",
                        padding: "8px 0",
                      }}
                    >
                      <input
                        value={rec.initials}
                        maxLength={3}
                        onChange={(e) => updateRecipient(idx, { initials: e.target.value.toUpperCase() })}
                        style={{
                          height: "30px",
                          textAlign: "center",
                          border: "1px solid var(--line)",
                          borderRadius: "4px",
                          background: "#091721",
                          color: "#d9f5ff",
                          fontSize: "12px",
                        }}
                      />
                      <input
                        value={rec.name}
                        onChange={(e) => updateRecipient(idx, { name: e.target.value })}
                        placeholder="Recipient role / name"
                        style={{
                          height: "30px",
                          padding: "0 8px",
                          border: "1px solid var(--line)",
                          borderRadius: "4px",
                          background: "#091721",
                          color: "#b8c9ce",
                          fontSize: "12px",
                        }}
                      />
                      <input
                        value={rec.detail}
                        onChange={(e) => updateRecipient(idx, { detail: e.target.value })}
                        placeholder="Dispatch channel & severity"
                        style={{
                          height: "30px",
                          padding: "0 8px",
                          border: "1px solid var(--line)",
                          borderRadius: "4px",
                          background: "#091721",
                          color: "#b8c9ce",
                          fontSize: "12px",
                        }}
                      />
                      <select
                        value={rec.tier}
                        onChange={(e) => updateRecipient(idx, { tier: e.target.value })}
                        style={{
                          height: "30px",
                          padding: "0 6px",
                          border: "1px solid var(--line)",
                          borderRadius: "4px",
                          background: "#091721",
                          color: "#6cc8e8",
                          fontSize: "11px",
                        }}
                      >
                        <option value="Primary">Primary</option>
                        <option value="Secondary">Secondary</option>
                        <option value="Backup">Backup</option>
                      </select>
                      <button
                        type="button"
                        onClick={() => removeRecipient(idx)}
                        style={{
                          height: "28px",
                          border: "1px solid #5c2e2b",
                          background: "transparent",
                          color: "#eb837a",
                          borderRadius: "4px",
                          fontSize: "11px",
                          cursor: "pointer",
                        }}
                      >
                        Remove
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {section !== "Sensors & Limits" && (
            <div className="config-savebar">
              <span>
                {saved ? (
                  <>
                    <Icon name="check" size={14} /> Configuration saved successfully
                  </>
                ) : (
                  "Unsaved changes are validated before deployment."
                )}
              </span>
              <div>
                <button type="button" onClick={discard}>
                  Discard changes
                </button>
                <button type="button" className="primary" onClick={save}>
                  {saved ? "Saved" : "Save configuration"}
                </button>
              </div>
            </div>
          )}
        </article>
      </section>
    </div>
  );
}

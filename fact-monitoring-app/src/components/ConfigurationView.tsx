import { useEffect, useState } from "react";
import { api } from "@/api";
import { Icon, type IconName } from "@/components/Icon";
import type { SystemConfig } from "@/types";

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

export function ConfigurationView() {
  const [section, setSection] = useState("General");
  const [saved, setSaved] = useState(false);
  const [cfg, setCfg] = useState<SystemConfig | null>(null);

  useEffect(() => {
    api.getConfig().then(setCfg).catch(() => {});
  }, []);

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
    setSaved(true);
    window.setTimeout(() => setSaved(false), 2200);
  };

  const discard = () => {
    api.getConfig().then(setCfg).catch(() => {});
  };

  const menu: { name: string; icon: IconName; desc: string }[] = [
    { name: "General", icon: "settings", desc: "System identity and scan" },
    { name: "Communication", icon: "radio", desc: "MQTT and Modbus TCP" },
    { name: "Historian", icon: "database", desc: "Storage and retention" },
    { name: "Notifications", icon: "bell", desc: "SMS and email dispatch" },
  ];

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
              <h2>
                {section === "General"
                  ? "Central monitoring station"
                  : section === "Communication"
                  ? "Industrial communications"
                  : section === "Historian"
                  ? "Data historian"
                  : "Alarm notifications"}
              </h2>
              <p>
                {section === "General"
                  ? "Set the station identity, system clock, and data scan behavior."
                  : section === "Communication"
                  ? "Configure MQTT broker and Modbus TCP acquisition parameters."
                  : section === "Historian"
                  ? "Control automatic data capture, storage, and retention."
                  : "Configure official alarm dispatch channels and escalation rules."}
              </p>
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
                  <code>fact/uc/tcp/registers</code>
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
                <div className="form-section-title">
                  <span>02</span>
                  <div>
                    <h3>Escalation recipients</h3>
                  </div>
                </div>
                <div className="recipient-list">
                  <div>
                    <span className="avatar">GM</span>
                    <span>
                      <strong>General Manager</strong>
                      <small>SMS + official email · Critical and high</small>
                    </span>
                    <b>Primary</b>
                  </div>
                  <div>
                    <span className="avatar">SE</span>
                    <span>
                      <strong>Senior Environmental Engineer</strong>
                      <small>Official email · All alarm severity</small>
                    </span>
                    <b>Secondary</b>
                  </div>
                </div>
              </div>
            </div>
          )}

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
              <button onClick={discard}>Discard changes</button>
              <button className="primary" onClick={save}>
                {saved ? "Saved" : "Save configuration"}
              </button>
            </div>
          </div>
        </article>
      </section>
    </div>
  );
}

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, setUnauthorizedHandler } from "@/api";
import { ActiveTagsView } from "@/components/ActiveTagsView";
import { AlarmCenterView } from "@/components/AlarmCenterView";
import { ConfigurationView } from "@/components/ConfigurationView";
import { HistorianView } from "@/components/HistorianView";
import { Icon, type IconName } from "@/components/Icon";
import { LiveTrendView } from "@/components/LiveTrendView";
import { LoginView } from "@/components/LoginView";
import { PlumeMapView } from "@/components/PlumeMapView";
import { ReportsView } from "@/components/ReportsView";
import { TagDetailView } from "@/components/TagDetailView";
import { TagRegisterView } from "@/components/TagRegisterView";
import { UserManagementView } from "@/components/UserManagementView";
import { UserProfileView } from "@/components/UserProfileView";
import type {
  AuthUser,
  DashboardPayload,
  SystemConfig,
  TagRecord,
  TagTrendResponse,
  UserProfile,
} from "@/types";

const navItems: { label: string; icon: IconName }[] = [
  { label: "Overview", icon: "grid" },
  { label: "Live trends", icon: "trend" },
  { label: "Plume map", icon: "map" },
  { label: "Alarm center", icon: "bell" },
  { label: "Historian", icon: "database" },
  { label: "Reports", icon: "file" },
];

export default function App() {
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [activeNav, setActiveNav] = useState("Overview");
  const [plant, setPlant] = useState("All facilities");
  const [query, setQuery] = useState("");
  const [dashboard, setDashboard] = useState<DashboardPayload | null>(null);
  const [selectedTagName, setSelectedTagName] = useState<string>("AT2608");
  const [overviewRange, setOverviewRange] = useState<string>("8H");
  const [overviewTrend, setOverviewTrend] = useState<TagTrendResponse | null>(null);
  const [selectedAreaIndex, setSelectedAreaIndex] = useState(0);
  const [clock, setClock] = useState(new Date());
  const [expanded, setExpanded] = useState(false);
  const [detailTagName, setDetailTagName] = useState<string>("AT2608");
  const [, setProfile] = useState<UserProfile | null>(null);
  const [sysConfig, setSysConfig] = useState<SystemConfig | null>(null);
  const [configEditTag, setConfigEditTag] = useState<TagRecord | null>(null);

  const pollMs = Math.max(1, sysConfig?.scanInterval ?? 5) * 1000;

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setAuthUser(null);
      setDashboard(null);
    });
    api
      .authMe()
      .then((res) => {
        setAuthUser(res.user);
        if (res.user.role === "senior") setPlant(res.user.plantScope);
      })
      .catch(() => setAuthUser(null))
      .finally(() => setAuthChecking(false));
    const clockTimer = window.setInterval(() => setClock(new Date()), 1000);
    return () => {
      setUnauthorizedHandler(null);
      window.clearInterval(clockTimer);
    };
  }, []);

  const loadDashboard = useCallback(() => {
    if (!authUser) return;
    api
      .getDashboard()
      .then(setDashboard)
      .catch(() => {});
  }, [authUser]);

  useEffect(() => {
    if (!authUser) return;
    loadDashboard();
    api.getProfile().then(setProfile).catch(() => {});
    api.getConfig().then(setSysConfig).catch(() => {});
  }, [authUser, loadDashboard]);

  useEffect(() => {
    if (!authUser) return;
    const dashTimer = window.setInterval(loadDashboard, pollMs);
    return () => {
      window.clearInterval(dashTimer);
    };
  }, [authUser, loadDashboard, pollMs]);

  useEffect(() => {
    if (!authUser) return;
    let active = true;
    const loadTrend = () => {
      api
        .getTrends(selectedTagName, overviewRange)
        .then((res) => {
          if (active) setOverviewTrend(res);
        })
        .catch(() => {});
    };
    loadTrend();
    const timer = window.setInterval(loadTrend, pollMs);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [authUser, selectedTagName, overviewRange, pollMs]);

  const handleSignOut = async () => {
    try {
      await api.logout();
    } catch {
      // ignore
    }
    setAuthUser(null);
    setDashboard(null);
    setActiveNav("Overview");
  };

  const criticalSensors = dashboard?.criticalSensors ?? [];
  const allTags = dashboard?.tags ?? [];
  const selectedSensor: TagRecord | undefined =
    criticalSensors.find((s) => s.tag === selectedTagName) ??
    allTags.find((s) => s.tag === selectedTagName) ??
    criticalSensors[0] ??
    allTags[0];

  const selectedDetailTag: TagRecord | undefined =
    allTags.find((t) => t.tag === detailTagName) ?? allTags[0];

  const filteredSensors = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = q
      ? criticalSensors.filter((sensor) =>
          `${sensor.tag} ${sensor.param} ${sensor.area}`.toLowerCase().includes(q)
        )
      : criticalSensors;
    return expanded ? list : list.slice(0, 4);
  }, [criticalSensors, query, expanded]);

  const activeAlarmsList = useMemo(() => {
    const list = dashboard?.alarms ?? [];
    const activeOnly = list.filter((a) => a.state !== "Cleared" && a.acknowledged !== 1);
    return (activeOnly.length ? activeOnly : list).slice(0, 3);
  }, [dashboard]);

  const ackAll = async () => {
    await api.acknowledgeAllAlarms();
    loadDashboard();
  };

  const handleHeadingAction = () => {
    if (activeNav === "Alarm center") {
      window.location.href = "/api/alarms/export";
    } else if (activeNav === "Tag register" || activeNav === "Active tags") {
      window.location.href = "/api/tags/export";
    } else if (activeNav === "Historian") {
      window.location.href = "/api/historian/export";
    } else if (activeNav === "Overview") {
      setActiveNav("Reports");
    } else if (activeNav === "Reports") {
      window.print();
    } else if (activeNav === "Plume map") {
      setActiveNav("Reports");
    } else if (activeNav === "Tag detail") {
      if (selectedDetailTag) setSelectedTagName(selectedDetailTag.tag);
      setActiveNav("Live trends");
    }
  };

  const trendValues = overviewTrend?.points.length
    ? overviewTrend.points.map((p) => p.value)
    : selectedSensor
    ? [selectedSensor.value]
    : [0];
  const trendMax = Math.max((selectedSensor?.limit ?? 1) * 1.25, ...trendValues, 1);
  const trendDenom = Math.max(trendValues.length - 1, 1);
  const trendPath = trendValues
    .map((v, i) => `${38 + i * (522 / trendDenom)},${170 - (v / trendMax) * 138}`)
    .join(" ");
  const overviewLimitY = 170 - ((selectedSensor?.limit ?? 0) / trendMax) * 138;
  const avgVal = overviewTrend?.stats.average ?? selectedSensor?.value ?? 0;

  const pageTitle =
    activeNav === "Live trends"
      ? "Live process trends"
      : activeNav === "Alarm center"
      ? "Alarm center"
      : activeNav === "Historian"
      ? "Process historian"
      : activeNav === "Reports"
      ? "Formal compliance reports"
      : activeNav === "Plume map"
      ? "Affected-area dispersion map"
      : activeNav === "Active tags"
      ? "Active tags"
      : activeNav === "Tag detail"
      ? `${selectedDetailTag?.tag ?? ""} instrument summary`
      : activeNav === "Tag register"
      ? "Master tag register"
      : activeNav === "Configuration"
      ? "System configuration"
      : activeNav === "Users"
      ? "User management"
      : activeNav === "User profile"
      ? "User profile"
      : "Plant overview";

  const pageDescription =
    activeNav === "Live trends"
      ? "Inspect real-time values, limits, and historical patterns for every connected instrument."
      : activeNav === "Alarm center"
      ? "Review, filter, and acknowledge process excursions across all operating areas."
      : activeNav === "Historian"
      ? "Inspect and export archived multi-channel telemetry stored in Supabase & local historian."
      : activeNav === "Reports"
      ? "Deterministic daily, weekly, and monthly environmental compliance reports with DOCX, PDF, and print export."
      : activeNav === "Plume map"
      ? "Deterministic Gaussian plume screening model using live Open-Meteo wind (zero API keys) or drill overrides."
      : activeNav === "Active tags"
      ? "Review connectivity, latest readings, and data freshness for every configured instrument."
      : activeNav === "Tag detail" && selectedDetailTag
      ? `${selectedDetailTag.param} · ${selectedDetailTag.plant} · ${selectedDetailTag.area}`
      : activeNav === "Tag register"
      ? "Audit channel mapping, engineering ranges, alarm limits, and calibration status."
      : activeNav === "Configuration"
      ? "Manage acquisition, communications, storage, and alarm dispatch settings."
      : activeNav === "Users"
      ? "Manage Supabase-backed accounts, plant senior assignments, and Safety Department access."
      : activeNav === "User profile"
      ? "Manage your station account, password, and view active role permissions."
      : "Unified environmental and process monitoring across all production units.";

  const kpis = dashboard?.kpis;
  const operatorInitials = authUser
    ? authUser.fullName
        .split(" ")
        .map((p) => p.charAt(0))
        .join("")
        .slice(0, 2)
        .toUpperCase()
    : "UC";

  if (authChecking) {
    return (
      <div className="login-shell">
        <div className="login-card" style={{ textAlign: "center", padding: 36 }}>
          <p style={{ color: "#5f6e78", margin: 0 }}>Checking station session…</p>
        </div>
      </div>
    );
  }

  if (!authUser) {
    return (
      <LoginView
        onLoggedIn={(user) => {
          setAuthUser(user);
          setPlant(user.role === "senior" ? user.plantScope : "All facilities");
          setActiveNav("Overview");
        }}
      />
    );
  }

  const isAdmin = authUser.role === "admin";
  const canManageReceptors = authUser.role === "admin" || authUser.role === "safety";
  const lockedPlant = authUser.role === "senior" ? authUser.plantScope : null;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <img src="/fact-logo.jpg" alt="FACT — Pioneers in Progress" />
          <div>
            <strong>FACT–UC</strong>
            <small>CENTRAL MONITORING</small>
          </div>
        </div>

        <div className="site-switcher">
          <div className="site-icon">UC</div>
          <div>
            <small>OPERATING SITE</small>
            <strong>FACT Udyogamandal</strong>
          </div>
          <Icon name="chevron" size={15} />
        </div>

        <nav>
          <span className="nav-label">MONITORING</span>
          {navItems.map((item) => (
            <button
              key={item.label}
              className={activeNav === item.label ? "active" : ""}
              onClick={() => setActiveNav(item.label)}
            >
              <Icon name={item.icon} />
              <span>{item.label}</span>
              {item.label === "Alarm center" && (kpis?.activeAlarms ?? 0) > 0 && (
                <b>{kpis?.activeAlarms}</b>
              )}
            </button>
          ))}
          <span className="nav-label second">SYSTEM</span>
          <button
            onClick={() => setActiveNav("Tag register")}
            className={activeNav === "Tag register" ? "active" : ""}
          >
            <Icon name="layers" />
            <span>Tag register</span>
          </button>
          {isAdmin && (
            <>
              <button
                onClick={() => {
                  setConfigEditTag(null);
                  setActiveNav("Configuration");
                }}
                className={activeNav === "Configuration" ? "active" : ""}
              >
                <Icon name="settings" />
                <span>Configuration</span>
              </button>
              <button
                onClick={() => setActiveNav("Users")}
                className={activeNav === "Users" ? "active" : ""}
              >
                <Icon name="users" />
                <span>Users</span>
              </button>
            </>
          )}
        </nav>

        <div className="sidebar-bottom">
          <div className="network-card">
            <span className="pulse-dot" />
            <div>
              <strong>Network operational</strong>
              <small>
                {kpis ? `${kpis.onlineCount} / ${kpis.totalTags} tags online` : "Connecting..."}
              </small>
            </div>
          </div>
          <button
            className={`operator ${activeNav === "User profile" ? "active" : ""}`}
            onClick={() => setActiveNav("User profile")}
          >
            <div className="avatar">{operatorInitials}</div>
            <div>
              <strong>{authUser.fullName}</strong>
              <small>{authUser.roleLabel}</small>
            </div>
            <Icon name="chevron" size={14} />
          </button>
        </div>
      </aside>

      <main>
        <header className="topbar">
          <div className="mobile-brand">FACT–UC</div>
          <div className="breadcrumbs">
            <span>Central monitoring</span>
            <Icon name="chevron" size={13} />
            <strong>{activeNav}</strong>
          </div>
          <div className="top-actions">
            <label className="search">
              <Icon name="search" size={17} />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search tag, asset or area"
              />
            </label>
            <button
              className="icon-button"
              onClick={() => setActiveNav("Alarm center")}
              aria-label="Open alarm center"
            >
              <Icon name="bell" size={19} />
              {(kpis?.activeAlarms ?? 0) > 0 && <span />}
            </button>
            <div className="clock">
              <Icon name="clock" size={16} />
              <div>
                <strong>{clock.toLocaleTimeString("en-GB")}</strong>
                <small>
                  {clock.toLocaleDateString("en-GB", {
                    day: "2-digit",
                    month: "short",
                    year: "numeric",
                  })}
                </small>
              </div>
            </div>
          </div>
        </header>

        <div className="content">
          {authUser.mustChangePassword && activeNav !== "User profile" && (
            <div className="auth-warn-banner">
              <span>
                You are using an initial default password. Please change it in <strong>User profile</strong> to secure this account.
              </span>
              <button className="export-button" onClick={() => setActiveNav("User profile")}>
                Change password
              </button>
            </div>
          )}
          <section className="page-heading">
            <div>
              <h1>{pageTitle}</h1>
              <p>{pageDescription}</p>
            </div>
            <div className="heading-actions">
              <select
                value={plant}
                onChange={(e) => setPlant(e.target.value)}
                aria-label="Select facility"
              >
                <option>All facilities</option>
                <option>Ammonia plant</option>
                <option>Captive power plant</option>
                <option>Fertilizer plant</option>
              </select>
              <button className="report-button" onClick={handleHeadingAction}>
                {activeNav === "Alarm center"
                  ? "Download alarm report"
                  : activeNav === "Live trends"
                  ? "View historian"
                  : activeNav === "Historian"
                  ? "Export CSV"
                  : activeNav === "Reports"
                  ? "Print report"
                  : activeNav === "Plume map"
                  ? "Open reports"
                  : activeNav === "Active tags"
                  ? "Export tag status"
                  : activeNav === "Tag detail"
                  ? "Open live trend"
                  : activeNav === "Tag register"
                  ? "Export register"
                  : activeNav === "Configuration"
                  ? "System active"
                  : activeNav === "User profile"
                  ? "Operator verified"
                  : "Generate shift report"}
              </button>
            </div>
          </section>

          {activeNav === "Live trends" && selectedSensor ? (
            <LiveTrendView
              sensors={criticalSensors.length ? criticalSensors : allTags.slice(0, 12)}
              selected={selectedSensor}
              onSelect={(s) => setSelectedTagName(s.tag)}
            />
          ) : activeNav === "Alarm center" ? (
            <AlarmCenterView onAlarmChanged={loadDashboard} />
          ) : activeNav === "Historian" ? (
            <HistorianView liveTags={allTags.filter((t) => t.isHardwareLive)} />
          ) : activeNav === "Reports" ? (
            <ReportsView globalPlant={plant} lockedPlant={lockedPlant} />
          ) : activeNav === "Plume map" ? (
            <PlumeMapView canManageReceptors={canManageReceptors} />
          ) : activeNav === "Users" && isAdmin ? (
            <UserManagementView currentUser={authUser} />
          ) : activeNav === "Active tags" ? (
            <ActiveTagsView
              tags={allTags}
              lastWriteAgo={dashboard?.lastWriteSecondsAgo ?? null}
              onOpen={(tag) => {
                setDetailTagName(tag.tag);
                setActiveNav("Tag detail");
              }}
            />
          ) : activeNav === "Tag detail" && selectedDetailTag ? (
            <TagDetailView
              item={selectedDetailTag}
              onBack={() => setActiveNav("Active tags")}
              onEdit={(tag) => {
                setConfigEditTag(tag);
                setActiveNav("Configuration");
              }}
            />
          ) : activeNav === "Tag register" ? (
            <TagRegisterView
              tags={allTags}
              onOpen={(tag) => {
                setDetailTagName(tag.tag);
                setActiveNav("Tag detail");
              }}
              onTagCreated={loadDashboard}
            />
          ) : activeNav === "Configuration" && isAdmin ? (
            <ConfigurationView
              tags={allTags}
              initialTagToEdit={configEditTag}
              onTagsChanged={loadDashboard}
              onConfigSaved={setSysConfig}
            />
          ) : activeNav === "User profile" ? (
            <UserProfileView
              authUser={authUser}
              onUserUpdated={setAuthUser}
              onSignOut={handleSignOut}
              onProfileUpdated={setProfile}
            />
          ) : (
            <>
              <section className="kpi-grid">
                <button
                  className="kpi interactive-kpi"
                  onClick={() => setActiveNav("Active tags")}
                >
                  <div className="kpi-icon cyan">
                    <Icon name="activity" />
                  </div>
                  <div>
                    <span>ACTIVE TAGS</span>
                    <strong>{kpis?.totalTags ?? 66}</strong>
                    <small>
                      <i className="up">{kpis?.onlineCount ?? 63} online</i> ·{" "}
                      {kpis?.offlineCount ?? 3} offline
                    </small>
                  </div>
                  <div className="micro-bars">
                    {[5, 8, 7, 10, 6, 11, 9, 12, 8, 13, 10, 14].map((h, i) => (
                      <i key={i} style={{ height: h }} />
                    ))}
                  </div>
                  <Icon name="chevron" size={15} />
                </button>

                <article className="kpi">
                  <div className="kpi-icon amber">
                    <Icon name="bell" />
                  </div>
                  <div>
                    <span>ACTIVE ALARMS</span>
                    <strong>{kpis?.activeAlarms ?? 0}</strong>
                    <small>
                      <i className="warn">
                        {(kpis?.activeAlarms ?? 0) === 0
                          ? "All clear"
                          : `${kpis?.activeAlarms} high/crit`}
                      </i>{" "}
                      · {kpis?.advisoryAlarms ?? 0} advisory
                    </small>
                  </div>
                  <div className="kpi-status amber-bg">
                    {(kpis?.activeAlarms ?? 0) === 0 ? "ACK" : "ACTION"}
                  </div>
                </article>

                <article className="kpi">
                  <div className="kpi-icon green">
                    <Icon name="radio" />
                  </div>
                  <div>
                    <span>SYSTEM HEALTH</span>
                    <strong>
                      {kpis?.systemHealth ?? 95.5}
                      <sup>%</sup>
                    </strong>
                    <small>
                      <i className="up">UNO R4 live</i> · {dashboard?.deviceIp ?? "192.168.1.50"}
                    </small>
                  </div>
                  <div className="health-ring">
                    {Math.round(kpis?.systemHealth ?? 95)}
                  </div>
                </article>

                <button
                  className="kpi interactive-kpi"
                  onClick={() => setActiveNav("Historian")}
                >
                  <div className="kpi-icon blue">
                    <Icon name="database" />
                  </div>
                  <div>
                    <span>HISTORIAN</span>
                    <strong>{(kpis?.historianCount ?? 0).toLocaleString()}</strong>
                    <small>
                      records ({dashboard?.source ?? "supabase"}) ·{" "}
                      {dashboard?.lastWriteSecondsAgo !== null &&
                      dashboard?.lastWriteSecondsAgo !== undefined
                        ? `${dashboard.lastWriteSecondsAgo}s ago`
                        : "live"}
                    </small>
                  </div>
                  <div className="kpi-status blue-bg">LIVE</div>
                </button>
              </section>

              <section className="dashboard-grid">
                <article className="panel plant-panel">
                  <div className="panel-head">
                    <div>
                      <span>FACILITY STATUS</span>
                      <h2>Operations by plant</h2>
                    </div>
                    <button onClick={() => setActiveNav("Active tags")}>
                      <Icon name="more" />
                    </button>
                  </div>
                  <div className="plant-visual">
                    <div className="schematic" aria-label="Industrial facility schematic">
                      <svg viewBox="0 0 570 235" role="img">
                        <defs>
                          <linearGradient id="tower" x1="0" y1="0" x2="0" y2="1">
                            <stop stopColor="#1f5260" />
                            <stop offset="1" stopColor="#102c35" />
                          </linearGradient>
                        </defs>
                        <path className="ground" d="M10 205H560" />
                        <path
                          className="pipe"
                          d="M50 180V145H138V120H219V163H305V110H390V152H475V118H530"
                        />
                        <g className="unit">
                          <rect x="42" y="108" width="48" height="97" rx="3" />
                          <path d="M52 108V82h28v26M60 82V65h12v17" />
                          <path d="M50 130h32M50 151h32M50 173h32" />
                        </g>
                        <g className="unit">
                          <path
                            fill="url(#tower)"
                            d="M132 205V88l14-24h22l14 24v117Z"
                          />
                          <path d="M139 104h36M139 128h36M139 152h36M139 176h36" />
                          <path d="M146 64V42h22v22" />
                        </g>
                        <g className="unit">
                          <rect x="218" y="126" width="74" height="79" rx="3" />
                          <path d="M228 126V99h54v27M238 99V76h34v23" />
                          <path d="M230 149h50M230 171h50" />
                        </g>
                        <g className="unit">
                          <path d="M329 205V72h50v133M338 72l8-31h16l8 31" />
                          <path d="M338 96h32M338 121h32M338 146h32M338 171h32" />
                        </g>
                        <g className="unit">
                          <rect x="421" y="142" width="97" height="63" rx="3" />
                          <path d="M431 142v-34h77v34M442 108V84h20v24M480 108V71h18v37" />
                          <path d="M432 163h75M432 184h75" />
                        </g>
                        <g className="smoke">
                          <path d="M348 38c-8-12 8-17 1-29M357 38c-5-9 7-13 2-23" />
                        </g>
                        <g className="status-pin good" transform="translate(62 56)">
                          <circle r="10" />
                          <path d="m-4 0 3 3 6-7" />
                        </g>
                        <g className="status-pin alert" transform="translate(157 34)">
                          <circle r="10" />
                          <path d="M0-5v6M0 5h.01" />
                        </g>
                        <g className="status-pin good" transform="translate(255 68)">
                          <circle r="10" />
                          <path d="m-4 0 3 3 6-7" />
                        </g>
                        <g className="status-pin good" transform="translate(354 34)">
                          <circle r="10" />
                          <path d="m-4 0 3 3 6-7" />
                        </g>
                        <g className="status-pin advisory" transform="translate(492 63)">
                          <circle r="10" />
                          <path d="M0-5v6M0 5h.01" />
                        </g>
                      </svg>
                      <div className="schematic-legend">
                        <span>
                          <i className="dot good" /> Normal
                        </span>
                        <span>
                          <i className="dot alert" /> Attention
                        </span>
                        <span>
                          <i className="dot offline" /> Offline
                        </span>
                      </div>
                    </div>
                    <div className="area-list">
                      {(dashboard?.areaRows ?? []).map((area, index) => (
                        <button
                          key={area.name}
                          className={index === selectedAreaIndex ? "selected" : ""}
                          onClick={() => setSelectedAreaIndex(index)}
                        >
                          <span className={`area-index area-${index}`}>
                            {String(index + 1).padStart(2, "0")}
                          </span>
                          <span className="area-meta">
                            <strong>{area.name}</strong>
                            <small>{area.screens} monitoring screens</small>
                          </span>
                          <span className="area-health">
                            <strong>{area.health}%</strong>
                            <small className={area.status.includes("attention") ? "attention" : ""}>
                              {area.status}
                            </small>
                          </span>
                          <Icon name="chevron" size={15} />
                        </button>
                      ))}
                    </div>
                  </div>
                </article>

                <article className="panel alarms-panel">
                  <div className="panel-head">
                    <div>
                      <span>PRIORITY QUEUE</span>
                      <h2>Recent alarms</h2>
                    </div>
                    <button
                      className="text-button"
                      onClick={() => setActiveNav("Alarm center")}
                    >
                      View all <Icon name="chevron" size={14} />
                    </button>
                  </div>
                  <div className="alarm-list">
                    {activeAlarmsList.map((alarm) => (
                      <div
                        className={`alarm-row ${alarm.level.toLowerCase() === "advisory" ? "advisory" : "high"}`}
                        key={alarm.id}
                      >
                        <div className="severity-icon">
                          {alarm.level === "Advisory" ? (
                            <Icon name="clock" size={15} />
                          ) : (
                            "!"
                          )}
                        </div>
                        <div className="alarm-copy">
                          <div>
                            <b>{alarm.level}</b>
                            <time>{alarm.created_at.slice(11, 19) || alarm.created_at}</time>
                          </div>
                          <strong>{alarm.message}</strong>
                          <small>
                            <span>{alarm.tag}</span> · {alarm.value}
                          </small>
                        </div>
                        <button onClick={() => setActiveNav("Alarm center")}>
                          <Icon name="more" />
                        </button>
                      </div>
                    ))}
                  </div>
                  <button className="ack-button" onClick={ackAll}>
                    <Icon name="check" size={16} />
                    {(kpis?.activeAlarms ?? 0) === 0
                      ? "Alarms acknowledged"
                      : "Acknowledge all high alarms"}
                  </button>
                </article>

                <article className="panel trend-panel">
                  <div className="panel-head">
                    <div>
                      <span>LIVE PROCESS TREND</span>
                      <h2>
                        {selectedSensor?.tag ?? "AT2608"} ·{" "}
                        {selectedSensor?.param ?? "Ammoniacal nitrogen"}
                      </h2>
                    </div>
                    <div className="range-switch">
                      {["1H", "8H", "24H", "7D"].map((r) => (
                        <button
                          key={r}
                          className={overviewRange === r ? "active" : ""}
                          onClick={() => setOverviewRange(r)}
                        >
                          {r}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="trend-summary">
                    <div>
                      <span>Current</span>
                      <strong>
                        {selectedSensor?.value.toLocaleString() ?? "—"}{" "}
                        <small>{selectedSensor?.unit ?? ""}</small>
                      </strong>
                    </div>
                    <div>
                      <span>{overviewRange} average</span>
                      <strong>
                        {avgVal.toLocaleString(undefined, { maximumFractionDigits: 2 })}{" "}
                        <small>{selectedSensor?.unit ?? ""}</small>
                      </strong>
                    </div>
                    <div>
                      <span>High limit</span>
                      <strong className="amber-text">
                        {selectedSensor?.limit.toLocaleString() ?? "—"}{" "}
                        <small>{selectedSensor?.unit ?? ""}</small>
                      </strong>
                    </div>
                    <div className="trend-live">
                      <i /> LIVE
                    </div>
                  </div>
                  <div className="chart">
                    <svg viewBox="0 0 600 190" preserveAspectRatio="none">
                      <defs>
                        <linearGradient id="chartFill" x1="0" y1="0" x2="0" y2="1">
                          <stop stopColor="#39d2c0" stopOpacity=".28" />
                          <stop offset="1" stopColor="#39d2c0" stopOpacity="0" />
                        </linearGradient>
                      </defs>
                      {[30, 70, 110, 150].map((y) => (
                        <line key={y} x1="38" y1={y} x2="560" y2={y} className="gridline" />
                      ))}
                      <line
                        x1="38"
                        y1={overviewLimitY}
                        x2="560"
                        y2={overviewLimitY}
                        className="limit-line"
                      />
                      <text x="555" y={overviewLimitY - 7} textAnchor="end" className="limit-text">
                        HIGH LIMIT
                      </text>
                      <polygon
                        points={`${trendPath} 560,170 38,170`}
                        fill="url(#chartFill)"
                      />
                      <polyline points={trendPath} className="trend-line" />
                      <circle
                        cx="560"
                        cy={170 - ((trendValues.at(-1) ?? 0) / trendMax) * 138}
                        r="4.5"
                        className="end-dot"
                      />
                      <text x="12" y="34">
                        {trendMax.toFixed(0)}
                      </text>
                      <text x="12" y="74">
                        {(trendMax * 0.75).toFixed(0)}
                      </text>
                      <text x="12" y="114">
                        {(trendMax * 0.5).toFixed(0)}
                      </text>
                      <text x="12" y="154">
                        {(trendMax * 0.25).toFixed(0)}
                      </text>
                      <text x="38" y="184">
                        {overviewTrend?.points[0]?.label ?? "START"}
                      </text>
                      <text x="200" y="184">
                        {overviewTrend?.points[Math.floor((overviewTrend.points.length - 1) * 0.33)]
                          ?.label ?? ""}
                      </text>
                      <text x="370" y="184">
                        {overviewTrend?.points[Math.floor((overviewTrend.points.length - 1) * 0.66)]
                          ?.label ?? ""}
                      </text>
                      <text x="530" y="184">
                        NOW
                      </text>
                    </svg>
                  </div>
                </article>

                <article className="panel sensor-panel">
                  <div className="panel-head">
                    <div>
                      <span>LIVE INSTRUMENTS</span>
                      <h2>Critical measurements</h2>
                    </div>
                    <button className="text-button" onClick={() => setExpanded(!expanded)}>
                      {expanded ? "Show less" : "All tags"} <Icon name="chevron" size={14} />
                    </button>
                  </div>
                  <div className="sensor-table">
                    <div className="sensor-table-head">
                      <span>TAG</span>
                      <span>VALUE</span>
                      <span>STATUS</span>
                    </div>
                    {filteredSensors.map((sensor) => (
                      <button
                        key={sensor.tag}
                        onClick={() => setSelectedTagName(sensor.tag)}
                        className={selectedSensor?.tag === sensor.tag ? "selected" : ""}
                      >
                        <span className="tag-cell">
                          <i className={sensor.online ? sensor.tone : "offline"} />
                          <span>
                            <strong>
                              {sensor.tag}
                              {sensor.isHardwareLive ? " · LIVE" : ""}
                            </strong>
                            <small>
                              {sensor.param} · {sensor.area}
                            </small>
                          </span>
                        </span>
                        <span className="value-cell">
                          <strong>{sensor.online ? sensor.value.toLocaleString() : "—"}</strong>
                          <small>{sensor.unit}</small>
                          <span className="mini-line">
                            <i
                              style={{
                                width: sensor.online
                                  ? `${Math.min(100, (sensor.value / Math.max(sensor.limit, 1)) * 75)}%`
                                  : "0%",
                              }}
                            />
                          </span>
                        </span>
                        <span
                          className={`status-chip ${sensor.online ? sensor.tone : "offline"}`}
                        >
                          {!sensor.online
                            ? "Offline"
                            : sensor.tone === "normal"
                            ? "Normal"
                            : "High"}
                        </span>
                      </button>
                    ))}
                  </div>
                </article>
              </section>
            </>
          )}

          <footer>
            <span>{sysConfig?.stationName ?? "FACT–UC Central Monitoring System"} · Build 4.2.18</span>
            <span>
              <i /> {dashboard?.source === "supabase" ? "Supabase connected" : "Local SQLite active"} · {sysConfig?.scanInterval ?? 5}s scan cycle · <strong>{plant}</strong>
            </span>
          </footer>
        </div>
      </main>
    </div>
  );
}

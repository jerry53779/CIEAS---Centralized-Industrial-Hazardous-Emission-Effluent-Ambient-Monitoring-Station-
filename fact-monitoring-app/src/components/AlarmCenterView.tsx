import { useCallback, useEffect, useState } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import type { AlarmRecord } from "@/types";

export function AlarmCenterView({ onAlarmChanged }: { onAlarmChanged?: () => void }) {
  const [period, setPeriod] = useState("24 hours");
  const [severity, setSeverity] = useState("All severity");
  const [alarms, setAlarms] = useState<AlarmRecord[]>([]);
  const [totalRetained, setTotalRetained] = useState(0);
  const [counts, setCounts] = useState({ critical: 0, high: 0, advisory: 0, cleared: 0 });
  const [page, setPage] = useState(1);
  const pageSize = 10;

  const hours =
    period === "24 hours" ? 24 : period === "3 days" ? 72 : period === "7 days" ? 168 : 720;

  const load = useCallback(() => {
    api
      .getAlarms(hours, severity)
      .then((res) => {
        setAlarms(res.alarms);
        setTotalRetained(res.totalRetained);
        setCounts(res.counts);
      })
      .catch(() => {});
  }, [hours, severity]);

  useEffect(() => {
    setPage(1);
    load();
    const id = window.setInterval(load, 5000);
    return () => window.clearInterval(id);
  }, [load]);

  const acknowledge = async (id: number) => {
    await api.acknowledgeAlarm(id);
    load();
    onAlarmChanged?.();
  };

  const paged = alarms.slice((page - 1) * pageSize, page * pageSize);

  return (
    <div className="alarm-center">
      <section className="alarm-summary-grid">
        <article>
          <span className="summary-icon critical">!</span>
          <div>
            <small>CRITICAL</small>
            <strong>{counts.critical}</strong>
            <em>Requires action</em>
          </div>
        </article>
        <article>
          <span className="summary-icon high">
            <Icon name="bell" />
          </span>
          <div>
            <small>HIGH</small>
            <strong>{counts.high}</strong>
            <em>Active alarm</em>
          </div>
        </article>
        <article>
          <span className="summary-icon advisory">
            <Icon name="clock" />
          </span>
          <div>
            <small>ADVISORY</small>
            <strong>{counts.advisory}</strong>
            <em>Unacknowledged</em>
          </div>
        </article>
        <article>
          <span className="summary-icon cleared">
            <Icon name="check" />
          </span>
          <div>
            <small>CLEARED IN PERIOD</small>
            <strong>{counts.cleared}</strong>
            <em>Auto-resolved</em>
          </div>
        </article>
      </section>

      <section className="alarm-history panel">
        <div className="alarm-toolbar">
          <div>
            <span>ALARM HISTORY</span>
            <h2>Events and excursions</h2>
          </div>
          <div className="alarm-filters">
            <div className="period-tabs">
              {["24 hours", "3 days", "7 days", "30 days"].map((item) => (
                <button
                  key={item}
                  className={period === item ? "active" : ""}
                  onClick={() => setPeriod(item)}
                >
                  {item}
                </button>
              ))}
            </div>
            <select value={severity} onChange={(e) => setSeverity(e.target.value)}>
              <option>All severity</option>
              <option>Critical</option>
              <option>High</option>
              <option>Advisory</option>
            </select>
            <a
              className="export-button"
              style={{ display: "inline-flex", alignItems: "center", textDecoration: "none" }}
              href={`/api/alarms/export?hours=${hours}&severity=${encodeURIComponent(severity)}`}
            >
              Export log
            </a>
          </div>
        </div>

        <div className="alarm-period-meta">
          <span>
            Showing <b>{alarms.length} events</b> from the last {period}
          </span>
          <span>
            <i /> Live updates enabled
          </span>
        </div>

        <div className="alarm-table-wrap">
          <table className="alarm-history-table">
            <thead>
              <tr>
                <th>SEVERITY</th>
                <th>DATE & TIME</th>
                <th>TAG / EVENT</th>
                <th>AREA</th>
                <th>VALUE</th>
                <th>DURATION</th>
                <th>STATE</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {paged.map((alarm) => (
                <tr key={alarm.id}>
                  <td>
                    <span className={`severity-badge ${alarm.level.toLowerCase()}`}>
                      <i />
                      {alarm.level}
                    </span>
                  </td>
                  <td>
                    <time>{alarm.created_at}</time>
                  </td>
                  <td>
                    <div className="event-cell">
                      <strong>{alarm.message}</strong>
                      <small>{alarm.tag}</small>
                    </div>
                  </td>
                  <td>{alarm.area}</td>
                  <td>
                    <strong className="mono-value">{alarm.value}</strong>
                  </td>
                  <td>{alarm.duration}</td>
                  <td>
                    {alarm.state === "Cleared" || alarm.state === "Acknowledged" || alarm.acknowledged === 1 ? (
                      <span className="state-cleared">
                        <Icon name="check" size={12} />
                        {alarm.state === "Cleared" ? "Cleared" : "Acknowledged"}
                      </span>
                    ) : (
                      <span className="state-active">
                        <i />
                        {alarm.state}
                      </span>
                    )}
                  </td>
                  <td>
                    {alarm.state !== "Cleared" && alarm.state !== "Acknowledged" && alarm.acknowledged !== 1 ? (
                      <button className="row-ack" onClick={() => acknowledge(alarm.id)}>
                        Acknowledge
                      </button>
                    ) : (
                      <button className="more-row" aria-label="Details">
                        <Icon name="more" />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="alarm-table-footer">
          <span>
            Displaying {paged.length} of {totalRetained} retained events
          </span>
          <div>
            <button disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>
              Previous
            </button>
            <b>{page}</b>
            <button
              disabled={page * pageSize >= alarms.length}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}

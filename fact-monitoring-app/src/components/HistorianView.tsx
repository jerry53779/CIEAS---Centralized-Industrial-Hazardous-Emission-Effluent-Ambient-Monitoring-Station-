import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import type { HistorianRow, TagRecord } from "@/types";

export function HistorianView({ liveTags = [] }: { liveTags?: TagRecord[] }) {
  const [rows, setRows] = useState<HistorianRow[]>([]);
  const [total, setTotal] = useState(0);
  const [source, setSource] = useState("supabase");
  const [hours, setHours] = useState<number | undefined>(undefined);
  const [page, setPage] = useState(0);
  const pageSize = 25;

  const load = useCallback(() => {
    api
      .getHistorian(pageSize, page * pageSize, hours)
      .then((res) => {
        setRows(res.rows);
        setTotal(res.total);
        setSource(res.source);
      })
      .catch(() => {});
  }, [page, hours]);

  useEffect(() => {
    load();
    const id = window.setInterval(load, 5000);
    return () => window.clearInterval(id);
  }, [load]);

  const latest = rows[0];

  const columns = useMemo(() => {
    const unitByTag = new Map<string, string>();
    const orderedTags: string[] = [];

    for (const t of liveTags) {
      const key = t.tag.toUpperCase();
      unitByTag.set(key, t.unit);
      if (!orderedTags.includes(key)) orderedTags.push(key);
    }

    for (const r of rows) {
      for (const chKey of Object.keys(r.channels || {})) {
        const upper = chKey.toUpperCase();
        if (!orderedTags.includes(upper)) orderedTags.push(upper);
      }
    }

    if (orderedTags.length === 0) {
      return [
        { tag: "AT2608", unit: "mg/L" },
        { tag: "AT2605", unit: "pH" },
        { tag: "AT2126", unit: "mg/Nm³" },
        { tag: "HC901G", unit: "%LEL" },
      ];
    }

    return orderedTags.map((tag) => ({
      tag,
      unit: unitByTag.get(tag) ?? "",
    }));
  }, [liveTags, rows]);

  return (
    <div className="alarm-center">
      <section className="tag-status-strip">
        <article>
          <span className="tag-state-icon quality">
            <Icon name="database" />
          </span>
          <div>
            <small>TOTAL RECORDS</small>
            <strong>{total.toLocaleString()}</strong>
            <em>Source: {source.toUpperCase()}</em>
          </div>
        </article>
        <article>
          <span className="tag-state-icon online">
            <Icon name="radio" />
          </span>
          <div>
            <small>HARDWARE GATEWAY</small>
            <strong>{latest?.device_ip ?? "192.168.1.50"}</strong>
            <em>Topic: {latest?.mqtt_topic ?? "fact/+/tcp/registers"}</em>
          </div>
        </article>
        <article>
          <span className="tag-state-icon scan">
            <Icon name="clock" />
          </span>
          <div>
            <small>WRITE CADENCE</small>
            <strong>
              5<sup>s</sup>
            </strong>
            <em>Throttled cloud append</em>
          </div>
        </article>
        <article>
          <span className="tag-state-icon online">
            <Icon name="activity" />
          </span>
          <div>
            <small>LATEST SNAPSHOT</small>
            <strong style={{ fontSize: "14px" }}>
              {latest ? latest.received_at.slice(0, 19).replace("T", " ") : "—"}
            </strong>
            <em>{columns.length} UNO R4 channels</em>
          </div>
        </article>
      </section>

      <section className="alarm-history panel">
        <div className="alarm-toolbar">
          <div>
            <span>TIME-SERIES ARCHIVE</span>
            <h2>Historian telemetry log</h2>
          </div>
          <div className="alarm-filters">
            <div className="period-tabs">
              {[
                { label: "All", value: undefined },
                { label: "1 hour", value: 1 },
                { label: "24 hours", value: 24 },
                { label: "7 days", value: 168 },
              ].map((opt) => (
                <button
                  key={opt.label}
                  className={hours === opt.value ? "active" : ""}
                  onClick={() => {
                    setPage(0);
                    setHours(opt.value);
                  }}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            <a
              className="export-button"
              style={{ display: "inline-flex", alignItems: "center", textDecoration: "none" }}
              href={hours ? `/api/historian/export?hours=${hours}` : "/api/historian/export"}
            >
              Export CSV
            </a>
          </div>
        </div>

        <div className="alarm-period-meta">
          <span>
            Showing <b>{rows.length}</b> of <b>{total}</b> stored records
          </span>
          <span>
            <i /> Synced every 5 seconds
          </span>
        </div>

        <div className="alarm-table-wrap">
          <table className="alarm-history-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>TIMESTAMP</th>
                <th>DEVICE IP</th>
                {columns.map((col) => (
                  <th key={col.tag}>
                    {col.tag}
                    {col.unit ? ` (${col.unit})` : ""}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>
                    <code style={{ color: "#78cce9" }}>#{row.id}</code>
                  </td>
                  <td>
                    <time>{row.received_at.slice(0, 19).replace("T", " ")}</time>
                  </td>
                  <td>{row.device_ip}</td>
                  {columns.map((col) => {
                    const c = row.channels?.[col.tag];
                    return (
                      <td key={col.tag}>
                        <div className="event-cell">
                          <strong className="mono-value">{c?.value ?? "—"}</strong>
                          <small>
                            {c?.ma ?? "—"} mA · ADC {c?.raw ?? "—"}
                          </small>
                        </div>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="alarm-table-footer">
          <span>
            Page {page + 1} · {total} total records
          </span>
          <div>
            <button disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
              Previous
            </button>
            <b>{page + 1}</b>
            <button
              disabled={(page + 1) * pageSize >= total}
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

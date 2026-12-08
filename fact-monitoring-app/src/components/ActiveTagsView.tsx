import { useState } from "react";
import { Icon } from "@/components/Icon";
import type { TagRecord } from "@/types";

export function ActiveTagsView({
  tags,
  lastWriteAgo,
  onOpen,
}: {
  tags: TagRecord[];
  lastWriteAgo: number | null;
  onOpen: (tag: TagRecord) => void;
}) {
  const [status, setStatus] = useState("All status");
  const [filter, setFilter] = useState("");

  const visibleTags = tags.filter(
    (item) =>
      (status === "All status" || (status === "Online" ? item.online : !item.online)) &&
      `${item.tag} ${item.param} ${item.plant} ${item.area}`
        .toLowerCase()
        .includes(filter.toLowerCase())
  );

  const onlineCount = tags.filter((t) => t.online).length;
  const offlineCount = tags.length - onlineCount;
  const goodCount = tags.filter((t) => t.online && t.quality === "Good").length;
  const goodPct = onlineCount ? ((goodCount / onlineCount) * 100).toFixed(1) : "0.0";

  return (
    <div className="tags-directory">
      <section className="tag-status-strip">
        <article>
          <span className="tag-state-icon online">
            <Icon name="radio" />
          </span>
          <div>
            <small>ONLINE</small>
            <strong>{onlineCount}</strong>
            <em>Reporting normally</em>
          </div>
        </article>
        <article>
          <span className="tag-state-icon offline">
            <Icon name="radio" />
          </span>
          <div>
            <small>OFFLINE</small>
            <strong>{offlineCount}</strong>
            <em>Communication lost</em>
          </div>
        </article>
        <article>
          <span className="tag-state-icon quality">
            <Icon name="activity" />
          </span>
          <div>
            <small>GOOD QUALITY</small>
            <strong>{goodCount}</strong>
            <em>{goodPct}% of online tags</em>
          </div>
        </article>
        <article>
          <span className="tag-state-icon scan">
            <Icon name="clock" />
          </span>
          <div>
            <small>SCAN CYCLE</small>
            <strong>
              5<sup>s</sup>
            </strong>
            <em>Last scan {lastWriteAgo !== null ? `${lastWriteAgo}s ago` : "live"}</em>
          </div>
        </article>
      </section>

      <section className="panel tag-register-panel">
        <div className="tag-register-toolbar">
          <div>
            <span>CONNECTED INSTRUMENTS</span>
            <h2>All monitored tags</h2>
          </div>
          <div>
            <label>
              <Icon name="search" size={15} />
              <input
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder="Search tag, plant or parameter"
              />
            </label>
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option>All status</option>
              <option>Online</option>
              <option>Offline</option>
            </select>
          </div>
        </div>

        <div className="tag-count-bar">
          <span>
            Showing <b>{visibleTags.length}</b> of {tags.length} tags
          </span>
          <span>Click any tag to open its full instrument summary</span>
        </div>

        <div className="tag-directory-table-wrap">
          <table className="tag-directory-table">
            <thead>
              <tr>
                <th>STATUS</th>
                <th>TAG</th>
                <th>PARAMETER</th>
                <th>PLANT / AREA</th>
                <th>LAST READING</th>
                <th>LAST DATA RECEIVED</th>
                <th>QUALITY</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {visibleTags.map((item) => (
                <tr
                  key={item.tag}
                  className={!item.online ? "offline-row" : ""}
                  onClick={() => onOpen(item)}
                >
                  <td>
                    <span className={`connection-state ${item.online ? "online" : "offline"}`}>
                      <i />
                      {item.online ? "Online" : "Offline"}
                    </span>
                  </td>
                  <td>
                    <strong className="directory-tag">
                      {item.tag}{" "}
                      {item.isHardwareLive && <small className="hardware-chip">UNO R4</small>}
                    </strong>
                    <small>REG {item.register}</small>
                  </td>
                  <td>{item.param}</td>
                  <td>
                    <strong>{item.plant}</strong>
                    <small>{item.area}</small>
                  </td>
                  <td>
                    <span className="directory-reading">
                      {item.online ? item.value.toLocaleString() : "—"}{" "}
                      <small>{item.unit}</small>
                    </span>
                  </td>
                  <td>
                    <time className={!item.online ? "stale" : ""}>{item.lastSeen}</time>
                  </td>
                  <td>
                    <span className={`quality-state ${item.quality.toLowerCase().replace(" ", "-")}`}>
                      {item.quality}
                    </span>
                  </td>
                  <td>
                    <Icon name="chevron" size={15} />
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

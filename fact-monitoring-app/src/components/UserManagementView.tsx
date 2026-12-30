import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api } from "@/api";
import type { AuthRole, AuthUser } from "@/types";

export function UserManagementView({ currentUser }: { currentUser: AuthUser }) {
  const [users, setUsers] = useState<AuthUser[]>([]);
  const [plants, setPlants] = useState<string[]>([
    "Ammonia Plant",
    "Captive Power Plant",
    "AMOPHOS Plants",
    "Fertilizer ETP Outlet 2",
    "Sulphuric & AS Plants",
  ]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // New user form
  const [username, setUsername] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<AuthRole>("senior");
  const [plantScope, setPlantScope] = useState("Ammonia Plant");
  const [creating, setCreating] = useState(false);

  // Password reset modal-inline state
  const [resetId, setResetId] = useState<number | null>(null);
  const [resetPw, setResetPw] = useState("");

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .listUsers()
      .then((res) => {
        setUsers(res.users);
        if (res.plants.length) setPlants(res.plants);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load users"))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setCreating(true);
    try {
      const res = await api.createUser({
        username: username.trim(),
        password,
        fullName: fullName.trim() || username.trim(),
        role,
        plantScope: role === "senior" ? plantScope : "All facilities",
      });
      setNotice(`Created user '${res.user.username}' (${res.user.roleLabel}).`);
      setUsername("");
      setFullName("");
      setPassword("");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create user");
    } finally {
      setCreating(false);
    }
  };

  const toggleActive = async (u: AuthUser) => {
    setError(null);
    setNotice(null);
    try {
      await api.updateUser(u.id, { isActive: !u.isActive });
      setNotice(`${u.username} ${u.isActive ? "disabled" : "enabled"}.`);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed");
    }
  };

  const handleChangePlant = async (u: AuthUser, nextPlant: string) => {
    setError(null);
    try {
      await api.updateUser(u.id, { plantScope: nextPlant });
      setNotice(`Updated ${u.username} plant scope to ${nextPlant}.`);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed");
    }
  };

  const handleResetPassword = async (id: number, uname: string) => {
    if (resetPw.length < 6) {
      setError("Reset password must be at least 6 characters.");
      return;
    }
    setError(null);
    try {
      await api.updateUser(id, { newPassword: resetPw });
      setNotice(`Password reset for '${uname}'. Active sessions revoked.`);
      setResetId(null);
      setResetPw("");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Password reset failed");
    }
  };

  const handleDelete = async (u: AuthUser) => {
    if (!window.confirm(`Permanently delete user '${u.username}'?`)) return;
    setError(null);
    try {
      await api.deleteUser(u.id);
      setNotice(`Deleted '${u.username}'.`);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  };

  return (
    <div className="users-view">
      {/* Create user panel */}
      <section className="panel">
        <div className="panel-head">
          <div>
            <h2>Add user account</h2>
          </div>
          <span className="users-source-chip">
            Auth store: {users[0]?.authSource?.toUpperCase() ?? "SUPABASE"}
          </span>
        </div>
        <form className="users-create-form" onSubmit={handleCreate}>
          <label>
            <span>Username</span>
            <input
              required
              placeholder="e.g. senior_boiler"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>
          <label>
            <span>Full name</span>
            <input
              required
              placeholder="e.g. Priya Menon"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
            />
          </label>
          <label>
            <span>Password</span>
            <input
              required
              type="password"
              minLength={6}
              placeholder="Min 6 characters"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <label>
            <span>Role</span>
            <select value={role} onChange={(e) => setRole(e.target.value as AuthRole)}>
              <option value="senior">Senior User (Plant lead)</option>
              <option value="safety">Safety Department (All plants)</option>
              <option value="admin">Administrator (Full access)</option>
            </select>
          </label>
          <label>
            <span>Assigned plant</span>
            <select
              disabled={role !== "senior"}
              value={role === "senior" ? plantScope : "All facilities"}
              onChange={(e) => setPlantScope(e.target.value)}
            >
              {role !== "senior" ? (
                <option value="All facilities">All facilities</option>
              ) : (
                plants.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))
              )}
            </select>
          </label>
          <div className="users-submit-wrap">
            <button className="report-button" type="submit" disabled={creating}>
              {creating ? "Creating…" : "Create user"}
            </button>
          </div>
        </form>
        {error && <div className="rpt-banner-msg err">{error}</div>}
        {notice && <div className="rpt-banner-msg ok">{notice}</div>}
      </section>

      {/* Users table */}
      <section className="panel">
        <div className="panel-head">
          <div>
            <h2>Station user accounts ({users.length})</h2>
          </div>
          <button className="export-button" onClick={load} disabled={loading}>
            Refresh
          </button>
        </div>
        <div className="alarm-table-wrap">
          <table className="alarm-history-table rpt-table">
            <thead>
              <tr>
                <th>USERNAME</th>
                <th>NAME</th>
                <th>ROLE</th>
                <th>PLANT SCOPE</th>
                <th>STATUS</th>
                <th>LAST LOGIN</th>
                <th>ACTIONS</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => {
                const isSelf = u.username === currentUser.username;
                return (
                  <tr key={u.id}>
                    <td>
                      <strong className="directory-tag">{u.username}</strong>
                      {isSelf && <small>Current session</small>}
                    </td>
                    <td>{u.fullName}</td>
                    <td>
                      <span className={`role-badge role-${u.role}`}>{u.roleLabel}</span>
                    </td>
                    <td>
                      {u.role === "senior" ? (
                        <select
                          className="rpt-select"
                          value={u.plantScope}
                          onChange={(e) => handleChangePlant(u, e.target.value)}
                        >
                          {plants.map((p) => (
                            <option key={p} value={p}>
                              {p}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span>All facilities</span>
                      )}
                    </td>
                    <td>
                      <span className={`rpt-status-pill ${u.isActive ? "rpt-compliant" : "rpt-noncompliant"}`}>
                        {u.isActive ? "Active" : "Disabled"}
                      </span>
                    </td>
                    <td>{u.lastLoginAt ? u.lastLoginAt.slice(0, 19).replace("T", " ") : "Never"}</td>
                    <td>
                      <div className="users-row-actions">
                        {resetId === u.id ? (
                          <>
                            <input
                              type="password"
                              className="rpt-input"
                              style={{ width: 120 }}
                              placeholder="New pass"
                              value={resetPw}
                              onChange={(e) => setResetPw(e.target.value)}
                            />
                            <button className="row-ack" onClick={() => handleResetPassword(u.id, u.username)}>
                              Save
                            </button>
                            <button className="row-ack" onClick={() => { setResetId(null); setResetPw(""); }}>
                              Cancel
                            </button>
                          </>
                        ) : (
                          <>
                            <button className="row-ack" onClick={() => { setResetId(u.id); setResetPw(""); }}>
                              Reset pw
                            </button>
                            {!isSelf && (
                              <>
                                <button className="row-ack" onClick={() => toggleActive(u)}>
                                  {u.isActive ? "Disable" : "Enable"}
                                </button>
                                <button className="row-ack users-del-btn" onClick={() => handleDelete(u)}>
                                  Delete
                                </button>
                              </>
                            )}
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

import { useState, type FormEvent } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import type { AuthUser, UserProfile } from "@/types";

export function UserProfileView({
  authUser,
  onUserUpdated,
  onSignOut,
}: {
  authUser: AuthUser;
  onUserUpdated?: (user: AuthUser) => void;
  onSignOut?: () => void;
  onProfileUpdated?: (profile: UserProfile) => void;
}) {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const initials = authUser.fullName
    .split(" ")
    .map((p) => p.charAt(0))
    .join("")
    .slice(0, 2)
    .toUpperCase();

  const permissions =
    authUser.role === "admin"
      ? [
          ["Plant overview & live trends", "All plants"],
          ["Alarm center & acknowledge", "All plants"],
          ["Plume map & muster receptors", "Full control"],
          ["Historian & formal reports", "All plants"],
          ["Tag register (add / edit / delete)", "Full control"],
          ["System config & user management", "Administrator"],
        ]
      : authUser.role === "safety"
      ? [
          ["Plant overview & live trends", "All plants (read)"],
          ["Alarm center & acknowledge", "All plants"],
          ["Plume map & muster receptors", "Full control"],
          ["Historian & formal reports", "All plants"],
          ["Tag register", "Read only"],
          ["System config & user management", "Restricted"],
        ]
      : [
          ["Plant overview & live trends", authUser.plantScope],
          ["Alarm center & acknowledge", authUser.plantScope],
          ["Plume map & predictions", `${authUser.plantScope} sources`],
          ["Historian & formal reports", authUser.plantScope],
          ["Tag limits & calibration", `${authUser.plantScope} only`],
          ["System config & user management", "Restricted"],
        ];

  const handlePasswordSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setMsg(null);
    if (newPassword.length < 6) {
      setMsg({ kind: "err", text: "New password must be at least 6 characters." });
      return;
    }
    if (newPassword !== confirmPassword) {
      setMsg({ kind: "err", text: "New password and confirmation do not match." });
      return;
    }
    setBusy(true);
    try {
      const res = await api.changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setMsg({ kind: "ok", text: "Password updated in Supabase." });
      onUserUpdated?.(res.user);
    } catch (err) {
      setMsg({ kind: "err", text: err instanceof Error ? err.message : "Password change failed" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="profile-view">
      <section className="profile-hero panel">
        <div className="profile-avatar">
          {initials}
          <span />
        </div>
        <div className="profile-heading">
          <span>AUTHENTICATED USER</span>
          <h2>{authUser.fullName}</h2>
          <p>
            <span className={`role-badge role-${authUser.role}`}>{authUser.roleLabel}</span>
            {" · "}Scope: <strong>{authUser.plantScope}</strong>
          </p>
          <div>
            <span className="profile-status">
              <i /> Active session
            </span>
            <span>Username: {authUser.username}</span>
            <span>Auth store: {authUser.authSource.toUpperCase()}</span>
          </div>
        </div>
        <div className="profile-hero-actions">
          <button className="secondary" onClick={onSignOut}>
            Sign out
          </button>
        </div>
      </section>

      <div className="profile-layout">
        <section className="profile-main">
          <article className="panel profile-card">
            <div className="profile-card-head">
              <div>
                <h2>Account &amp; Password</h2>
              </div>
              {authUser.mustChangePassword && <b style={{ background: "#fff2df", color: "#9a580a" }}>CHANGE RECOMMENDED</b>}
            </div>
            <form className="profile-form" onSubmit={handlePasswordSubmit}>
              <label>
                <span>Current password</span>
                <input
                  type="password"
                  required
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                />
              </label>
              <label>
                <span>Username</span>
                <input disabled value={authUser.username} />
              </label>
              <label>
                <span>New password (min 6 chars)</span>
                <input
                  type="password"
                  required
                  minLength={6}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                />
              </label>
              <label>
                <span>Confirm new password</span>
                <input
                  type="password"
                  required
                  minLength={6}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                />
              </label>
              <div style={{ gridColumn: "1 / -1", display: "flex", alignItems: "center", gap: 12 }}>
                <button className="report-button" type="submit" disabled={busy}>
                  {busy ? "Updating…" : "Update password"}
                </button>
                {msg && (
                  <span style={{ fontSize: 12, color: msg.kind === "ok" ? "#1f7a4f" : "#b33128" }}>
                    {msg.text}
                  </span>
                )}
              </div>
            </form>
          </article>
        </section>

        <aside className="profile-side">
          <article className="panel access-card">
            <div className="profile-card-head">
              <div>
                <h2>Role permissions</h2>
              </div>
            </div>
            <div className="permission-list">
              {permissions.map(([name, level]) => (
                <div key={name}>
                  <span>
                    <i />
                    <strong>{name}</strong>
                  </span>
                  <b>{level}</b>
                </div>
              ))}
            </div>
          </article>

          <article className="panel session-card">
            <div>
              <span>SECURITY</span>
              <strong>HTTP-only session cookie</strong>
              <small>
                <Icon name="shield" size={11} /> SHA-256 hashed token in {authUser.authSource.toUpperCase()}
              </small>
            </div>
            <i />
          </article>
        </aside>
      </div>
    </div>
  );
}

import { useEffect, useState } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import type { UserProfile } from "@/types";

export function UserProfileView({
  onProfileUpdated,
}: {
  onProfileUpdated?: (profile: UserProfile) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);
  const [profile, setProfile] = useState<UserProfile | null>(null);

  useEffect(() => {
    api.getProfile().then(setProfile).catch(() => {});
  }, []);

  if (!profile) {
    return (
      <div className="panel" style={{ padding: "24px" }}>
        Loading operator profile...
      </div>
    );
  }

  const update = (key: keyof UserProfile, value: string) =>
    setProfile((current) => (current ? { ...current, [key]: value } : current));

  const save = async () => {
    const updated = await api.saveProfile(profile);
    setProfile(updated);
    onProfileUpdated?.(updated);
    setEditing(false);
    setSaved(true);
    window.setTimeout(() => setSaved(false), 2200);
  };

  const initials = `${profile.firstName.charAt(0)}${profile.lastName.charAt(0)}`.toUpperCase();

  return (
    <div className="profile-view">
      <section className="profile-hero panel">
        <div className="profile-avatar">
          {initials}
          <span />
        </div>
        <div className="profile-heading">
          <span>OPERATOR PROFILE</span>
          <h2>
            {profile.firstName} {profile.lastName}
          </h2>
          <p>
            {profile.role} · {profile.department}
          </p>
          <div>
            <span className="profile-status">
              <i /> On duty
            </span>
            <span>Employee ID: {profile.employeeId}</span>
          </div>
        </div>
        <div className="profile-hero-actions">
          {saved && (
            <span className="profile-saved">
              <Icon name="check" size={13} /> Changes saved
            </span>
          )}
          <button
            className={editing ? "secondary" : ""}
            onClick={() => setEditing(!editing)}
          >
            {editing ? "Cancel editing" : "Edit profile"}
          </button>
        </div>
      </section>

      <div className="profile-layout">
        <section className="profile-main">
          <article className="panel profile-card">
            <div className="profile-card-head">
              <div>
                <span>PERSONAL INFORMATION</span>
                <h2>Contact and identity</h2>
              </div>
              {editing && <b>EDITING</b>}
            </div>
            <div className="profile-form">
              <label>
                <span>First name</span>
                <input
                  disabled={!editing}
                  value={profile.firstName}
                  onChange={(e) => update("firstName", e.target.value)}
                />
              </label>
              <label>
                <span>Last name</span>
                <input
                  disabled={!editing}
                  value={profile.lastName}
                  onChange={(e) => update("lastName", e.target.value)}
                />
              </label>
              <label>
                <span>Official email</span>
                <input
                  disabled={!editing}
                  value={profile.email}
                  onChange={(e) => update("email", e.target.value)}
                />
              </label>
              <label>
                <span>Mobile number</span>
                <input
                  disabled={!editing}
                  value={profile.phone}
                  onChange={(e) => update("phone", e.target.value)}
                />
              </label>
              <label>
                <span>Employee ID</span>
                <input disabled value={profile.employeeId} />
                <small>Managed by system administrator</small>
              </label>
              <label>
                <span>Department</span>
                <input
                  disabled={!editing}
                  value={profile.department}
                  onChange={(e) => update("department", e.target.value)}
                />
              </label>
            </div>
          </article>

          <article className="panel profile-card">
            <div className="profile-card-head">
              <div>
                <span>WORK PREFERENCES</span>
                <h2>Role and operating shift</h2>
              </div>
            </div>
            <div className="profile-form">
              <label>
                <span>System role</span>
                <select
                  disabled={!editing}
                  value={profile.role}
                  onChange={(e) => update("role", e.target.value)}
                >
                  <option>Shift Supervisor</option>
                  <option>Control Room Operator</option>
                  <option>Environmental Engineer</option>
                </select>
              </label>
              <label>
                <span>Assigned shift</span>
                <select
                  disabled={!editing}
                  value={profile.shift}
                  onChange={(e) => update("shift", e.target.value)}
                >
                  <option>Shift A · 06:00–14:00</option>
                  <option>Shift B · 14:00–22:00</option>
                  <option>Shift C · 22:00–06:00</option>
                </select>
              </label>
              <label>
                <span>Display language</span>
                <select
                  disabled={!editing}
                  value={profile.language}
                  onChange={(e) => update("language", e.target.value)}
                >
                  <option>English</option>
                  <option>Malayalam</option>
                  <option>Hindi</option>
                </select>
              </label>
              <label>
                <span>Time zone</span>
                <select
                  disabled={!editing}
                  value={profile.timezone}
                  onChange={(e) => update("timezone", e.target.value)}
                >
                  <option>Asia/Kolkata · IST</option>
                </select>
              </label>
            </div>
          </article>

          {editing && (
            <div className="profile-edit-bar">
              <span>Review your changes before saving.</span>
              <div>
                <button onClick={() => setEditing(false)}>Cancel</button>
                <button className="primary" onClick={save}>
                  Save profile
                </button>
              </div>
            </div>
          )}
        </section>

        <aside className="profile-side">
          <article className="panel access-card">
            <div className="profile-card-head">
              <div>
                <span>ACCESS CONTROL</span>
                <h2>Permissions</h2>
              </div>
            </div>
            <div className="permission-list">
              {[
                ["Plant overview", "View"],
                ["Live process trends", "View & export"],
                ["Alarm center", "View & acknowledge"],
                ["Tag register", "View & edit"],
                ["System configuration", "View only"],
              ].map(([name, level]) => (
                <div key={name}>
                  <span>
                    <i />
                    <strong>{name}</strong>
                  </span>
                  <b>{level}</b>
                </div>
              ))}
            </div>
            <button className="request-access">Request access change</button>
          </article>

          <article className="panel security-card">
            <div className="profile-card-head">
              <div>
                <span>ACCOUNT SECURITY</span>
                <h2>Sign-in protection</h2>
              </div>
            </div>
            <div className="security-item">
              <span className="security-icon">
                <Icon name="check" size={16} />
              </span>
              <div>
                <strong>Password</strong>
                <small>Last changed 42 days ago</small>
              </div>
              <button>Change</button>
            </div>
            <div className="security-item">
              <span className="security-icon">
                <Icon name="radio" size={16} />
              </span>
              <div>
                <strong>Two-factor authentication</strong>
                <small>Enabled · Authenticator app</small>
              </div>
              <button>Manage</button>
            </div>
          </article>

          <article className="panel session-card">
            <div>
              <span>ACTIVE SESSION</span>
              <strong>Control room workstation 04</strong>
              <small>Udyogamandal LAN · Signed in at 05:52</small>
            </div>
            <i />
          </article>
        </aside>
      </div>
    </div>
  );
}

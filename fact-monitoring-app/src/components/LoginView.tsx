import { useState, type FormEvent } from "react";
import { api } from "@/api";
import { Icon } from "@/components/Icon";
import type { AuthUser } from "@/types";

export function LoginView({ onLoggedIn }: { onLoggedIn: (user: AuthUser) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!username.trim() || !password) {
      setError("Please enter both username and password.");
      return;
    }
    setSubmitting(true);
    try {
      const res = await api.login(username.trim(), password);
      onLoggedIn(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="login-brand">
          <img src="/fact-logo.jpg" alt="FACT — Pioneers in Progress" />
          <div>
            <strong>FACT–UC Central Monitoring</strong>
            <small>CIEAS · Environmental &amp; Process Safety Station</small>
          </div>
        </div>

        <div className="login-head">
          <h1>Sign in</h1>
          <p>Authenticate with your station username and password (Supabase Auth).</p>
        </div>

        <form className="login-form" onSubmit={handleSubmit}>
          <label>
            <span>Username</span>
            <input
              type="text"
              autoComplete="username"
              autoFocus
              placeholder="e.g. admin, safety, senior_ammonia"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>

          <label>
            <span>Password</span>
            <input
              type="password"
              autoComplete="current-password"
              placeholder="Enter password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>

          {error && <div className="login-error">{error}</div>}

          <button className="login-submit" type="submit" disabled={submitting}>
            {submitting ? "Signing in…" : "Sign in to station"}
          </button>
        </form>

        <div className="login-roles-info">
          <header>
            <Icon name="shield" size={13} />
            <span>Role-based station access</span>
          </header>
          <div>
            <span>
              <strong>Administrator</strong> — Full station, configuration, tag CRUD &amp; users
            </span>
            <span>
              <strong>Senior User</strong> — Operational control scoped to assigned plant
            </span>
            <span>
              <strong>Safety Dept</strong> — All-plant alarms, plume map, receptors &amp; reports
            </span>
          </div>
        </div>

        <footer className="login-footer">
          Sessions are stored hashed in Supabase PostgreSQL · HTTP-only cookies
        </footer>
      </div>
    </div>
  );
}

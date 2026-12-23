import { useState } from "react";
import type { FormEvent } from "react";
import { ApiError, evaApi } from "../api/client";
import { Field } from "../components/Field";
import type { SessionResponse } from "./session";

export function LoginPage({
  notice,
  onSignedIn
}: {
  notice?: string;
  onSignedIn: (session: SessionResponse) => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await evaApi.login(email, password);
    } catch (err) {
      setPassword("");
      setError(
        err instanceof ApiError ? err.message : "The server cannot be reached. Try again."
      );
      setSubmitting(false);
      return;
    }
    try {
      // Confirms that the browser kept the session cookie.
      onSignedIn(await evaApi.getSession());
    } catch {
      setError(
        "Your browser did not keep the session. Open this page with the same host name as the server, for example http://localhost:5173."
      );
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <h1>Sign in</h1>
        <p>EVA Procurement Workspace</p>
        {notice ? <p role="status">{notice}</p> : null}
        <form onSubmit={(event) => void submit(event)}>
          <Field label="Email">
            <input
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </Field>
          <Field label="Password">
            <input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </Field>
          {error ? (
            <p className="form-error" role="alert">
              {error}
            </p>
          ) : null}
          <button type="submit" className="auth-submit" disabled={submitting}>
            {submitting ? "Signing in..." : "Sign in"}
          </button>
        </form>
        <p className="auth-hint">Forgot your password? Ask an administrator to reset it.</p>
      </section>
    </main>
  );
}

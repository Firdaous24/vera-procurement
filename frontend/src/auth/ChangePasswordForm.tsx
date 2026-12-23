import { useState } from "react";
import type { FormEvent } from "react";
import { evaApi } from "../api/client";
import { Field } from "../components/Field";
import type { SessionResponse } from "./session";

export function ChangePasswordForm({
  onChanged
}: {
  onChanged: (session: SessionResponse) => void;
}) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (next !== confirmation) {
      setError("The two new passwords are different.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      onChanged(await evaApi.changePassword(current, next));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to change the password.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="auth-form" onSubmit={(event) => void submit(event)}>
      <Field label="Current password">
        <input
          type="password"
          autoComplete="current-password"
          required
          value={current}
          onChange={(event) => setCurrent(event.target.value)}
        />
      </Field>
      <Field label="New password (12 characters minimum)">
        <input
          type="password"
          autoComplete="new-password"
          required
          minLength={12}
          maxLength={128}
          value={next}
          onChange={(event) => setNext(event.target.value)}
        />
      </Field>
      <Field label="Confirm new password">
        <input
          type="password"
          autoComplete="new-password"
          required
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
        />
      </Field>
      {error ? (
        <p className="form-error" role="alert">
          {error}
        </p>
      ) : null}
      <button type="submit" className="auth-submit" disabled={submitting}>
        {submitting ? "Saving..." : "Change password"}
      </button>
    </form>
  );
}

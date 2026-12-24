import { useState } from "react";
import type { FormEvent } from "react";
import { evaApi } from "../api/client";
import { Icon } from "../design/Icon";
import { Button } from "../design/ui";
import { texts } from "../texts";
import { errorText } from "../utils/format";
import type { SessionResponse } from "./session";

const t = texts.account;

export function ChangePasswordForm({ onChanged }: { onChanged: (session: SessionResponse) => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (next !== confirmation) {
      setError(t.different);
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      onChanged(await evaApi.changePassword(current, next));
      setCurrent("");
      setNext("");
      setConfirmation("");
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="form" onSubmit={(event) => void submit(event)}>
      <label className="field">
        {t.current}
        <input
          type="password"
          autoComplete="current-password"
          required
          value={current}
          onChange={(event) => setCurrent(event.target.value)}
        />
      </label>
      <label className="field">
        {t.next}
        <input
          type="password"
          autoComplete="new-password"
          required
          minLength={12}
          maxLength={128}
          value={next}
          onChange={(event) => setNext(event.target.value)}
        />
      </label>
      <label className="field">
        {t.confirm}
        <input
          type="password"
          autoComplete="new-password"
          required
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
        />
      </label>
      {error ? (
        <p className="feedback wrong" role="alert">
          <Icon name="alert" />
          {error}
        </p>
      ) : null}
      <Button type="submit" busy={submitting}>
        {submitting ? t.changing : t.change}
      </Button>
    </form>
  );
}

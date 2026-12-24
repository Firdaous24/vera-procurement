import { useState } from "react";
import type { FormEvent } from "react";
import { evaApi } from "../api/client";
import { Icon } from "../design/Icon";
import { Button } from "../design/ui";
import { texts } from "../texts";
import { errorText } from "../utils/format";
import { AuthScreen } from "./AuthScreen";
import type { SessionResponse } from "./session";

const t = texts.login;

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
    } catch (reason) {
      setPassword("");
      setError(errorText(reason));
      setSubmitting(false);
      return;
    }
    try {
      // Confirms that the browser kept the session cookie.
      onSignedIn(await evaApi.getSession());
    } catch {
      setError(t.cookie);
      setSubmitting(false);
    }
  }

  return (
    <AuthScreen title={t.title} intro={t.intro} mood={submitting ? "think" : "rest"}>
      {notice ? (
        <p className="notice" role="status">
          {notice}
        </p>
      ) : null}
      <form className="form" onSubmit={(event) => void submit(event)}>
        <label className="field">
          {t.email}
          <input
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        <label className="field">
          {t.password}
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        {error ? (
          <p className="feedback wrong" role="alert">
            <Icon name="alert" />
            {error}
          </p>
        ) : null}
        <Button type="submit" busy={submitting}>
          {submitting ? t.submitting : t.submit}
        </Button>
      </form>
      <p className="quiet">{t.forgotten}</p>
    </AuthScreen>
  );
}

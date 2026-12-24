import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { evaApi } from "../../api/client";
import type { WorkspaceUser } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import type { EVARole } from "../../auth/session";
import { showMessage } from "../../design/toastStore";
import { Button, Dialog, Failure, Skeleton } from "../../design/ui";
import { PageHead } from "../../design/Vera";
import { texts } from "../../texts";
import { errorText, formatMoment } from "../../utils/format";
import "./users.css";

const t = texts.users;
const allRoles = Object.keys(texts.roles) as EVARole[];

type Credential = { email: string; password: string };

export function UsersPage() {
  const own = useAuth().user_id;
  const [users, setUsers] = useState<WorkspaceUser[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [opened, setOpened] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [credential, setCredential] = useState<Credential | null>(null);

  const load = useCallback(async () => {
    try {
      setUsers((await evaApi.getUsers()).users);
      setLoadError(null);
    } catch (reason) {
      setLoadError(errorText(reason));
    }
  }, []);
  useEffect(() => void load(), [load]);

  const active = users?.filter((user) => user.is_active) ?? [];
  const user = users?.find((item) => item.user_id === opened);
  const sentence = loadError
    ? t.unreachable
    : users
      ? t.sentence(active.length, active.filter((item) => item.must_change_password).length)
      : t.loading;

  function showPassword(value: Credential) {
    setCreating(false);
    setOpened(null);
    setCredential(value);
    void load();
  }

  return (
    <div className="v page users">
      <PageHead title={t.title} mood={!users && !loadError ? "think" : "rest"} sentence={sentence}>
        <Button icon="plus" onClick={() => setCreating(true)}>
          {t.create}
        </Button>
      </PageHead>
      <section className="sheet" tabIndex={0} aria-label={t.list}>
        {loadError ? (
          <Failure title={t.failed} message={loadError} onRetry={() => void load()} />
        ) : !users ? (
          <Skeleton />
        ) : (
          <table className="stack">
            <caption className="sr">{t.title}</caption>
            <thead>
              <tr>
                {t.columns.map((column) => (
                  <th key={column} scope="col">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {users.map((item) => (
                <tr key={item.user_id} onClick={() => setOpened(item.user_id)}>
                  <td>
                    <button
                      type="button"
                      className="opens"
                      onClick={(event) => {
                        event.stopPropagation();
                        setOpened(item.user_id);
                      }}
                    >
                      {item.display_name}
                    </button>
                    {item.user_id === own ? <span className="quiet"> ({t.you})</span> : null}
                    <small>{item.email}</small>
                  </td>
                  <td data-label={t.columns[1]}>{item.roles.map((role) => texts.roles[role]).join(", ")}</td>
                  <td data-label={t.columns[2]}>
                    <span className={item.is_active && !item.must_change_password ? "tag good" : "tag"}>{stateOf(item)}</span>
                  </td>
                  <td data-label={t.columns[3]}>{item.last_login_at ? formatMoment(item.last_login_at) : t.never}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      {user ? (
        <AccountSheet
          key={user.user_id}
          user={user}
          own={user.user_id === own}
          onClose={() => setOpened(null)}
          onChanged={load}
          onPassword={showPassword}
        />
      ) : null}
      {creating ? <CreateDialog onClose={() => setCreating(false)} onCreated={showPassword} /> : null}
      {credential ? <PasswordDialog {...credential} onClose={() => setCredential(null)} /> : null}
    </div>
  );
}

function stateOf(user: WorkspaceUser): string {
  if (!user.is_active) return t.states.inactive;
  return user.must_change_password ? t.states.waiting : t.states.active;
}

/** Run one change at a time, and keep what the server refused. */
function useChange() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(change: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await change();
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy(false);
    }
  }
  const problem = error ? (
    <p className="feedback wrong" role="alert">
      {error}
    </p>
  ) : null;
  return { busy, problem, run, forget: () => setError("") };
}

function AccountSheet({
  user,
  own,
  onClose,
  onChanged,
  onPassword
}: {
  user: WorkspaceUser;
  own: boolean;
  onClose: () => void;
  onChanged: () => Promise<void>;
  onPassword: (value: Credential) => void;
}) {
  const [roles, setRoles] = useState(user.roles);
  const [asking, setAsking] = useState<"reset" | "deactivate" | null>(null);
  const { busy, problem, run, forget } = useChange();
  const changed = roles.length !== user.roles.length || roles.some((role) => !user.roles.includes(role));

  function setActive(is_active: boolean) {
    void run(async () => {
      await evaApi.updateUser(user.user_id, { is_active });
      showMessage(is_active ? t.reactivated : t.deactivated);
      setAsking(null);
      await onChanged();
    });
  }

  if (asking) {
    const reset = asking === "reset";
    return (
      <Dialog
        title={reset ? t.resetTitle : t.deactivateTitle}
        onClose={() => {
          forget();
          setAsking(null);
        }}
      >
        <div className="form">
          <p>{reset ? t.resetDetail(user.display_name) : t.deactivateDetail(user.display_name)}</p>
          {problem}
          <div className="actions">
            <Button
              small
              icon={null}
              busy={busy}
              onClick={() =>
                reset
                  ? void run(async () => {
                      const { temporary_password } = await evaApi.resetUserPassword(user.user_id);
                      onPassword({ email: user.email, password: temporary_password });
                    })
                  : setActive(false)
              }
            >
              {reset ? t.reset : t.deactivate}
            </Button>
            <button
              type="button"
              className="link"
              onClick={() => {
                forget();
                setAsking(null);
              }}
            >
              {t.cancel}
            </button>
          </div>
        </div>
      </Dialog>
    );
  }

  return (
    <Dialog side title={user.display_name} onClose={onClose}>
      <div className="form">
        <dl className="facts">
          <dt>{t.email}</dt>
          <dd>{user.email}</dd>
          <dt>{t.columns[2]}</dt>
          <dd>{stateOf(user)}</dd>
          <dt>{t.columns[3]}</dt>
          <dd>{user.last_login_at ? formatMoment(user.last_login_at) : t.never}</dd>
          {own ? (
            <>
              <dt>{t.roles}</dt>
              <dd>{user.roles.map((role) => texts.roles[role]).join(", ")}</dd>
            </>
          ) : null}
        </dl>
        {own ? (
          <p className="notice">{t.ownAccount}</p>
        ) : (
          <>
            <form
              className="form"
              onSubmit={(event) => {
                event.preventDefault();
                void run(async () => {
                  await evaApi.updateUser(user.user_id, { roles });
                  showMessage(t.rolesSaved);
                  await onChanged();
                });
              }}
            >
              <RoleChoices selected={roles} disabled={busy} onChange={setRoles} />
              {problem}
              <Button small type="submit" icon="check" busy={busy} disabled={!changed || !roles.length}>
                {t.saveRoles}
              </Button>
            </form>
            <div>
              <h3 className="title">{t.access}</h3>
              <div className="actions">
                {user.is_active ? (
                  <>
                    <button type="button" className="link" disabled={busy} onClick={() => setAsking("reset")}>
                      {t.reset}
                    </button>
                    <button type="button" className="link danger" disabled={busy} onClick={() => setAsking("deactivate")}>
                      {t.deactivate}
                    </button>
                  </>
                ) : (
                  <button type="button" className="link" disabled={busy} onClick={() => setActive(true)}>
                    {t.reactivate}
                  </button>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}

function CreateDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (value: Credential) => void }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [roles, setRoles] = useState<EVARole[]>(["buyer"]);
  const { busy, problem, run } = useChange();

  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      const created = await evaApi.createUser({ email, display_name: name, roles });
      onCreated({ email: created.user.email, password: created.temporary_password });
    });
  }

  return (
    <Dialog title={t.create} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <label className="field">
          {t.name}
          <input required maxLength={100} autoComplete="off" value={name} onChange={(event) => setName(event.target.value)} />
        </label>
        <label className="field">
          {t.email}
          <input type="email" required autoComplete="off" value={email} onChange={(event) => setEmail(event.target.value)} />
        </label>
        <RoleChoices selected={roles} disabled={busy} onChange={setRoles} />
        {problem}
        <Button type="submit" icon="check" busy={busy} disabled={!roles.length}>
          {t.create}
        </Button>
      </form>
    </Dialog>
  );
}

function RoleChoices({
  selected,
  disabled,
  onChange
}: {
  selected: EVARole[];
  disabled: boolean;
  onChange: (roles: EVARole[]) => void;
}): ReactNode {
  return (
    <fieldset className="roles" disabled={disabled}>
      <legend>{t.roles}</legend>
      {allRoles.map((role) => (
        <label key={role}>
          <input
            type="checkbox"
            aria-label={texts.roles[role]}
            checked={selected.includes(role)}
            onChange={() => onChange(selected.includes(role) ? selected.filter((item) => item !== role) : [...selected, role])}
          />
          {texts.roles[role]}
          <small>{t.roleHints[role]}</small>
        </label>
      ))}
      {selected.length ? null : (
        <p className="feedback wrong" role="alert">
          {t.needRole}
        </p>
      )}
    </fieldset>
  );
}

function PasswordDialog({ email, password, onClose }: Credential & { onClose: () => void }) {
  const [copied, setCopied] = useState<boolean | null>(null);
  return (
    <Dialog title={t.passwordTitle} onClose={onClose}>
      <div className="form">
        <p>{t.passwordFor(email)}</p>
        <code className="password">{password}</code>
        <p className="quiet">{t.passwordOnce}</p>
        <p className={copied === false ? "feedback wrong" : "feedback"} role="status">
          {copied === null ? "" : copied ? t.copied : t.copyFailed}
        </p>
        <div className="actions">
          <Button
            small
            icon={null}
            onClick={() =>
              void Promise.resolve()
                .then(() => navigator.clipboard.writeText(password))
                .then(() => setCopied(true))
                .catch(() => setCopied(false))
            }
          >
            {t.copy}
          </Button>
          <button type="button" className="link" onClick={onClose}>
            {t.done}
          </button>
        </div>
      </div>
    </Dialog>
  );
}

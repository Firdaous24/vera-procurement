import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { evaApi } from "../../api/client";
import type { WorkspaceUser } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { ROLE_LABELS } from "../../auth/session";
import type { EVARole } from "../../auth/session";
import { DataTable } from "../../components/DataTable";
import { ErrorState } from "../../components/ErrorState";
import { Field } from "../../components/Field";
import { LoadingState } from "../../components/LoadingState";
import { PageHeader } from "../../components/PageHeader";

const allRoles = Object.keys(ROLE_LABELS) as EVARole[];

export function UsersPage() {
  const currentUser = useAuth();
  const [users, setUsers] = useState<WorkspaceUser[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [credential, setCredential] = useState<{ email: string; password: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setUsers((await evaApi.getUsers()).users);
      setLoadError(null);
    } catch (err) {
      setLoadError(messageOf(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(operation: () => Promise<void>): Promise<boolean> {
    setBusy(true);
    setError(null);
    setCredential(null);
    try {
      await operation();
      await load();
      return true;
    } catch (err) {
      setError(messageOf(err));
      return false;
    } finally {
      setBusy(false);
    }
  }

  function toggleRole(user: WorkspaceUser, role: EVARole) {
    const roles = user.roles.includes(role)
      ? user.roles.filter((item) => item !== role)
      : [...user.roles, role];
    void run(async () => {
      await evaApi.updateUser(user.user_id, { roles });
    });
  }

  function resetPassword(user: WorkspaceUser) {
    if (!window.confirm(`Reset the password of ${user.email}? Their sessions will be closed.`)) return;
    void run(async () => {
      const { temporary_password } = await evaApi.resetUserPassword(user.user_id);
      setCredential({ email: user.email, password: temporary_password });
    });
  }

  function toggleActive(user: WorkspaceUser) {
    if (user.is_active && !window.confirm(`Deactivate ${user.email}?`)) return;
    void run(async () => {
      await evaApi.updateUser(user.user_id, { is_active: !user.is_active });
    });
  }

  return (
    <div className="users-page">
      <PageHeader
        title="Users"
        description="Create accounts, assign roles, and reset forgotten passwords."
      />
      {credential ? (
        <section className="state-panel users-credential" role="status">
          <strong>Temporary password for {credential.email}</strong>
          <code>{credential.password}</code>
          <span>
            It is shown only once. Send it through a safe channel; it must be changed at first sign-in.
          </span>
          <button type="button" className="auth-secondary" onClick={() => setCredential(null)}>
            Hide
          </button>
        </section>
      ) : null}
      {error ? (
        <p className="form-error" role="alert">
          {error}
        </p>
      ) : null}
      <CreateUserForm
        busy={busy}
        onCreate={(input) =>
          run(async () => {
            const created = await evaApi.createUser(input);
            setCredential({ email: created.user.email, password: created.temporary_password });
          })
        }
      />
      {loadError ? <ErrorState message={loadError} /> : null}
      {!users && !loadError ? <LoadingState label="Loading users" /> : null}
      {users ? (
        <DataTable
          rows={users}
          getRowKey={(user) => user.user_id}
          columns={[
            {
              header: "User",
              render: (user) => (
                <>
                  <strong>{user.display_name}</strong>
                  <br />
                  {user.email}
                </>
              )
            },
            {
              header: "Roles",
              render: (user) => (
                <RoleChoices
                  label={`Roles of ${user.email}`}
                  selected={user.roles}
                  disabled={busy}
                  onToggle={(role) => toggleRole(user, role)}
                />
              )
            },
            {
              header: "Status",
              render: (user) => {
                if (!user.is_active) return "Inactive";
                return user.must_change_password ? "Password change pending" : "Active";
              }
            },
            {
              header: "Last sign-in",
              render: (user) =>
                user.last_login_at ? new Date(user.last_login_at).toLocaleString() : "Never"
            },
            {
              header: "Actions",
              render: (user) =>
                user.user_id === currentUser.user_id ? (
                  "Your account"
                ) : (
                  <div className="users-actions">
                    <button
                      type="button"
                      className="auth-secondary"
                      disabled={busy}
                      onClick={() => resetPassword(user)}
                    >
                      Reset password
                    </button>
                    <button
                      type="button"
                      className="auth-secondary"
                      disabled={busy}
                      onClick={() => toggleActive(user)}
                    >
                      {user.is_active ? "Deactivate" : "Reactivate"}
                    </button>
                  </div>
                )
            }
          ]}
        />
      ) : null}
    </div>
  );
}

function CreateUserForm({
  busy,
  onCreate
}: {
  busy: boolean;
  onCreate: (input: { email: string; display_name: string; roles: EVARole[] }) => Promise<boolean>;
}) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [roles, setRoles] = useState<EVARole[]>(["buyer"]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (await onCreate({ email, display_name: name, roles })) {
      setEmail("");
      setName("");
      setRoles(["buyer"]);
    }
  }

  return (
    <form className="details-panel users-create" onSubmit={(event) => void submit(event)}>
      <Field label="Name">
        <input required maxLength={100} value={name} onChange={(event) => setName(event.target.value)} />
      </Field>
      <Field label="Email">
        <input
          type="email"
          required
          autoComplete="off"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </Field>
      <RoleChoices
        label="Roles of the new user"
        selected={roles}
        disabled={busy}
        onToggle={(role) =>
          setRoles((current) =>
            current.includes(role) ? current.filter((item) => item !== role) : [...current, role]
          )
        }
      />
      <button type="submit" className="auth-submit" disabled={busy || roles.length === 0}>
        Create user
      </button>
    </form>
  );
}

function RoleChoices({
  label,
  selected,
  disabled,
  onToggle
}: {
  label: string;
  selected: EVARole[];
  disabled: boolean;
  onToggle: (role: EVARole) => void;
}) {
  return (
    <div className="users-roles" role="group" aria-label={label}>
      {allRoles.map((role) => (
        <label key={role}>
          <input
            type="checkbox"
            checked={selected.includes(role)}
            disabled={disabled}
            onChange={() => onToggle(role)}
          />
          {ROLE_LABELS[role]}
        </label>
      ))}
    </div>
  );
}

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "The operation failed.";
}

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { evaApi } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import type { Mood } from "../../design/Vera";
import { PageHead } from "../../design/Vera";
import { showMessage } from "../../design/toastStore";
import { Blank, Button, ButtonLink, Dialog, DueTag, Failure, Skeleton } from "../../design/ui";
import { texts } from "../../texts";
import type { ActionItem, ActionList, TenderActionAuditEvent, TenderActionState } from "../../types/api";
import { errorText, formatDay, formatMoment } from "../../utils/format";
import { actionHistory, actionName } from "../journal/history";
import { Timeline } from "../journal/Timeline";
import { assigneeOf } from "./assignee";
import "./actions.css";

const t = texts.actions;

type Data = { action: ActionItem | null; people: ActionList["people"]; events: TenderActionAuditEvent[] };
type Operation = "acknowledge" | "start" | "assign" | "resolve" | "dismiss";

const reached: Record<TenderActionState, number> = { open: 0, acknowledged: 1, in_progress: 2, resolved: 3, dismissed: 3 };

export function ActionPage() {
  const { actionId = "" } = useParams();
  const from = (useLocation().state as { from?: string } | null)?.from;
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mood, setMood] = useState<Mood>("rest");

  const load = useCallback(async () => {
    try {
      const list = await evaApi.getActions({ action_id: actionId });
      const [action] = list.actions;
      const events = action ? (await evaApi.getActionAudit(actionId)).events : [];
      setData({ action: action ?? null, people: list.people, events });
      setError(null);
    } catch (reason) {
      setError(errorText(reason));
    }
  }, [actionId]);
  useEffect(() => {
    setData(null);
    void load();
  }, [load]);

  const action = data?.action;
  const sentence = error
    ? t.unreachable
    : !data
      ? t.loading
      : !action
        ? `${t.missing}.`
        : action.open
          ? t.about(action.title ?? action.tender_reference)
          : t.closedSentence;
  return (
    <div className="v page action">
      <PageHead title={action || !data ? actionName(actionId) : t.missing} mood={!data && !error ? "think" : mood} sentence={sentence}>
        <Link className="chip" to={{ pathname: "/admin/actions", search: from }}>
          {t.back}
        </Link>
      </PageHead>
      <section className="sheet" aria-label={t.details}>
        {error ? (
          <Failure title={t.failed} message={error} onRetry={() => void load()} />
        ) : !data ? (
          <Skeleton />
        ) : !action ? (
          <Blank alert drawing={false} title={t.missing}>
            {t.missingDetail}
          </Blank>
        ) : (
          <Detail
            action={action}
            data={data}
            onDone={async (operation) => {
              setMood("smile");
              showMessage(t.saved[operation]);
              await load();
            }}
          />
        )}
      </section>
    </div>
  );
}

function Detail({ action, data, onDone }: { action: ActionItem; data: Data; onDone: (done: Operation) => Promise<void> }) {
  const { permissions, email, user_id } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [asking, setAsking] = useState<"assign" | "resolve" | "dismiss" | null>(null);
  const canManage = permissions.includes("action.manage") && action.open;
  const id = action.action_id;

  async function run(operation: Operation, send: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await send();
      setAsking(null);
      await onDone(operation);
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy(false);
    }
  }

  // A decision is taken on its own page; the rest happens in the dossier.
  const decides =
    action.open && ["review_validation", "record_final_decision"].includes(action.action_type) && action.mine && permissions.includes("validation.decide");
  const step = reached[action.state];
  const problem = error ? (
    <p className="feedback wrong" role="alert">
      {error}
    </p>
  ) : null;
  return (
    <>
      <ol className="steps" aria-label={t.stepsLabel}>
        {t.steps.map((name, index) => (
          <li key={name} className={index <= step ? "done" : undefined} aria-current={index === step ? "step" : undefined}>
            {index === 3 && action.state === "dismissed" ? t.states.dismissed : name}
          </li>
        ))}
      </ol>
      <div className="actions">
        {decides ? (
          <ButtonLink to={action.validation_id ? `/approvals?id=${encodeURIComponent(action.validation_id)}` : "/approvals"}>{t.decide}</ButtonLink>
        ) : (
          <ButtonLink to={`/admin/tenders/${encodeURIComponent(action.tender_reference)}`}>{t.openDossier}</ButtonLink>
        )}
        {canManage && step === 0 ? (
          <button
            type="button"
            className="chip"
            disabled={busy}
            onClick={() => void run("acknowledge", () => evaApi.acknowledgeManagedAction(id, { acknowledged_by: email ?? user_id }))}
          >
            {t.take}
          </button>
        ) : null}
        {canManage && step === 1 ? (
          <button type="button" className="chip" disabled={busy} onClick={() => void run("start", () => evaApi.startManagedAction(id))}>
            {t.start}
          </button>
        ) : null}
        {canManage
          ? (["assign", "resolve", "dismiss"] as const).map((name) => (
              <button key={name} type="button" className="link" disabled={busy} onClick={() => setAsking(name)}>
                {t[name]}
              </button>
            ))
          : null}
      </div>
      {asking ? null : problem}
      {action.open ? <p className="quiet">{canManage || decides ? t.closesItself : t.readOnly}</p> : null}
      <div className="parts">
        <section>
          <h2 className="title">{t.details}</h2>
          <dl className="facts">
            <dt>{t.facts.dossier}</dt>
            <dd>
              {action.title ?? texts.registry.untitled}, {action.tender_reference}
            </dd>
            <dt>{t.facts.assignee}</dt>
            <dd>
              {assigneeOf(action)}
              {action.assigned_automatically ? <div className="quiet">{t.automatic}</div> : null}
            </dd>
            <dt>{t.facts.priority}</dt>
            <dd>{t.priorities[action.priority]}</dd>
            <dt>{t.facts.due}</dt>
            <dd>
              {action.open || !action.due_at ? <DueTag {...action} /> : null}
              {action.due_at ? <div>{formatDay(action.due_at)}</div> : null}
            </dd>
            <dt>{t.facts.created}</dt>
            <dd>{formatMoment(action.created_at)}</dd>
            <dt>{t.facts.updated}</dt>
            <dd>{formatMoment(action.updated_at)}</dd>
            {action.resolution_note ? (
              <>
                <dt>{t.facts.note}</dt>
                <dd>{action.resolution_note}</dd>
              </>
            ) : null}
          </dl>
        </section>
        <section>
          <h2 className="title">{t.history}</h2>
          {data.events.length ? (
            <Timeline items={actionHistory(data.events).map((item) => ({ ...item, subject: undefined }))} />
          ) : (
            <p className="quiet">{t.noHistory}</p>
          )}
        </section>
      </div>
      {asking === "assign" ? (
        <AssignDialog
          action={action}
          people={data.people}
          busy={busy}
          problem={problem}
          onClose={() => setAsking(null)}
          onSave={(request) => run("assign", () => evaApi.assignManagedAction(id, request))}
        />
      ) : null}
      {asking === "resolve" || asking === "dismiss" ? (
        <CloseDialog
          kind={asking}
          busy={busy}
          problem={problem}
          onClose={() => setAsking(null)}
          onSave={(resolution_note) =>
            run(asking, () =>
              asking === "resolve"
                ? evaApi.resolveManagedAction(id, { resolution_note })
                : evaApi.dismissManagedAction(id, { resolution_note })
            )
          }
        />
      ) : null}
    </>
  );
}

type DialogProps = { busy: boolean; problem: React.ReactNode; onClose: () => void };

function CloseDialog({ kind, busy, problem, onClose, onSave }: DialogProps & { kind: "resolve" | "dismiss"; onSave: (note: string) => Promise<void> }) {
  const [note, setNote] = useState("");
  const words =
    kind === "resolve"
      ? { title: t.resolveTitle, detail: t.resolveDetail, button: t.confirmResolve }
      : { title: t.dismissTitle, detail: t.dismissDetail, button: t.confirmDismiss };
  return (
    <Dialog title={words.title} onClose={onClose}>
      <form className="form" onSubmit={(event) => submit(event, () => onSave(note.trim()))}>
        <p>{words.detail}</p>
        <label className="field">
          {t.note}
          <textarea rows={3} maxLength={2000} required value={note} onChange={(event) => setNote(event.target.value)} />
        </label>
        {problem}
        <Buttons label={words.button} busy={busy} disabled={!note.trim()} onClose={onClose} />
      </form>
    </Dialog>
  );
}

function AssignDialog({
  action,
  people,
  busy,
  problem,
  onClose,
  onSave
}: DialogProps & {
  action: ActionItem;
  people: ActionList["people"];
  onSave: (request: { assigned_to: string; assigned_role: string }) => Promise<void>;
}) {
  const current = people.find((person) => person.name === action.assigned_name);
  const [choice, setChoice] = useState(
    current ? `person:${current.user_id}` : action.assigned_role ? `role:${action.assigned_role}` : ""
  );
  const [kind, ...rest] = choice.split(":");
  const value = rest.join(":");
  return (
    <Dialog title={t.assignTitle} onClose={onClose}>
      <form
        className="form"
        onSubmit={(event) =>
          submit(event, () =>
            // An empty text takes the previous choice away.
            onSave({ assigned_to: kind === "person" ? value : "", assigned_role: kind === "role" ? value : "" })
          )
        }
      >
        <label className="field">
          {t.assignTo}
          <select value={choice} onChange={(event) => setChoice(event.target.value)}>
            <option value="" disabled>
              {t.choose}
            </option>
            <optgroup label={t.people}>
              {people.map((person) => (
                <option key={person.user_id} value={`person:${person.user_id}`}>
                  {person.name}
                </option>
              ))}
            </optgroup>
            <optgroup label={t.teams}>
              {(["buyer", "validator"] as const).map((role) => (
                <option key={role} value={`role:${role}`}>
                  {t.role(texts.roles[role])}
                </option>
              ))}
            </optgroup>
          </select>
        </label>
        {problem}
        <Buttons label={t.confirmAssign} busy={busy} disabled={!choice} onClose={onClose} />
      </form>
    </Dialog>
  );
}

function submit(event: FormEvent, save: () => Promise<void>) {
  event.preventDefault();
  void save();
}

function Buttons({ label, busy, disabled, onClose }: { label: string; busy: boolean; disabled: boolean; onClose: () => void }) {
  return (
    <div className="actions">
      <Button small type="submit" icon="check" busy={busy} disabled={disabled}>
        {label}
      </Button>
      <button type="button" className="link" onClick={onClose}>
        {t.cancel}
      </button>
    </div>
  );
}

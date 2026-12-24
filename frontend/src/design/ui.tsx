import { useContext, useEffect, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { texts } from "../texts";
import { formatDaysFromNow } from "../utils/format";
import { HeaderSlot } from "./headerSlot";
import { Icon, type IconName } from "./Icon";

/** The main action of a screen. While it works it stays in place and says so. */
export function Button({
  busy = false,
  icon = "go",
  small = false,
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { busy?: boolean; icon?: IconName | null; small?: boolean }) {
  return (
    <button {...rest} type={type} className={small ? "btn small" : "btn"} disabled={disabled || busy} aria-busy={busy || undefined}>
      {busy ? <Dots /> : null}
      {children}
      {!busy && icon ? <Icon name={icon} /> : null}
    </button>
  );
}

export function ButtonLink({ to, small = false, children }: { to: string; small?: boolean; children: ReactNode }) {
  return (
    <Link to={to} className={small ? "btn small" : "btn"}>
      {children}
      <Icon name="go" />
    </Link>
  );
}

export function Dots() {
  return (
    <span className="dots" aria-hidden="true">
      <i />
      <i />
      <i />
    </span>
  );
}

/** When the action in progress is due: today, late, or nothing expected. */
export function DueTag({ due_at, late, done = false }: { due_at: string | null; late: boolean; done?: boolean }) {
  if (done)
    return (
      <span className="tag good">
        <Icon name="check" size={16} />
        {texts.due.done}
      </span>
    );
  if (!due_at) return <span className="tag">{texts.due.none}</span>;
  const when = formatDaysFromNow(due_at);
  const soon = !late && new Date(due_at).getTime() - Date.now() < 2 * 86_400_000;
  return (
    <span className={late ? "tag late" : soon ? "tag soon" : "tag"} title={texts.due.hint}>
      {late || soon ? <Icon name={late ? "alert" : "clock"} size={16} /> : null}
      {late ? texts.due.late(when) : when.charAt(0).toUpperCase() + when.slice(1)}
    </span>
  );
}

/** A window over the page, or a sheet on its side. Escape and the backdrop close it. */
export function Dialog({
  title,
  side = false,
  onClose,
  children
}: {
  title: string;
  side?: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current;
    const before = document.activeElement as HTMLElement | null;
    if (dialog && !dialog.open) dialog.showModal();
    return () => {
      dialog?.close();
      // Give the focus back to the button that opened the window, if it is still there.
      if (before?.isConnected) before.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={ref}
      className={side ? "side" : undefined}
      aria-labelledby={id}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="dialog-head">
        <h2 id={id} tabIndex={-1}>
          {title}
        </h2>
        <button type="button" className="round" aria-label={texts.common.close} onClick={onClose}>
          <Icon name="cross" />
        </button>
      </div>
      {children}
    </dialog>
  );
}

export function Skeleton({ lines = 6, label = texts.common.loading }: { lines?: number; label?: string }) {
  return (
    <div className="skeleton" role="status">
      <span className="sr">{label}</span>
      {Array.from({ length: lines }, (_, index) => (
        <i key={index} />
      ))}
    </div>
  );
}

/** Nothing to show, or something that failed: say which, and offer a way out. */
export function Blank({
  title,
  children,
  drawing = true,
  action,
  alert = false
}: {
  title: string;
  children?: ReactNode;
  drawing?: boolean;
  action?: ReactNode;
  alert?: boolean;
}) {
  return (
    <div className="blank" role={alert ? "alert" : undefined}>
      {drawing ? <Drawing /> : null}
      <h2>{title}</h2>
      {children ? <p>{children}</p> : null}
      {action}
    </div>
  );
}

export function Failure({ title, message, onRetry }: { title: string; message: string; onRetry?: () => void }) {
  return (
    <Blank
      alert
      drawing={false}
      title={title}
      action={onRetry ? <Button onClick={onRetry}>{texts.common.retry}</Button> : undefined}
    >
      {message}
    </Blank>
  );
}

function Drawing() {
  return (
    <svg viewBox="0 0 170 120" aria-hidden="true">
      <path
        d="M10 104a75 75 0 01150 0"
        fill="none"
        stroke="var(--track)"
        strokeWidth="2.5"
        strokeDasharray="1 9"
        strokeLinecap="round"
      />
      <g stroke="var(--edge)" strokeWidth="2">
        <rect x="38" y="48" width="58" height="62" rx="9" fill="var(--hollow)" transform="rotate(-8 67 79)" />
        <rect x="70" y="42" width="58" height="68" rx="9" fill="var(--surface)" transform="rotate(5 99 76)" />
      </g>
      <path d="M84 62l30 3M83 75l30 3M82 88l18 2" stroke="var(--track)" strokeWidth="5" strokeLinecap="round" />
      <circle cx="124" cy="38" r="14" fill="var(--main)" />
      <path d="M118 38l4 4 8-8" fill="none" stroke="var(--on-main)" strokeWidth="3" strokeLinecap="round" />
      <circle cx="26" cy="50" r="5" fill="var(--sky)" />
    </svg>
  );
}

export type SavePhase = "saving" | "saved" | "failed";

/** What really happened to the last change. "Saved" needs the server's answer. */
export function SaveState({
  phase,
  text,
  onRetry
}: {
  phase: SavePhase;
  text?: string;
  onRetry?: () => void;
}) {
  return (
    <div className={`save-state ${phase === "saved" ? "fresh" : phase}`} role="status">
      {phase === "saving" ? <Dots /> : <Icon name={phase === "saved" ? "check" : "alert"} size={18} />}
      <span>{text ?? texts.save[phase]}</span>
      {phase === "failed" && onRetry ? (
        <button type="button" onClick={onRetry}>
          {texts.common.retry}
        </button>
      ) : null}
    </div>
  );
}

/** Place something in the header of the application, such as a save state. */
export function InHeader({ children }: { children: ReactNode }) {
  const slot = useContext(HeaderSlot);
  if (slot === undefined) return <>{children}</>;
  return slot ? createPortal(children, slot) : null;
}

export function Pages({ page, pages, onChange }: { page: number; pages: number; onChange: (page: number) => void }) {
  if (pages <= 1) return null;
  return (
    <nav className="actions" aria-label={texts.common.pages}>
      <button type="button" className="chip" disabled={page <= 1} onClick={() => onChange(page - 1)}>
        {texts.common.previous}
      </button>
      <span className="quiet">{texts.common.page(page, pages)}</span>
      <button type="button" className="chip" disabled={page >= pages} onClick={() => onChange(page + 1)}>
        {texts.common.next}
      </button>
    </nav>
  );
}

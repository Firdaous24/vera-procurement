import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { evaApi } from "../api/client";
import { usePermission } from "../auth/AuthContext";
import { DueTag } from "../design/ui";
import { Icon } from "../design/Icon";
import { showMessage } from "../design/toastStore";
import { texts } from "../texts";
import type { Reminder } from "../types/api";
import { Popover } from "./Popover";

const t = texts.reminders;
const PAUSE = 5 * 60_000;
const SHOWN = 6;

const labelOf = (item: Reminder) => texts.actions.kinds[item.action_type] ?? item.action_type;

/** What the reader must do within a day, on every page. A reminder leaves once the action is done. */
export function Reminders() {
  const { pathname } = useLocation();
  const decides = usePermission("validation.decide");
  const [found, setFound] = useState<{ reminders: Reminder[]; late_count: number } | null>(null);
  const [failed, setFailed] = useState(false);
  const known = useRef<Set<string> | null>(null);

  useEffect(() => {
    let current = true;
    const read = () => {
      if (document.visibilityState === "hidden") return;
      evaApi
        .getReminders()
        .then((reply) => {
          if (!current) return;
          setFailed(false);
          setFound(reply);
          const added = known.current && reply.reminders.find((item) => !known.current!.has(item.action_id));
          if (added) showMessage(t.added(labelOf(added), added.tender_reference));
          known.current = new Set(reply.reminders.map((item) => item.action_id));
        })
        .catch(() => current && setFailed(true));
    };
    read();
    const timer = window.setInterval(read, PAUSE);
    document.addEventListener("visibilitychange", read);
    return () => {
      current = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", read);
    };
    // Read again on each page: what was just done must leave the list.
  }, [pathname]);

  const items = found?.reminders ?? [];
  const late = found?.late_count ?? 0;
  const address = (item: Reminder) =>
    item.validation_id && decides && ["review_validation", "record_final_decision"].includes(item.action_type)
      ? `/approvals?id=${encodeURIComponent(item.validation_id)}`
      : `/admin/actions/${encodeURIComponent(item.action_id)}`;
  return (
    <Popover
      className="round reminders-button"
      name={failed ? t.unavailable : !found ? t.title : t.button(items.length, late)}
      label={
        <>
          <Icon name="bell" />
          {failed ? <b aria-hidden="true">!</b> : items.length ? <b aria-hidden="true">{items.length}</b> : null}
        </>
      }
    >
      <div className="reminders">
        <p>
          <strong>{t.title}</strong>
        </p>
        {failed ? <p>{t.unreachable}</p> : items.length ? null : <p>{found ? t.none : texts.common.loading}</p>}
        {items.slice(0, SHOWN).map((item) => (
          <Link key={item.action_id} to={address(item)}>
            <span>
              {labelOf(item)}
              <small>{[item.title, item.tender_reference].filter(Boolean).join(", ")}</small>
            </span>
            <DueTag due_at={item.due_at} late={item.late} />
          </Link>
        ))}
        {items.length > SHOWN ? <Link to="/admin/actions">{t.more(items.length - SHOWN)}</Link> : null}
      </div>
    </Popover>
  );
}

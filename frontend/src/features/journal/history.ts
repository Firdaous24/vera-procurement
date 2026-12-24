import { texts } from "../../texts";
import type { TenderActionAuditEvent } from "../../types/api";

export type HistoryItem = { id: string; label: string; subject?: string; at: string; who: string; note?: string };

/** The kind of an action, from its identifier: "AO-2026-001:review_validation". */
export function actionName(actionId: string): string {
  const kind = actionId.slice(actionId.lastIndexOf(":") + 1);
  return texts.actions.kinds[kind] ?? kind.replaceAll("_", " ");
}

const reopened: Record<string, string> = { in_progress: "action_started", open: "action_reopened" };

/** The events of actions, in French. A change of state already told by its own event is told once. */
export function actionHistory(events: TenderActionAuditEvent[]): HistoryItem[] {
  const created = new Set<string>();
  return events.flatMap((event) => {
    if (event.event_type === "action_generated") {
      // Two pages read at the same moment may each record the creation: it happened once.
      if (created.has(event.action_id)) return [];
      created.add(event.action_id);
    }
    const state = event.event_type === "state_changed" ? String(event.payload.new_state) : null;
    if (state && !reopened[state]) return [];
    const type = state ? reopened[state] : event.event_type;
    const note = event.payload.resolution_note;
    return {
      id: event.audit_event_id,
      label: texts.events[type] ?? type,
      subject: actionName(event.action_id),
      at: event.created_at,
      who: author(event.performed_by),
      note: typeof note === "string" && note ? note : undefined
    };
  });
}

export function author(name: unknown): string {
  return typeof name === "string" && name && name !== "system" ? texts.tender.by(name) : texts.tender.automatic;
}

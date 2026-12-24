import { texts } from "../../texts";
import type { Dossier, HomeTask } from "../../types/api";
import { formatDay } from "../../utils/format";

/** Where a dossier opens: its full page, or its interview before it is saved. */
export function dossierPath(dossier: Pick<Dossier, "tender_reference" | "session_id" | "saved_as_tender">): string {
  if (!dossier.saved_as_tender && dossier.session_id) return interviewPath(dossier.session_id);
  return `/admin/tenders/${encodeURIComponent(dossier.tender_reference)}`;
}

function interviewPath(sessionId: string): string {
  return `/assistant?dossier=${encodeURIComponent(sessionId)}`;
}

const interviewKinds = ["resume_interview", "review_document", "correct_document", "save_tender"];

/** The words and the link of a task. The server only sends its kind. */
export function taskView(task: HomeTask): {
  title: string;
  subject: string;
  reason: string;
  button: string;
  path: string;
} {
  const [title, reason, button] = texts.tasks[task.kind] ?? texts.tasks.decide_other;
  const service = task.kind === "reconnect" ? task.id.split(":")[1] : null;
  const subject = service
    ? texts.connections.services[service as keyof typeof texts.connections.services]
    : task.title ?? task.tender_reference ?? texts.task.untitled;
  const waiting =
    task.since && task.kind !== "resume_interview"
      ? ` ${texts.task.waitingSince(formatDay(task.since))}`
      : "";
  return { title, subject, reason: `${reason}${waiting}`, button, path: pathOf(task) };
}

function pathOf(task: HomeTask): string {
  if (task.kind === "reconnect") return "/admin/connections";
  if (task.kind === "renew_access") return "/admin/users";
  if (task.validation_id) return `/approvals?id=${encodeURIComponent(task.validation_id)}`;
  if (task.session_id && interviewKinds.includes(task.kind)) return interviewPath(task.session_id);
  return `/admin/tenders/${encodeURIComponent(task.tender_reference ?? "")}`;
}

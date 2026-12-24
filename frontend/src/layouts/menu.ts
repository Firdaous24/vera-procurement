import type { EVARole } from "../auth/session";
import { texts } from "../texts";

export type MenuEntry = { label: string; path: string };

const t = texts.menu;
const entries = {
  home: { label: t.home, path: "/" },
  approvals: { label: t.approvals, path: "/approvals" },
  tenders: { label: t.tenders, path: "/admin/tenders" },
  assistant: { label: t.assistant, path: "/assistant" },
  actions: { label: t.actions, path: "/admin/actions" },
  users: { label: t.users, path: "/admin/users" },
  connections: { label: t.connections, path: "/admin/connections" },
  journal: { label: t.journal, path: "/admin/audit" }
};
type Name = keyof typeof entries;

const byRole: Record<EVARole, Name[]> = {
  buyer: ["home", "tenders", "assistant", "actions"],
  validator: ["home", "approvals", "tenders", "journal"],
  admin: ["home", "users", "connections", "tenders", "journal"]
};
const order: Name[] = ["home", "approvals", "tenders", "assistant", "actions", "users", "connections", "journal"];
const secondary: Name[] = ["users", "connections", "journal"];

/** The menu makes things easy to find. It protects nothing: the server does. */
export function menuFor(roles: EVARole[]): { main: MenuEntry[]; more: MenuEntry[] } {
  const names = roles.length === 1 ? byRole[roles[0]] : order.filter((name) => roles.some((role) => byRole[role].includes(name)));
  const folded = names.length > 5 ? secondary : [];
  return {
    main: names.filter((name) => !folded.includes(name)).map((name) => entries[name]),
    more: names.filter((name) => folded.includes(name)).map((name) => entries[name])
  };
}

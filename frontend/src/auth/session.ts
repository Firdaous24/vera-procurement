export type EVARole = "admin" | "procurement_manager" | "procurement_user" | "reviewer";

export type AuthenticatedUser = {
  user_id: string;
  email: string | null;
  username: string | null;
  display_name: string;
  role_label: string;
  initials: string;
  roles: EVARole[];
  permissions: string[];
  development_only: boolean;
};

const permissionsByRole: Record<EVARole, string[]> = {
  admin: [
    "admin.access",
    "tender.create",
    "tender.manage",
    "supplier.assign",
    "supplier.view",
    "supplier.evaluate",
    "validation.decide",
    "workflow.start",
    "workflow.resume",
    "action.manage"
  ],
  procurement_manager: [
    "tender.create",
    "tender.manage",
    "supplier.assign",
    "supplier.view",
    "supplier.evaluate",
    "validation.decide",
    "workflow.start",
    "workflow.resume",
    "action.manage"
  ],
  procurement_user: ["tender.create", "supplier.view"],
  reviewer: ["supplier.view", "validation.decide"]
};

export const defaultUser: AuthenticatedUser = buildDevelopmentUser();

let activeUser: AuthenticatedUser = defaultUser;

export function setAuthSessionUser(user: AuthenticatedUser): void {
  activeUser = user;
}

export function getAuthSessionUser(): AuthenticatedUser {
  return activeUser;
}

export function getAuthHeaders(): Record<string, string> {
  const user = activeUser;
  return {
    "X-EVA-User-Id": user.user_id,
    "X-EVA-User-Email": user.email ?? "",
    "X-EVA-Username": user.username ?? "",
    "X-EVA-Roles": user.roles.join(",")
  };
}

export function buildDevelopmentUser(): AuthenticatedUser {
  const roles = normalizeRoles(import.meta.env.VITE_EVA_DEV_USER_ROLES ?? "procurement_manager");
  const displayName = import.meta.env.VITE_EVA_DEV_USER_DISPLAY_NAME ?? "Development User";
  const email = clean(import.meta.env.VITE_EVA_DEV_USER_EMAIL) ?? "development.user@eva.local";
  const userId = clean(import.meta.env.VITE_EVA_DEV_USER_ID) ?? "local-development-user";
  const username = clean(import.meta.env.VITE_EVA_DEV_USERNAME) ?? "development_user";
  return buildUser({
    user_id: userId,
    email,
    username,
    display_name: displayName,
    roles,
    development_only: true
  });
}

export function buildUser(input: {
  user_id: string;
  email?: string | null;
  username?: string | null;
  display_name: string;
  roles: EVARole[];
  development_only?: boolean;
}): AuthenticatedUser {
  const roles = normalizeRoles(input.roles.join(","));
  return {
    user_id: input.user_id,
    email: input.email ?? null,
    username: input.username ?? null,
    display_name: input.display_name,
    role_label: roleLabel(roles),
    initials: initials(input.display_name),
    roles,
    permissions: Array.from(new Set(roles.flatMap((role) => permissionsByRole[role]))),
    development_only: input.development_only ?? false
  };
}

function normalizeRoles(value: string): EVARole[] {
  const allowed: EVARole[] = ["admin", "procurement_manager", "procurement_user", "reviewer"];
  const roles = value
    .split(",")
    .map((item) => item.trim().toLowerCase())
    .filter((item): item is EVARole => allowed.includes(item as EVARole));
  return roles.length ? Array.from(new Set(roles)) : ["procurement_user"];
}

function roleLabel(roles: EVARole[]): string {
  if (roles.includes("admin")) return "EVA Admin";
  if (roles.includes("procurement_manager")) return "Procurement Manager";
  if (roles.includes("reviewer")) return "Reviewer";
  return "Procurement User";
}

function initials(value: string): string {
  const letters = value
    .split(/\s+/)
    .map((part) => part[0])
    .filter(Boolean)
    .join("");
  return (letters || "DU").slice(0, 2).toUpperCase();
}

function clean(value: string | undefined): string | null {
  const trimmed = value?.trim();
  return trimmed || null;
}

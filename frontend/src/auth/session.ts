export type EVARole = "buyer" | "validator" | "admin";

export const ROLE_LABELS: Record<EVARole, string> = {
  buyer: "Buyer",
  validator: "Validator",
  admin: "Administrator"
};

/** Signed-in user as returned by the server, which is the only source of permissions. */
export type SessionUser = {
  user_id: string;
  email: string | null;
  display_name: string;
  roles: EVARole[];
  permissions: string[];
  must_change_password: boolean;
};

export type SessionResponse = { user: SessionUser; csrf_token: string };

export type AuthenticatedUser = SessionUser & {
  username: string | null;
  role_label: string;
  initials: string;
};

let csrfToken: string | null = null;
let sessionExpiredListener: (() => void) | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export function getCsrfHeaders(): Record<string, string> {
  return csrfToken ? { "X-CSRF-Token": csrfToken } : {};
}

export function onSessionExpired(listener: (() => void) | null): void {
  sessionExpiredListener = listener;
}

export function notifySessionExpired(): void {
  sessionExpiredListener?.();
}

export function toAuthenticatedUser(user: SessionUser): AuthenticatedUser {
  return {
    ...user,
    username: user.display_name,
    role_label: user.roles.map((role) => ROLE_LABELS[role]).join(", "),
    initials: initials(user.display_name)
  };
}

function initials(value: string): string {
  const letters = value
    .split(/\s+/)
    .map((part) => part[0])
    .filter(Boolean)
    .join("");
  return letters.slice(0, 2).toUpperCase();
}

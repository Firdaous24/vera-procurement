import { render as baseRender } from "@testing-library/react";
import type { RenderOptions } from "@testing-library/react";
import type { ReactElement } from "react";
import { AuthenticatedUserProvider } from "../auth/AuthContext";
import { toAuthenticatedUser } from "../auth/session";
import type { SessionUser } from "../auth/session";

export const testUser: SessionUser = {
  user_id: "user-1",
  email: "development.user@example.test",
  display_name: "Development User",
  roles: ["buyer", "validator"],
  permissions: [
    "assistant.use",
    "tender.create",
    "supplier.assign",
    "supplier.evaluate",
    "validation.request",
    "validation.decide",
    "workflow.start",
    "workflow.resume",
    "action.manage"
  ],
  must_change_password: false
};

/** Render a component as a signed-in user. */
export function render(
  ui: ReactElement,
  {
    user = testUser,
    signOut,
    ...options
  }: RenderOptions & { user?: SessionUser; signOut?: () => Promise<void> } = {}
) {
  const authenticated = toAuthenticatedUser(user);
  return baseRender(ui, {
    ...options,
    wrapper: ({ children }) => (
      <AuthenticatedUserProvider user={authenticated} signOut={signOut}>
        {children}
      </AuthenticatedUserProvider>
    )
  });
}

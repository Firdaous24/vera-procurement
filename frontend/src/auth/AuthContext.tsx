/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, evaApi } from "../api/client";
import { LoadingState } from "../components/LoadingState";
import { clearProcurementState } from "../features/assistant/procurementState";
import { hasUnsavedAnswers } from "../features/assistant/procurementSync";
import { ChangePasswordForm } from "./ChangePasswordForm";
import { LoginPage } from "./LoginPage";
import { onSessionExpired, setCsrfToken, toAuthenticatedUser } from "./session";
import type { AuthenticatedUser, EVARole, SessionResponse } from "./session";

export type { AuthenticatedUser, EVARole };

type AuthContextValue = {
  user: AuthenticatedUser;
  signOut: () => Promise<void>;
  onSessionChanged: (session: SessionResponse) => void;
};

const lastUserKey = "workspace.lastUserId";
const AuthContext = createContext<AuthContextValue | null>(null);

type AuthState =
  | { status: "loading" }
  | { status: "unavailable"; message: string }
  | { status: "anonymous"; notice?: string }
  | { status: "signed-in"; user: AuthenticatedUser };

/** Show the application only to a signed-in user. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading" });

  const onSessionChanged = useCallback((session: SessionResponse) => {
    setCsrfToken(session.csrf_token);
    forgetDraftOfAnotherUser(session.user.user_id);
    setState({ status: "signed-in", user: toAuthenticatedUser(session.user) });
  }, []);

  const loadSession = useCallback(async () => {
    setState({ status: "loading" });
    try {
      onSessionChanged(await evaApi.getSession());
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setState({ status: "anonymous" });
        return;
      }
      setState({ status: "unavailable", message: "The server cannot be reached. Try again." });
    }
  }, [onSessionChanged]);

  useEffect(() => {
    onSessionExpired(() => {
      setCsrfToken(null);
      setState((current) =>
        current.status === "signed-in"
          ? { status: "anonymous", notice: "Your session has expired. Sign in again to continue." }
          : current
      );
    });
    void loadSession();
    return () => onSessionExpired(null);
  }, [loadSession]);

  const signOut = useCallback(async () => {
    if (
      hasUnsavedAnswers() &&
      !window.confirm("Some interview answers are not saved on the server. Sign out and lose them?")
    ) {
      return;
    }
    try {
      await evaApi.logout();
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) throw error;
    }
    clearProcurementState();
    setCsrfToken(null);
    // The next user may not have access to the page being left.
    window.history.replaceState(null, "", "/");
    setState({ status: "anonymous", notice: "You are signed out." });
  }, []);

  if (state.status === "loading") {
    return <LoadingState label="Checking your session" />;
  }
  if (state.status === "unavailable") {
    return (
      <main className="auth-page">
        <section className="auth-card" role="alert">
          <h1>Server unavailable</h1>
          <p>{state.message}</p>
          <button type="button" className="auth-submit" onClick={() => void loadSession()}>
            Try again
          </button>
        </section>
      </main>
    );
  }
  if (state.status === "anonymous") {
    return <LoginPage notice={state.notice} onSignedIn={onSessionChanged} />;
  }
  if (state.user.must_change_password) {
    return (
      <main className="auth-page">
        <section className="auth-card">
          <h1>Choose your password</h1>
          <p>Your temporary password must be replaced before you can continue.</p>
          <ChangePasswordForm onChanged={onSessionChanged} />
          <button type="button" className="auth-secondary" onClick={() => void signOut()}>
            Sign out
          </button>
        </section>
      </main>
    );
  }
  return (
    <AuthenticatedUserProvider
      user={state.user}
      signOut={signOut}
      onSessionChanged={onSessionChanged}
    >
      {children}
    </AuthenticatedUserProvider>
  );
}

/** Provide a known user. Used by AuthProvider and by component tests. */
export function AuthenticatedUserProvider({
  user,
  signOut = noop,
  onSessionChanged = ignoreSession,
  children
}: {
  user: AuthenticatedUser;
  signOut?: () => Promise<void>;
  onSessionChanged?: (session: SessionResponse) => void;
  children: ReactNode;
}) {
  const value = useMemo(
    () => ({ user, signOut, onSessionChanged }),
    [user, signOut, onSessionChanged]
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuthSession(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("This component requires a signed-in user.");
  return value;
}

export function useAuth(): AuthenticatedUser {
  return useAuthSession().user;
}

export function usePermission(permission: string): boolean {
  return useAuth().permissions.includes(permission);
}

async function noop(): Promise<void> {}

function ignoreSession(): void {}

/** Interview drafts live in the browser: never show one user's draft to another. */
function forgetDraftOfAnotherUser(userId: string): void {
  try {
    const previous = localStorage.getItem(lastUserKey);
    if (previous && previous !== userId) clearProcurementState();
    localStorage.setItem(lastUserKey, userId);
  } catch {
    // Storage can be unavailable; drafts are then not persisted either.
  }
}

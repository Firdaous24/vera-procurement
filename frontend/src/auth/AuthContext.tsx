/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, evaApi } from "../api/client";
import { Button } from "../design/ui";
import { clearProcurementState } from "../features/assistant/procurementState";
import { hasUnsavedAnswers } from "../features/assistant/procurementSync";
import { switchInterviewTo } from "../features/assistant/unsentAnswers";
import { texts } from "../texts";
import { AuthScreen } from "./AuthScreen";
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

const t = texts.login;
const AuthContext = createContext<AuthContextValue | null>(null);

type AuthState =
  | { status: "loading" }
  | { status: "unavailable" }
  | { status: "anonymous"; notice?: string }
  | { status: "signed-in"; user: AuthenticatedUser };

/** Show the application only to a signed-in user. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading" });

  const onSessionChanged = useCallback((session: SessionResponse) => {
    setCsrfToken(session.csrf_token);
    switchInterviewTo(session.user.user_id);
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
      setState({ status: "unavailable" });
    }
  }, [onSessionChanged]);

  useEffect(() => {
    onSessionExpired(() => {
      setCsrfToken(null);
      setState((current) =>
        current.status === "signed-in"
          ? { status: "anonymous", notice: t.expired }
          : current
      );
    });
    void loadSession();
    return () => onSessionExpired(null);
  }, [loadSession]);

  const signOut = useCallback(async () => {
    if (
      hasUnsavedAnswers() &&
      !window.confirm(texts.account.unsaved)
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
    setState({ status: "anonymous", notice: t.signedOut });
  }, []);

  if (state.status === "loading") {
    return (
      <main className="v checking" role="status">
        {t.checking}
      </main>
    );
  }
  if (state.status === "unavailable") {
    return (
      <AuthScreen alert title={t.unavailable} intro={t.unavailableDetail}>
        <Button onClick={() => void loadSession()}>{texts.common.retry}</Button>
      </AuthScreen>
    );
  }
  if (state.status === "anonymous") {
    return <LoginPage notice={state.notice} onSignedIn={onSessionChanged} />;
  }
  if (state.user.must_change_password) {
    return (
      <AuthScreen title={t.choose} intro={t.chooseDetail}>
        <ChangePasswordForm onChanged={onSessionChanged} />
        <button type="button" className="link" onClick={() => void signOut()}>
          {texts.account.signOut}
        </button>
      </AuthScreen>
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

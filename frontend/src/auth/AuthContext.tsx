/* eslint-disable react-refresh/only-export-components */
import { createContext, useContext } from "react";
import type { ReactNode } from "react";
import {
  defaultUser,
  setAuthSessionUser
} from "./session";
import type { AuthenticatedUser, EVARole } from "./session";

export type { AuthenticatedUser, EVARole };

const AuthContext = createContext<AuthenticatedUser>(defaultUser);

export function AuthProvider({
  children,
  user = defaultUser
}: {
  children: ReactNode;
  user?: AuthenticatedUser;
}) {
  setAuthSessionUser(user);
  return <AuthContext.Provider value={user}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthenticatedUser {
  return useContext(AuthContext);
}

export function usePermission(permission: string): boolean {
  return useAuth().permissions.includes(permission);
}

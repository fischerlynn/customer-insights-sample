import { createContext, use, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { AuthClient, SessionUser } from "./oidc";

export type AuthState =
  | { status: "loading"; user: null }
  | { status: "signedOut"; user: null }
  | { status: "signedIn"; user: SessionUser };

export interface AuthContextValue {
  state: AuthState;
  signIn: (returnTo: string) => Promise<void>;
  signOut: () => Promise<void>;
  completeSignIn: () => Promise<string>;
  /** Called when the API answers 401: the session is dropped and sign-in starts again. */
  reauthenticate: () => void;
  /** The current access token, read at request time. */
  getToken: () => string | null;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ client, children }: { client: AuthClient; children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading", user: null });
  const tokenRef = useRef<string | null>(null);
  const reauthenticating = useRef(false);
  // A callback that completes before the stored-session lookup returns must win over its stale "no user".
  const signedInByCallback = useRef(false);

  const apply = useCallback((user: SessionUser | null) => {
    tokenRef.current = user?.accessToken ?? null;
    setState(user ? { status: "signedIn", user } : { status: "signedOut", user: null });
  }, []);

  useEffect(() => {
    let active = true;
    const applyStored = (user: SessionUser | null) => {
      if (active && !signedInByCallback.current) apply(user);
    };
    void client.getUser().then(applyStored, () => {
      applyStored(null);
    });
    return () => {
      active = false;
    };
  }, [client, apply]);

  const reauthenticate = useCallback(() => {
    if (reauthenticating.current) return;
    reauthenticating.current = true;
    tokenRef.current = null;
    const returnTo = `${window.location.pathname}${window.location.search}`;
    void client.clear().then(() => client.signIn(returnTo));
  }, [client]);

  const getToken = useCallback(() => tokenRef.current, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      state,
      signIn: (returnTo) => client.signIn(returnTo),
      signOut: async () => {
        tokenRef.current = null;
        await client.signOut();
      },
      completeSignIn: async () => {
        const { user, returnTo } = await client.completeSignIn();
        signedInByCallback.current = true;
        apply(user);
        return returnTo;
      },
      reauthenticate,
      getToken,
    }),
    [state, client, apply, reauthenticate, getToken],
  );

  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): AuthContextValue {
  const value = use(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}

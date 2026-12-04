// The only module that talks to oidc-client-ts. Everything else depends on the
// small AuthClient interface, so tests can substitute a fake.
import { UserManager, WebStorageStateStore, type User } from "oidc-client-ts";
import type { AppConfig } from "../config";

export interface SessionUser {
  accessToken: string;
  name: string | null;
}

export interface AuthClient {
  /** The stored, unexpired user, or null. */
  getUser(): Promise<SessionUser | null>;
  /** Leaves the app for the issuer's sign-in page; `returnTo` is restored after the callback. */
  signIn(returnTo: string): Promise<void>;
  /** Finishes the code + PKCE exchange on `/auth/callback`. */
  completeSignIn(): Promise<{ user: SessionUser; returnTo: string }>;
  /** Forgets the local session without contacting the issuer. */
  clear(): Promise<void>;
  /** Ends the session at the issuer's end-session endpoint. */
  signOut(): Promise<void>;
}

export const CALLBACK_PATH = "/auth/callback";

interface SignInState {
  returnTo: string;
}

function isSignInState(value: unknown): value is SignInState {
  return typeof value === "object" && value !== null && typeof (value as Partial<SignInState>).returnTo === "string";
}

function toSessionUser(user: User): SessionUser {
  return { accessToken: user.access_token, name: user.profile.name ?? null };
}

/** Only same-app paths are accepted as a return target. */
export function safeReturnPath(path: string): string {
  return path.startsWith("/") && !path.startsWith("//") ? path : "/profiles";
}

export function createOidcAuthClient(config: AppConfig["oidc"], origin: string = window.location.origin): AuthClient {
  const manager = new UserManager({
    authority: config.authority,
    client_id: config.client_id,
    scope: config.scope,
    redirect_uri: `${origin}${CALLBACK_PATH}`,
    post_logout_redirect_uri: `${origin}/`,
    response_type: "code",
    userStore: new WebStorageStateStore({ store: window.sessionStorage }),
    stateStore: new WebStorageStateStore({ store: window.sessionStorage }),
    automaticSilentRenew: false,
    loadUserInfo: false,
  });

  return {
    async getUser() {
      const user = await manager.getUser();
      return user && !user.expired ? toSessionUser(user) : null;
    },
    async signIn(returnTo) {
      const state: SignInState = { returnTo: safeReturnPath(returnTo) };
      await manager.signinRedirect({ state });
    },
    async completeSignIn() {
      const user = await manager.signinRedirectCallback();
      const returnTo = isSignInState(user.state) ? safeReturnPath(user.state.returnTo) : "/profiles";
      return { user: toSessionUser(user), returnTo };
    },
    async clear() {
      await manager.removeUser();
    },
    async signOut() {
      await manager.signoutRedirect();
    },
  };
}

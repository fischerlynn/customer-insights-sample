import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { useMe } from "../api/hooks";
import { ErrorView, Loading } from "../components/States";
import { useAuth } from "./AuthContext";

export interface ReturnState {
  from: string;
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const { state } = useAuth();
  const location = useLocation();
  if (state.status === "loading") return <Loading label="Checking your session…" />;
  if (state.status === "signedOut") {
    const from: ReturnState = { from: `${location.pathname}${location.search}` };
    return <Navigate to="/" replace state={from} />;
  }
  return children;
}

/** Hides admin-only pages from analysts, including on direct navigation. */
export function RequireAdmin({ children }: { children: ReactNode }) {
  const me = useMe();
  if (me.isPending) return <Loading label="Checking your role…" />;
  if (me.isError) {
    return (
      <ErrorView
        error={me.error}
        context="Your account could not be loaded"
        onRetry={() => {
          void me.refetch();
        }}
        asPage
      />
    );
  }
  if (!me.data.roles.includes("admin")) {
    return (
      <section className="state state--empty" aria-labelledby="forbidden-heading">
        <h1 id="forbidden-heading" className="state__title">
          This page is for admins
        </h1>
        <p className="state__body">Your account does not have the admin role. Ask an admin of your workspace if you need this page.</p>
      </section>
    );
  }
  return children;
}

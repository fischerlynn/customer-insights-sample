import { useState } from "react";
import { Navigate, useLocation } from "react-router";
import { useAuth } from "../auth/AuthContext";
import type { ReturnState } from "../auth/guards";
import { Masthead } from "../components/AppShell";
import { Loading } from "../components/States";
import { TierLegend } from "../components/TierLegend";

function returnTarget(state: unknown): string {
  if (typeof state === "object" && state !== null && typeof (state as Partial<ReturnState>).from === "string") {
    return (state as ReturnState).from;
  }
  return "/profiles";
}

export function HomePage() {
  const { state, signIn } = useAuth();
  const location = useLocation();
  const [error, setError] = useState<string | null>(null);

  if (state.status === "loading") return <Loading label="Checking your session…" />;
  if (state.status === "signedIn") return <Navigate to="/profiles" replace />;

  const startSignIn = () => {
    setError(null);
    signIn(returnTarget(location.state)).catch((cause: unknown) => {
      setError(cause instanceof Error ? cause.message : "The sign-in page could not be opened.");
    });
  };

  return (
    <>
      <Masthead />
      <main id="main" className="page home">
        <section className="home__intro" aria-labelledby="home-heading">
          <h1 id="home-heading">Profiles of your best customers, with the receipts.</h1>
          <p>
            Upload pseudonymized purchase history into a private workspace. The workspace finds what your most valuable
            customers have in common, backs every statement with an evidence record you can check, tests the profile on
            history it never saw before anyone can publish it, and flags recent customers who look promising.
          </p>
          <p className="home__sample">
            This is a portfolio sample running on synthetic data. It is not a production system.
          </p>
          <button type="button" className="button button--primary" onClick={startSignIn}>
            Sign in
          </button>
          {error ? (
            <p className="state state--error" role="alert">
              {error}
            </p>
          ) : null}
        </section>
        <TierLegend />
      </main>
    </>
  );
}

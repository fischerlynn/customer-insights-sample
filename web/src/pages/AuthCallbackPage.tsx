import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useAuth } from "../auth/AuthContext";
import { Loading } from "../components/States";

export function AuthCallbackPage() {
  const { completeSignIn } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  // The authorization code can be redeemed once; StrictMode runs effects twice in development.
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    completeSignIn().then(
      (returnTo) => {
        void navigate(returnTo, { replace: true });
      },
      (cause: unknown) => {
        setError(cause instanceof Error ? cause.message : "Sign-in could not be completed.");
      },
    );
  }, [completeSignIn, navigate]);

  if (error) {
    return (
      <main id="main" className="page">
        <div className="state state--error" role="alert">
          <p className="state__title">Sign-in could not be completed</p>
          <p className="state__body">{error}</p>
          <p>
            <Link to="/">Start again</Link>
          </p>
        </div>
      </main>
    );
  }
  return (
    <main id="main" className="page">
      <Loading label="Finishing sign-in…" />
    </main>
  );
}

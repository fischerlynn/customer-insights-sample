import type { ReactNode } from "react";
import { NavLink, Outlet } from "react-router";
import { useIsAdmin, useMe } from "../api/hooks";
import { useAuth } from "../auth/AuthContext";
import { useAppConfig } from "../config";
import { BuildStamp } from "./BuildStamp";
import { GuidePanel } from "./GuidePanel";
import { TierLegend } from "./TierLegend";

function roleLabel(roles: readonly string[]): string {
  if (roles.includes("admin")) return "Admin";
  if (roles.includes("analyst")) return "Analyst";
  return "No role";
}

function Brand() {
  return (
    <div className="brand">
      <span className="brand__mark" aria-hidden="true">
        <span data-tier="computed" />
        <span data-tier="learned" />
        <span data-tier="decision" />
        <span data-tier="generated" />
      </span>
      <span className="brand__name">Profile Workspace</span>
      <span className="brand__note">Portfolio sample, synthetic data</span>
    </div>
  );
}

export function Masthead({ children }: { children?: ReactNode }) {
  return (
    <header className="masthead">
      <div className="masthead__inner">
        <Brand />
        {children}
      </div>
    </header>
  );
}

function SessionBar() {
  const me = useMe();
  const { signOut } = useAuth();
  const isAdmin = useIsAdmin();
  return (
    <>
      <nav className="mainnav" aria-label="Main">
        <NavLink to="/profiles">Profiles</NavLink>
        <NavLink to="/customers">Customers</NavLink>
        <NavLink to="/samples">Try it</NavLink>
        {isAdmin ? <NavLink to="/admin/workspace">Workspace</NavLink> : null}
        {isAdmin ? <NavLink to="/admin/audit">Audit log</NavLink> : null}
      </nav>
      <div className="session">
        {me.data ? (
          <dl className="session__who">
            <div>
              <dt className="visually-hidden">Tenant</dt>
              <dd className="session__tenant" data-testid="tenant-name">
                {me.data.tenant.name}
              </dd>
            </div>
            <div>
              <dt className="visually-hidden">Signed in as</dt>
              <dd>
                {me.data.name} <span className="session__role">{roleLabel(me.data.roles)}</span>
              </dd>
            </div>
          </dl>
        ) : me.isError ? (
          <p className="session__who">Account details unavailable</p>
        ) : (
          <p className="session__who muted">Loading account…</p>
        )}
        <button
          type="button"
          className="button button--quiet"
          onClick={() => {
            void signOut();
          }}
        >
          Sign out
        </button>
      </div>
    </>
  );
}

export function AppShell() {
  const config = useAppConfig();
  return (
    <>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <Masthead>
        <SessionBar />
      </Masthead>
      {config?.demo_guide ? <GuidePanel /> : null}
      <main id="main" className="page" tabIndex={-1}>
        <Outlet />
      </main>
      <footer className="footer">
        <TierLegend />
        <BuildStamp />
      </footer>
    </>
  );
}

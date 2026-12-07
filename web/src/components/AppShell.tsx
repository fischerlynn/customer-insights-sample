import { useEffect, type ReactNode } from "react";
import { NavLink, Outlet, useLocation } from "react-router";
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


/**
 * After in-app navigation, move focus to the new page's main heading (or the #fragment it names)
 * once the page has rendered it, so the next Tab continues from the new page.
 */
function useFocusOnNavigate(): void {
  const location = useLocation();
  useEffect(() => {
    // "default" is the page the browser loaded; only in-app navigation moves focus.
    if (location.key === "default") return;
    // Focus is only moved if the reader has not put it somewhere else meanwhile.
    const before = document.activeElement;
    const untouched = () => {
      const active = document.activeElement;
      return active === before || active === null || active === document.body || !active.isConnected;
    };
    const id = location.hash ? decodeURIComponent(location.hash.slice(1)) : null;
    const attempt = (): boolean => {
      const target = id ? document.getElementById(id) : document.querySelector<HTMLElement>("#main h1");
      if (!target) return false;
      if (untouched()) {
        if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
        target.focus({ preventScroll: id !== null });
        if (id === null) target.scrollIntoView({ block: "nearest", behavior: "instant" });
      }
      return true;
    };
    if (attempt()) return;
    const observer = new MutationObserver(() => {
      if (attempt()) stop();
    });
    const timer = window.setTimeout(stop, 10_000);
    function stop() {
      observer.disconnect();
      window.clearTimeout(timer);
    }
    observer.observe(document.body, { childList: true, subtree: true });
    return stop;
  }, [location.key, location.hash]);
}

export function AppShell() {
  const config = useAppConfig();
  useFocusOnNavigate();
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

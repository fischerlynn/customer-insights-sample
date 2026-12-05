import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderResult } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, useLocation } from "react-router";
import { vi } from "vitest";
import { ApiProvider } from "../api/ApiContext";
import type { Api, ApiHttp } from "../api/client";
import { AppRoutes } from "../App";
import { AuthProvider } from "../auth/AuthContext";
import type { AuthClient, SessionUser } from "../auth/oidc";

const unexpected = (name: string) => () => Promise.reject(new Error(`Unexpected API call: ${name}`));

/** Raw HTTP access whose every method fails unless the test supplies it. */
export function makeHttp(overrides: Partial<ApiHttp> = {}): ApiHttp {
  return {
    getJson: vi.fn(unexpected("http.getJson")),
    postJson: vi.fn(unexpected("http.postJson")),
    fetchRaw: vi.fn(unexpected("http.fetchRaw")),
    ...overrides,
  };
}

/** An Api whose every method fails unless the test supplies it. */
export function makeApi(overrides: Partial<Api> = {}): Api {
  return {
    http: makeHttp(),
    me: vi.fn(unexpected("me")),
    listDatasets: vi.fn(unexpected("listDatasets")),
    uploadDataset: vi.fn(unexpected("uploadDataset")),
    listProfiles: vi.fn(unexpected("listProfiles")),
    buildProfile: vi.fn(unexpected("buildProfile")),
    getProfile: vi.fn(unexpected("getProfile")),
    publishProfile: vi.fn(unexpected("publishProfile")),
    listCustomers: vi.fn(unexpected("listCustomers")),
    getCustomer: vi.fn(unexpected("getCustomer")),
    listAudit: vi.fn(unexpected("listAudit")),
    verifyAudit: vi.fn(unexpected("verifyAudit")),
    ...overrides,
  };
}

export function makeAuthClient(user: SessionUser | null = { accessToken: "test-token", name: "Test" }): AuthClient {
  return {
    getUser: vi.fn(() => Promise.resolve(user)),
    signIn: vi.fn(() => Promise.resolve()),
    completeSignIn: vi.fn(() => Promise.resolve({ user: user ?? { accessToken: "t", name: null }, returnTo: "/profiles" })),
    clear: vi.fn(() => Promise.resolve()),
    signOut: vi.fn(() => Promise.resolve()),
  };
}

export function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{`${location.pathname}${location.search}`}</output>;
}

interface Options {
  api: Api;
  auth?: AuthClient;
  path?: string;
}

function wrap(ui: ReactElement, { api, auth = makeAuthClient(), path = "/" }: Options): ReactElement {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  });
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider client={auth}>
        <ApiProvider api={api}>
          <MemoryRouter initialEntries={[path]}>
            {ui}
            <LocationProbe />
          </MemoryRouter>
        </ApiProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}

/** Renders the real route table at `path`, signed in by default. */
export function renderApp(options: Options): RenderResult {
  return render(wrap(<AppRoutes />, options));
}

/** Renders one component inside the same providers. */
export function renderWithProviders(ui: ReactElement, options: Options): RenderResult {
  return render(wrap(ui, options));
}

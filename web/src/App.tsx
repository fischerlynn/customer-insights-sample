import { QueryClientProvider } from "@tanstack/react-query";
import { useMemo, useState, type ReactNode } from "react";
import { BrowserRouter, Route, Routes } from "react-router";
import { ApiProvider } from "./api/ApiContext";
import { createHttpApi } from "./api/client";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { RequireAdmin, RequireAuth } from "./auth/guards";
import { CALLBACK_PATH, type AuthClient } from "./auth/oidc";
import { AppShell } from "./components/AppShell";
import { AppConfigProvider, type AppConfig } from "./config";
import { AuditPage } from "./pages/AuditPage";
import { AuthCallbackPage } from "./pages/AuthCallbackPage";
import { CustomerDetailPage } from "./pages/CustomerDetailPage";
import { CustomersPage } from "./pages/CustomersPage";
import { HomePage } from "./pages/HomePage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { ProfileDetailPage } from "./pages/ProfileDetailPage";
import { ProfilesPage } from "./pages/ProfilesPage";
import { SamplesPage } from "./pages/SamplesPage";
import { WorkspacePage } from "./pages/WorkspacePage";
import { createQueryClient } from "./queryClient";

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route path={CALLBACK_PATH} element={<AuthCallbackPage />} />
      <Route
        element={
          <RequireAuth>
            <AppShell />
          </RequireAuth>
        }
      >
        <Route path="/profiles" element={<ProfilesPage />} />
        <Route path="/profiles/:id" element={<ProfileDetailPage />} />
        <Route path="/customers" element={<CustomersPage />} />
        <Route path="/customers/:ref" element={<CustomerDetailPage />} />
        <Route path="/samples" element={<SamplesPage />} />
        <Route
          path="/admin/audit"
          element={
            <RequireAdmin>
              <AuditPage />
            </RequireAdmin>
          }
        />
        <Route
          path="/admin/workspace"
          element={
            <RequireAdmin>
              <WorkspacePage />
            </RequireAdmin>
          }
        />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

function HttpApiProvider({ baseUrl, children }: { baseUrl: string; children: ReactNode }) {
  const { getToken, reauthenticate } = useAuth();
  const api = useMemo(
    () => createHttpApi({ baseUrl, getToken, onUnauthorized: reauthenticate }),
    [baseUrl, getToken, reauthenticate],
  );
  return <ApiProvider api={api}>{children}</ApiProvider>;
}

export function App({ config, authClient }: { config: AppConfig; authClient: AuthClient }) {
  const [queryClient] = useState(createQueryClient);
  return (
    <AppConfigProvider value={config}>
      <QueryClientProvider client={queryClient}>
        <AuthProvider client={authClient}>
          <HttpApiProvider baseUrl={config.api_base}>
            <BrowserRouter>
              <AppRoutes />
            </BrowserRouter>
          </HttpApiProvider>
        </AuthProvider>
      </QueryClientProvider>
    </AppConfigProvider>
  );
}

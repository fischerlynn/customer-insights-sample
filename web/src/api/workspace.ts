// The caller's workspace (API contract: /workspace).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useApi } from "./ApiContext";
import type { ApiHttp } from "./client";

export interface WorkspaceCounts {
  datasets: number;
  profiles: number;
  builds: number;
}

export interface Workspace {
  slug: string;
  name: string;
  is_demo: boolean;
  counts: WorkspaceCounts;
  decision_calls_today: number;
  /** 0 means unlimited. */
  decision_daily_limit: number;
  /** False when restoring the demo data could need more decision-model calls than remain today. */
  restore_affordable: boolean;
}

export interface WorkspaceResetResult {
  deleted: { datasets: number; transactions: number; profiles: number; builds: number };
}

export interface WorkspaceRestoreResult {
  datasets: number;
  profiles: number;
}

export function getWorkspace(http: ApiHttp): Promise<Workspace> {
  return http.getJson("/workspace");
}

/** Empties the workspace. `confirm` must be the workspace slug. Admins only. */
export function resetWorkspace(http: ApiHttp, confirm: string): Promise<WorkspaceResetResult> {
  return http.postJson("/workspace/reset", { confirm });
}

/** Reloads the demo data into an empty demo workspace. Admins only. */
export function restoreDemoWorkspace(http: ApiHttp): Promise<WorkspaceRestoreResult> {
  return http.postJson("/workspace/restore-demo");
}

export const workspaceKey = ["workspace"] as const;

export function useWorkspace() {
  const api = useApi();
  return useQuery({ queryKey: workspaceKey, queryFn: () => getWorkspace(api.http) });
}

/** Reset and restore change everything the tenant sees, so every cached query is refreshed. */
export function useResetWorkspace() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (confirm: string) => resetWorkspace(api.http, confirm),
    onSuccess: () => client.invalidateQueries(),
  });
}

export function useRestoreDemoWorkspace() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => restoreDemoWorkspace(api.http),
    onSuccess: () => client.invalidateQueries(),
  });
}

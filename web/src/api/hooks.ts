import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useApi } from "./ApiContext";
import type { CustomerQuery, ProfileDetail } from "./types";

export const queryKeys = {
  me: ["me"] as const,
  datasets: ["datasets"] as const,
  profiles: ["profiles"] as const,
  profile: (id: string) => ["profile", id] as const,
  customers: (query: CustomerQuery) => ["customers", query] as const,
  customer: (ref: string, profileId: string | undefined) => ["customer", ref, profileId ?? null] as const,
  audit: (limit: number, offset: number) => ["audit", limit, offset] as const,
};

/** Mutation key of the audit chain check, so the demo guide can see that the chain was verified. */
export const verifyAuditKey = ["audit", "verify"] as const;

export function useMe() {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.me, queryFn: () => api.me(), staleTime: 5 * 60_000 });
}

/** True only once `/me` has loaded and lists the admin role. */
export function useIsAdmin(): boolean {
  const me = useMe();
  return me.data?.roles.includes("admin") ?? false;
}

export function useDatasets() {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.datasets, queryFn: () => api.listDatasets() });
}

export function useProfiles() {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.profiles, queryFn: () => api.listProfiles() });
}

export function useProfile(id: string) {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.profile(id), queryFn: () => api.getProfile(id) });
}

export function useCustomers(query: CustomerQuery) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.customers(query),
    queryFn: () => api.listCustomers(query),
    placeholderData: keepPreviousData,
  });
}

export function useCustomer(ref: string, profileId: string | undefined) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.customer(ref, profileId),
    queryFn: () => api.getCustomer(ref, profileId),
  });
}

export function useAudit(limit: number, offset: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.audit(limit, offset),
    queryFn: () => api.listAudit(limit, offset),
    placeholderData: keepPreviousData,
  });
}

export function useVerifyAudit() {
  const api = useApi();
  return useMutation({ mutationKey: verifyAuditKey, mutationFn: () => api.verifyAudit() });
}

export function useUploadDataset() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ file, name }: { file: File; name: string }) => api.uploadDataset(file, name),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.datasets }),
  });
}

function useStoreProfile() {
  const client = useQueryClient();
  return async (profile: ProfileDetail) => {
    client.setQueryData(queryKeys.profile(profile.id), profile);
    await client.invalidateQueries({ queryKey: queryKeys.profiles });
  };
}

export function useBuildProfile() {
  const api = useApi();
  const store = useStoreProfile();
  return useMutation({ mutationFn: (datasetId: string) => api.buildProfile(datasetId), onSuccess: store });
}

export function usePublishProfile() {
  const api = useApi();
  const store = useStoreProfile();
  return useMutation({ mutationFn: (id: string) => api.publishProfile(id), onSuccess: store });
}

// Sample CSV files to try the workspace with (API contract: /samples).
import { useQuery } from "@tanstack/react-query";
import { useApi } from "./ApiContext";
import type { ApiHttp } from "./client";
import type { ItemList } from "./types";

export type SampleName = "clean-sample" | "contains-identifiers" | "planted-trait" | "shuffled-history";

export interface Sample {
  name: SampleName;
  title: string;
  description: string;
  /** What should happen when the file is uploaded. */
  expected: string;
}

export function listSamples(http: ApiHttp): Promise<ItemList<Sample>> {
  return http.getJson("/samples");
}

export async function downloadSample(http: ApiHttp, name: SampleName): Promise<Blob> {
  const response = await http.fetchRaw(`/samples/${encodeURIComponent(name)}.csv`, {
    headers: { Accept: "text/csv, application/problem+json" },
  });
  return response.blob();
}

export const sampleQueryKeys = { list: ["samples"] as const };

/** The sample files, with what each tests and what to expect. They do not change while the app runs. */
export function useSamples() {
  const api = useApi();
  return useQuery({ queryKey: sampleQueryKeys.list, queryFn: () => listSamples(api.http), staleTime: Infinity });
}

/** Fetches a sample (with the bearer token) and hands it to the browser as a file download. */
export async function saveSample(http: ApiHttp, name: SampleName): Promise<void> {
  const blob = await downloadSample(http, name);
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = `${name}.csv`;
    document.body.append(link);
    link.click();
    link.remove();
  } finally {
    // Revoke after the click has been handled, so the download can start.
    setTimeout(() => {
      URL.revokeObjectURL(url);
    }, 0);
  }
}

// Dataset export (API contract: GET /datasets/{id}/export, admins only).
import { useMutation } from "@tanstack/react-query";
import { useApi } from "./ApiContext";
import type { ApiHttp } from "./client";

export interface DownloadedFile {
  filename: string;
  blob: Blob;
}

/** The file name from a Content-Disposition header, or `fallback`. */
export function filenameFrom(response: Response, fallback: string): string {
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename="?([^";]+)"?/i.exec(disposition);
  return match?.[1] ?? fallback;
}

export async function exportDataset(http: ApiHttp, datasetId: string): Promise<DownloadedFile> {
  const response = await http.fetchRaw(`/datasets/${encodeURIComponent(datasetId)}/export`, {
    headers: { Accept: "text/csv, application/problem+json" },
  });
  return { filename: filenameFrom(response, `dataset-${datasetId}.csv`), blob: await response.blob() };
}

/** Download a dataset's export (TanStack mutation: it audits on the server, so it is never cached). */
export function useExportDataset() {
  const api = useApi();
  return useMutation({ mutationFn: (datasetId: string) => exportDataset(api.http, datasetId) });
}

/** Hand a downloaded file to the browser through a temporary object-URL link. */
export function saveFile({ filename, blob }: DownloadedFile): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  link.style.display = "none";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 0);
}

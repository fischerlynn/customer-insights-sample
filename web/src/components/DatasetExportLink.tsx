import { saveFile, useExportDataset } from "../api/exports";
import type { Dataset } from "../api/types";
import { ErrorView } from "./States";

export interface DatasetExportLinkProps {
  dataset: Dataset;
}

/**
 * Download an accepted dataset as the CSV the upload accepts (admins only).
 * The request carries the bearer token, so it is a fetch followed by a blob link
 * rather than a plain anchor.
 */
export function DatasetExportLink({ dataset }: DatasetExportLinkProps) {
  const download = useExportDataset();
  if (dataset.status !== "accepted") return null;
  const errorId = `export-error-${dataset.id}`;
  return (
    <div className="export">
      <button
        type="button"
        className="button button--quiet"
        aria-describedby={download.isError ? errorId : undefined}
        disabled={download.isPending}
        onClick={() => {
          download.mutate(dataset.id, { onSuccess: saveFile });
        }}
      >
        {/* The visible text starts the accessible name, so speech users can say what they see. */}
        {download.isPending ? "Exporting…" : "Export CSV"}{" "}
        <span className="visually-hidden">of {dataset.name}</span>
      </button>
      <p className="cell-sub" role="status">
        {download.isSuccess ? `Downloaded ${download.data.filename}` : ""}
      </p>
      {download.isError ? (
        <div id={errorId}>
          <ErrorView error={download.error} context="The dataset could not be exported" />
        </div>
      ) : null}
    </div>
  );
}

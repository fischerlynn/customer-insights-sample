import { useId, useRef, useState, type SubmitEvent } from "react";
import { useUploadDataset } from "../api/hooks";
import { GateReportView } from "./GateReportView";
import { ErrorView } from "./States";

/** Admin-only CSV upload. The response always carries the privacy gate's report. */
export function UploadForm() {
  const upload = useUploadDataset();
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const nameId = useId();
  const fileId = useId();
  const hintId = useId();

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!file || name.trim() === "") return;
    upload.mutate(
      { file, name: name.trim() },
      {
        onSuccess: () => {
          setName("");
          setFile(null);
          if (fileInput.current) fileInput.current.value = "";
        },
      },
    );
  };

  return (
    <div className="upload">
      <form className="upload__form" onSubmit={submit} aria-label="Upload a dataset">
        <div className="field">
          <label htmlFor={fileId}>CSV file</label>
          <input
            ref={fileInput}
            id={fileId}
            type="file"
            accept=".csv,text/csv"
            required
            aria-describedby={hintId}
            onChange={(event) => {
              setFile(event.currentTarget.files?.[0] ?? null);
            }}
          />
        </div>
        <div className="field">
          <label htmlFor={nameId}>Dataset name</label>
          <input
            id={nameId}
            type="text"
            required
            maxLength={200}
            value={name}
            onChange={(event) => {
              setName(event.currentTarget.value);
            }}
          />
        </div>
        <button type="submit" className="button button--primary" disabled={upload.isPending}>
          {upload.isPending ? "Uploading…" : "Upload"}
        </button>
        <p id={hintId} className="field__hint">
          Pseudonymized purchase history with exactly these columns: <code>customer_ref</code>, <code>occurred_at</code>,{" "}
          <code>amount</code>, <code>category</code>, <code>channel</code>. Any other column is refused.
        </p>
      </form>
      {upload.isError ? <ErrorView error={upload.error} context="Upload failed" /> : null}
      {upload.data ? (
        <div className="upload__result" role="status">
          <p className="upload__result-title">
            {upload.data.status === "accepted"
              ? `“${upload.data.name}” was accepted.`
              : `“${upload.data.name}” was rejected. No rows were stored.`}
          </p>
          <GateReportView report={upload.data.gate_report} />
        </div>
      ) : null}
    </div>
  );
}

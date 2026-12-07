import { useMutation } from "@tanstack/react-query";
import { Link } from "react-router";
import { useApi } from "../api/ApiContext";
import { useIsAdmin } from "../api/hooks";
import { saveSample, useSamples, type Sample } from "../api/samples";
import { ErrorView, Loading } from "../components/States";

function DownloadButton({ sample }: { sample: Sample }) {
  const api = useApi();
  const download = useMutation({ mutationFn: () => saveSample(api.http, sample.name) });
  const file = `${sample.name}.csv`;
  return (
    <div className="sample__download">
      <button
        type="button"
        className="button"
        disabled={download.isPending}
        aria-label={`Download ${file}`}
        onClick={() => {
          download.mutate();
        }}
      >
        {download.isPending ? "Downloading…" : `Download ${file}`}
      </button>
      {download.isError ? <ErrorView error={download.error} context={`${file} could not be downloaded`} /> : null}
    </div>
  );
}

function SampleItem({ sample }: { sample: Sample }) {
  const headingId = `sample-${sample.name}`;
  return (
    <li className="sample" aria-labelledby={headingId} data-testid={`sample-${sample.name}`}>
      <h2 id={headingId} className="sample__title">
        {sample.title} <code className="sample__file">{sample.name}.csv</code>
      </h2>
      <dl className="sample__facts">
        <div>
          <dt>What it tests</dt>
          <dd>{sample.description}</dd>
        </div>
        <div>
          <dt>Expected result</dt>
          <dd>{sample.expected}</dd>
        </div>
      </dl>
      <DownloadButton sample={sample} />
    </li>
  );
}

export function SamplesPage() {
  const samples = useSamples();
  const isAdmin = useIsAdmin();
  return (
    <>
      <h1 className="page__title">Try it with sample files</h1>
      <section className="section" aria-labelledby="samples-how">
        <div className="section__head">
          <h2 id="samples-how" className="visually-hidden">
            How to use them
          </h2>
          <p className="section__lede">
            Synthetic files made by this project&apos;s own generator, each with a result known in advance. Download one,
            upload it and build a profile to see whether the workspace finds what it should.
          </p>
          {isAdmin ? (
            <p data-testid="samples-upload-hint">
              To upload one, use the form in the Datasets section of <Link to="/profiles">Profiles</Link>, then choose
              Build profile on its row.
            </p>
          ) : (
            <p data-testid="samples-upload-hint">Only an admin of your workspace can upload files; you can still download them.</p>
          )}
        </div>
        {samples.isPending ? (
          <Loading label="Loading sample files…" />
        ) : samples.isError ? (
          <ErrorView
            error={samples.error}
            context="Sample files could not be loaded"
            onRetry={() => {
              void samples.refetch();
            }}
          />
        ) : (
          <ul className="sample-list" aria-label="Sample files">
            {samples.data.items.map((sample) => (
              <SampleItem key={sample.name} sample={sample} />
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

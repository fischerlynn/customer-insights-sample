import { useState } from "react";
import { Link } from "react-router";
import { useDatasets, useIsAdmin, useProfiles } from "../api/hooks";
import type { Dataset, ProfileSummary } from "../api/types";
import { BuildButton } from "../components/BuildButton";
import { DatasetExportLink } from "../components/DatasetExportLink";
import { GateReportView } from "../components/GateReportView";
import { LiveBuildPanel } from "../components/LiveBuildPanel";
import { Empty, ErrorView, Loading } from "../components/States";
import { StatusPill } from "../components/StatusPill";
import { TierBadge } from "../components/TierBadge";
import { UploadForm } from "../components/UploadForm";
import { formatCount, formatDate, formatDateTime, formatPeriod } from "../format";

function DatasetRow({ dataset, isAdmin }: { dataset: Dataset; isAdmin: boolean }) {
  const report = dataset.gate_report;
  const [buildId, setBuildId] = useState<string | null>(null);
  return (
    <tr data-status={dataset.status} data-testid={`dataset-${dataset.status}`}>
      <th scope="row">
        <span className="cell-title">{dataset.name}</span>
        <span className="cell-sub">
          Uploaded {formatDateTime(dataset.created_at)} by {dataset.uploaded_by}
        </span>
      </th>
      <td>
        <StatusPill status={dataset.status} />
      </td>
      <td className="num">{formatCount(dataset.row_count)}</td>
      <td className="num">{formatCount(dataset.customer_count)}</td>
      <td>{formatPeriod(dataset.period_start, dataset.period_end)}</td>
      <td className="gate-cell">
        {report.accepted ? (
          <details>
            <summary>
              Passed, {report.checks.length === 0 ? "no findings" : `${report.checks.length} findings`}
            </summary>
            <GateReportView report={report} />
          </details>
        ) : (
          <GateReportView report={report} />
        )}
      </td>
      <td>
        {dataset.status === "accepted" ? (
          <>
            <BuildButton
              dataset={dataset}
              onBuildStarted={setBuildId}
              onBuildRefused={() => {
                setBuildId(null);
              }}
            />
            <LiveBuildPanel dataset={dataset} buildId={buildId} />
          </>
        ) : null}
        {isAdmin ? <DatasetExportLink dataset={dataset} /> : null}
      </td>
    </tr>
  );
}

function DatasetsSection({ isAdmin }: { isAdmin: boolean }) {
  const datasets = useDatasets();
  return (
    <section className="section" aria-labelledby="datasets-heading">
      <div className="section__head">
        <h2 id="datasets-heading">Datasets</h2>
        <p className="section__lede">
          Every upload passes a privacy gate first. Files that look like they contain names, e-mail addresses, phone or card
          numbers are refused and none of their rows are stored.
        </p>
      </div>
      {isAdmin ? <UploadForm /> : null}
      {datasets.isPending ? (
        <Loading label="Loading datasets…" />
      ) : datasets.isError ? (
        <ErrorView
          error={datasets.error}
          context="Datasets could not be loaded"
          onRetry={() => {
            void datasets.refetch();
          }}
        />
      ) : datasets.data.items.length === 0 ? (
        <Empty title="No datasets yet">
          {isAdmin ? <p>Upload a CSV above to get started.</p> : <p>An admin of your workspace needs to upload one.</p>}
        </Empty>
      ) : (
        <div className="table-wrap">
          <table className="table datasets">
            <caption className="visually-hidden">Uploaded datasets, newest first</caption>
            <thead>
              <tr>
                <th scope="col">Dataset</th>
                <th scope="col">Status</th>
                <th scope="col" className="num">
                  Rows
                </th>
                <th scope="col" className="num">
                  Customers
                </th>
                <th scope="col">Period</th>
                <th scope="col">Privacy gate</th>
                <th scope="col">
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {datasets.data.items.map((dataset) => (
                <DatasetRow key={dataset.id} dataset={dataset} isAdmin={isAdmin} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function ProfileRow({ profile }: { profile: ProfileSummary }) {
  return (
    <tr>
      <th scope="row">
        <Link to={`/profiles/${profile.id}`} className="cell-title">
          {profile.dataset_name}
        </Link>
        <span className="cell-sub">
          Built {formatDateTime(profile.created_at)} by {profile.created_by}
        </span>
      </th>
      <td>
        <StatusPill status={profile.status} />
        {profile.published_at ? <span className="cell-sub">since {formatDate(profile.published_at)}</span> : null}
      </td>
      <td>
        <span className="verdict" data-passed={profile.holdout_passed}>
          {profile.holdout_passed ? "Passed" : "Failed"}
        </span>
      </td>
      <td>
        <TierBadge tier={profile.promising_method} />
        <span className="cell-sub">{profile.promising_method === "learned" ? "model beat the rule" : "rule kept"}</span>
      </td>
    </tr>
  );
}

function ProfilesSection() {
  const profiles = useProfiles();
  return (
    <section className="section" aria-labelledby="profiles-heading">
      <div className="section__head">
        <h2 id="profiles-heading">Profiles</h2>
        <p className="section__lede">
          A profile is built from one accepted dataset and tested on history it never saw. Only a profile that passes can be
          published.
        </p>
      </div>
      {profiles.isPending ? (
        <Loading label="Loading profiles…" />
      ) : profiles.isError ? (
        <ErrorView
          error={profiles.error}
          context="Profiles could not be loaded"
          onRetry={() => {
            void profiles.refetch();
          }}
        />
      ) : profiles.data.items.length === 0 ? (
        <Empty title="No profiles yet">
          <p>Build one from an accepted dataset above.</p>
        </Empty>
      ) : (
        <div className="table-wrap">
          <table className="table profiles">
            <caption className="visually-hidden">Profiles, newest first</caption>
            <thead>
              <tr>
                <th scope="col">Profile</th>
                <th scope="col">Status</th>
                <th scope="col">Holdout test</th>
                <th scope="col">Promising method</th>
              </tr>
            </thead>
            <tbody>
              {profiles.data.items.map((profile) => (
                <ProfileRow key={profile.id} profile={profile} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function ProfilesPage() {
  const isAdmin = useIsAdmin();
  return (
    <>
      <h1 className="page__title">Profiles and datasets</h1>
      <ProfilesSection />
      <DatasetsSection isAdmin={isAdmin} />
    </>
  );
}

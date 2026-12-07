import { Link, useParams } from "react-router";
import { useIsAdmin, useProfile } from "../api/hooks";
import type { Cohort, ProfileDetail, ProfileWindows } from "../api/types";
import { BuildTimeline } from "../components/BuildTimeline";
import { CiteButton } from "../components/CiteButton";
import { useEvidenceFocus, useEvidenceIndex, type EvidenceIndex } from "../components/evidence";
import { EvidenceList } from "../components/EvidenceList";
import { HoldoutCard } from "../components/HoldoutCard";
import { PromisingCard } from "../components/PromisingCard";
import { PublishControl } from "../components/PublishControl";
import { ErrorView, Loading } from "../components/States";
import { StatusPill } from "../components/StatusPill";
import { SummaryPanel } from "../components/SummaryPanel";
import { TierBadge } from "../components/TierBadge";
import { TraitsTable } from "../components/TraitsTable";
import { formatCount, formatDate, formatDateTime, formatShare } from "../format";

function WindowsStrip({ windows }: { windows: ProfileWindows }) {
  return (
    <section className="windows" aria-labelledby="windows-heading">
      <h2 id="windows-heading" className="visually-hidden">
        Time windows
      </h2>
      <div className="windows__part" data-window="built">
        <p className="windows__name">Built on</p>
        <p className="windows__range">
          {formatDate(windows.observation_start)} – {formatDate(windows.cutoff)}
        </p>
      </div>
      <div className="windows__part" data-window="tested">
        <p className="windows__name">Tested on</p>
        <p className="windows__range">
          {formatDate(windows.cutoff)} – {formatDate(windows.holdout_end)}
        </p>
      </div>
    </section>
  );
}

function CohortPanel({ cohort, index, onCite }: { cohort: Cohort; index: EvidenceIndex; onCite: (id: string) => void }) {
  const share = cohort.total_customers > 0 ? cohort.valuable_customers / cohort.total_customers : 0;
  return (
    <section className="panel cohort" aria-labelledby="cohort-heading">
      <header className="panel__head">
        <h2 id="cohort-heading">Valuable customers</h2>
        <TierBadge {...cohort.provenance} />
      </header>
      <p className="cohort__figure">
        <span className="cohort__number">{formatCount(cohort.valuable_customers)}</span> of{" "}
        {formatCount(cohort.total_customers)} customers ({formatShare(share)})
      </p>
      <p className="panel__sub">{cohort.definition}</p>
      <CiteButton evidenceId={cohort.evidence_id} index={index} onCite={onCite} />
    </section>
  );
}

function ProfileHeader({ profile }: { profile: ProfileDetail }) {
  const isAdmin = useIsAdmin();
  return (
    <header className="profile-head">
      <p className="breadcrumb">
        <Link to="/profiles">Profiles</Link>
      </p>
      <h1 className="page__title">{profile.dataset_name}</h1>
      <div className="profile-head__meta">
        <StatusPill status={profile.status} />
        <span>
          Built {formatDateTime(profile.created_at)} by {profile.created_by}
        </span>
        {profile.published_at ? (
          <span>
            Published {formatDateTime(profile.published_at)}
            {profile.published_by ? ` by ${profile.published_by}` : ""}
          </span>
        ) : null}
      </div>
      {isAdmin && profile.status === "validated" ? <PublishControl profileId={profile.id} /> : null}
      {profile.status === "failed_validation" ? (
        <p className="notice notice--warn">This profile failed its holdout test and cannot be published.</p>
      ) : null}
    </header>
  );
}

function ProfileBody({ profile }: { profile: ProfileDetail }) {
  const index = useEvidenceIndex(profile.evidence);
  const { activeId, activate } = useEvidenceFocus();
  return (
    <>
      <ProfileHeader profile={profile} />
      <WindowsStrip windows={profile.windows} />
      <div className="profile-grid">
        <div className="profile-grid__main">
          <SummaryPanel narrative={profile.narrative} index={index} activeId={activeId} onCite={activate} />
          <section className="section" aria-labelledby="traits-heading">
            <h2 id="traits-heading">Traits</h2>
            <TraitsTable traits={profile.traits} index={index} onCite={activate} />
          </section>
        </div>
        <aside className="profile-grid__side" aria-label="Checks and cohort">
          <CohortPanel cohort={profile.cohort} index={index} onCite={activate} />
          <HoldoutCard holdout={profile.holdout} index={index} onCite={activate} />
          <PromisingCard promising={profile.promising} index={index} onCite={activate} />
        </aside>
      </div>
      <section className="section" aria-labelledby="evidence-heading">
        <h2 id="evidence-heading">Evidence</h2>
        <p className="section__lede">
          Every statement on this page points at one of these records. Records about groups too small to report are withheld.
        </p>
        <EvidenceList evidence={profile.evidence} numbers={index.numbers} activeId={activeId} />
      </section>
      {profile.build_id ? <BuildTimeline buildId={profile.build_id} /> : null}
    </>
  );
}

export function ProfileDetailPage() {
  const { id = "" } = useParams();
  const profile = useProfile(id);
  if (profile.isPending) return <Loading label="Loading profile…" />;
  if (profile.isError) {
    return (
      <ErrorView
        error={profile.error}
        context="The profile could not be loaded"
        subject="profile"
        back={{ to: "/profiles", label: "Profiles" }}
        onRetry={() => {
          void profile.refetch();
        }}
        asPage
      />
    );
  }
  return <ProfileBody profile={profile.data} />;
}

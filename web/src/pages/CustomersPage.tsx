import { useEffect, useEffectEvent, useId, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useCustomers, useProfiles } from "../api/hooks";
import type { CustomerSummary, SegmentFilter } from "../api/types";
import { Pagination } from "../components/Pagination";
import { Empty, ErrorView, Loading } from "../components/States";
import { formatCount, formatDate, formatMoney, formatScore } from "../format";

export const PAGE_SIZE = 25;
export const SEARCH_DEBOUNCE_MS = 300;

const SEGMENTS: readonly { value: SegmentFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "valuable", label: "Valuable" },
  { value: "promising", label: "Promising" },
];

function parseSegment(value: string | null): SegmentFilter {
  return value === "valuable" || value === "promising" ? value : "all";
}

function parseOffset(value: string | null): number {
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : 0;
}

type ParamUpdate = Partial<Record<"q" | "segment" | "profile" | "offset", string | null>>;

function useCustomerParams() {
  const [params, setParams] = useSearchParams();
  const update = (changes: ParamUpdate, options: { replace?: boolean } = {}) => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(changes)) {
          if (value === null || value === "") next.delete(key);
          else next.set(key, value);
        }
        return next;
      },
      { replace: options.replace ?? false },
    );
  };
  return {
    q: params.get("q") ?? "",
    segment: parseSegment(params.get("segment")),
    profileId: params.get("profile") ?? undefined,
    offset: parseOffset(params.get("offset")),
    update,
  };
}

function SearchBox({ initial, onSearch }: { initial: string; onSearch: (q: string) => void }) {
  const [draft, setDraft] = useState(initial);
  const id = useId();
  const search = useEffectEvent(onSearch);
  useEffect(() => {
    const trimmed = draft.trim();
    if (trimmed === initial) return;
    const timer = window.setTimeout(() => {
      search(trimmed);
    }, SEARCH_DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [draft, initial]);
  return (
    <div className="field">
      <label htmlFor={id}>Search customer ref</label>
      <input
        id={id}
        type="search"
        autoComplete="off"
        spellCheck={false}
        placeholder="e.g. c_9f3a"
        value={draft}
        onChange={(event) => {
          setDraft(event.currentTarget.value);
        }}
      />
    </div>
  );
}

function ProfileSelect({ value, onChange }: { value: string | undefined; onChange: (id: string) => void }) {
  const profiles = useProfiles();
  const id = useId();
  const items = profiles.data?.items ?? [];
  return (
    <div className="field">
      <label htmlFor={id}>Profile</label>
      <select
        id={id}
        value={value ?? ""}
        disabled={items.length === 0}
        onChange={(event) => {
          onChange(event.currentTarget.value);
        }}
      >
        {value === undefined ? <option value="">Loading…</option> : null}
        {items.map((profile) => (
          <option key={profile.id} value={profile.id}>
            {`${profile.dataset_name} (${profile.status.replace("_", " ")}, ${formatDate(profile.created_at)})`}
          </option>
        ))}
      </select>
    </div>
  );
}

function SegmentTags({ segments }: { segments: CustomerSummary["segments"] }) {
  if (segments.length === 0) return <span className="muted">—</span>;
  return (
    <span className="tags">
      {segments.map((segment) => (
        <span key={segment} className="tag" data-segment={segment}>
          {segment === "valuable" ? "Valuable" : "Promising"}
        </span>
      ))}
    </span>
  );
}

export function CustomersPage() {
  const { q, segment, profileId, offset, update } = useCustomerParams();
  const customers = useCustomers({ profileId, q: q || undefined, segment, limit: PAGE_SIZE, offset });
  const selectedProfile = profileId ?? customers.data?.profile_id;

  return (
    <>
      <h1 className="page__title">Customers</h1>
      <div className="filters" role="search">
        <SearchBox
          initial={q}
          onSearch={(next) => {
            update({ q: next, offset: null }, { replace: true });
          }}
        />
        <fieldset className="segmented">
          <legend>Segment</legend>
          {SEGMENTS.map((option) => (
            <label key={option.value} className="segmented__option">
              <input
                type="radio"
                name="segment"
                value={option.value}
                checked={segment === option.value}
                onChange={() => {
                  update({ segment: option.value === "all" ? null : option.value, offset: null });
                }}
              />
              <span>{option.label}</span>
            </label>
          ))}
        </fieldset>
        <ProfileSelect
          value={selectedProfile}
          onChange={(id) => {
            update({ profile: id, offset: null });
          }}
        />
      </div>

      {customers.isPending ? (
        <Loading label="Loading customers…" />
      ) : customers.isError ? (
        <ErrorView
          error={customers.error}
          context="Customers could not be loaded"
          onRetry={() => {
            void customers.refetch();
          }}
          back={{ to: "/profiles", label: "Profiles" }}
          subject="profile"
        />
      ) : customers.data.items.length === 0 ? (
        <Empty title={q ? `No customer refs contain “${q}”` : "No customers match these filters"}>
          <p>Try a shorter search or another segment.</p>
        </Empty>
      ) : (
        <>
          <div className="table-wrap" aria-busy={customers.isFetching}>
            <table className="table customers">
              <caption className="visually-hidden">Customers sorted by total spend, highest first</caption>
              <thead>
                <tr>
                  <th scope="col">Customer ref</th>
                  <th scope="col">Segments</th>
                  <th scope="col" className="num">
                    Orders
                  </th>
                  <th scope="col" className="num">
                    Total spend
                  </th>
                  <th scope="col">Last purchase</th>
                  <th scope="col" className="num">
                    Promising score
                  </th>
                  <th scope="col" className="num">
                    Traits matched
                  </th>
                </tr>
              </thead>
              <tbody>
                {customers.data.items.map((customer) => (
                  <tr key={customer.customer_ref}>
                    <th scope="row">
                      <Link
                        className="ref"
                        to={`/customers/${encodeURIComponent(customer.customer_ref)}?profile=${customers.data.profile_id}`}
                      >
                        {customer.customer_ref}
                      </Link>
                    </th>
                    <td>
                      <SegmentTags segments={customer.segments} />
                    </td>
                    <td className="num">{formatCount(customer.orders)}</td>
                    <td className="num">{formatMoney(customer.total_spend_cents)}</td>
                    <td>{formatDate(customer.last_purchase_at)}</td>
                    <td className="num">
                      {customer.promising_score === null ? "—" : formatScore(customer.promising_score)}
                    </td>
                    <td className="num">{formatCount(customer.matched_traits)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            label="Customer pages"
            total={customers.data.total}
            limit={customers.data.limit}
            offset={customers.data.offset}
            onChange={(next) => {
              update({ offset: next === 0 ? null : String(next) });
            }}
          />
        </>
      )}
    </>
  );
}

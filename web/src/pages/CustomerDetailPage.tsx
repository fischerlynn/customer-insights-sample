import { Link, useParams, useSearchParams } from "react-router";
import { useCustomer } from "../api/hooks";
import type { CustomerDetail } from "../api/types";
import { InsightPanel } from "../components/InsightPanel";
import { ErrorView, Loading } from "../components/States";
import { TierBadge } from "../components/TierBadge";
import { formatCount, formatDate, formatDateTime, formatMoney, formatNumber, formatScore, humanize } from "../format";

function PromisingPanel({ promising, segments }: Pick<CustomerDetail, "promising" | "segments">) {
  return (
    <section className="panel" aria-labelledby="promising-score-heading">
      <header className="panel__head">
        <h2 id="promising-score-heading">Promising score</h2>
        <TierBadge {...promising.provenance} showMethod />
      </header>
      <p className="big-figure">{promising.score === null ? "—" : formatScore(promising.score)}</p>
      <p className="panel__sub">
        {promising.method === "learned"
          ? "Produced by the learned model, which beat the simple rule on held-out history for this profile."
          : "Produced by the recency, frequency and spend rule. The learned model did not beat it by enough to be used."}
        {segments.includes("promising") ? " This customer is in the promising segment." : ""}
      </p>
    </section>
  );
}

function FeaturesPanel({ features }: { features: CustomerDetail["features"] }) {
  const entries = Object.entries(features);
  return (
    <section className="panel" aria-labelledby="features-heading">
      <header className="panel__head">
        <h2 id="features-heading">Features</h2>
      </header>
      {entries.length === 0 ? (
        <p className="muted">No features recorded.</p>
      ) : (
        <dl className="facts facts--grid">
          {entries.map(([key, value]) => (
            <div key={key}>
              <dt>{humanize(key)}</dt>
              <dd>{formatNumber(value)}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}

function TransactionsTable({ transactions }: { transactions: CustomerDetail["transactions"] }) {
  if (transactions.length === 0) return <p className="muted">No transactions.</p>;
  return (
    <div className="table-wrap">
      <table className="table table--compact">
        <caption className="visually-hidden">Latest transactions, newest first</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Category</th>
            <th scope="col">Channel</th>
            <th scope="col" className="num">
              Amount
            </th>
          </tr>
        </thead>
        <tbody>
          {transactions.map((transaction) => (
            <tr key={transaction.id}>
              <th scope="row">{formatDateTime(transaction.occurred_at)}</th>
              <td>{transaction.category}</td>
              <td>{transaction.channel}</td>
              <td className="num">{formatMoney(transaction.amount_cents)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CustomerBody({ customer }: { customer: CustomerDetail }) {
  return (
    <>
      <header className="profile-head">
        <p className="breadcrumb">
          <Link to={`/customers?profile=${customer.profile_id}`}>Customers</Link>
        </p>
        <h1 className="page__title ref">{customer.customer_ref}</h1>
        <dl className="facts facts--inline">
          <div>
            <dt>Segments</dt>
            <dd>{customer.segments.length > 0 ? customer.segments.map(humanize).join(", ") : "None"}</dd>
          </div>
          <div>
            <dt>Orders</dt>
            <dd>{formatCount(customer.orders)}</dd>
          </div>
          <div>
            <dt>Total spend</dt>
            <dd>{formatMoney(customer.total_spend_cents)}</dd>
          </div>
          <div>
            <dt>First purchase</dt>
            <dd>{formatDate(customer.first_purchase_at)}</dd>
          </div>
          <div>
            <dt>Last purchase</dt>
            <dd>{formatDate(customer.last_purchase_at)}</dd>
          </div>
        </dl>
      </header>
      <div className="profile-grid">
        <div className="profile-grid__main">
          <InsightPanel insight={customer.insight} />
        </div>
        <aside className="profile-grid__side" aria-label="Scores and features">
          <PromisingPanel promising={customer.promising} segments={customer.segments} />
          <FeaturesPanel features={customer.features} />
        </aside>
      </div>
      <section className="section" aria-labelledby="transactions-heading">
        <h2 id="transactions-heading">Recent transactions</h2>
        <TransactionsTable transactions={customer.transactions} />
      </section>
    </>
  );
}

export function CustomerDetailPage() {
  const { ref = "" } = useParams();
  const [params] = useSearchParams();
  const customer = useCustomer(ref, params.get("profile") ?? undefined);
  if (customer.isPending) return <Loading label="Loading customer…" />;
  if (customer.isError) {
    return (
      <ErrorView
        error={customer.error}
        context="The customer could not be loaded"
        subject="customer"
        back={{ to: "/customers", label: "Customers" }}
        onRetry={() => {
          void customer.refetch();
        }}
        asPage
      />
    );
  }
  return <CustomerBody customer={customer.data} />;
}

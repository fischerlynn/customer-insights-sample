import { Link } from "react-router";

export function NotFoundPage() {
  return (
    <section className="state state--empty" aria-labelledby="not-found-heading">
      <h1 id="not-found-heading" className="state__title">
        There is no page at this address
      </h1>
      <p className="state__body">
        <Link to="/profiles">Go to profiles</Link>
      </p>
    </section>
  );
}

import { TierBadge } from "./TierBadge";
import { TIER_ORDER, TIERS } from "./tiers";

/** The four tiers and the rule behind them. */
export function TierLegend({ headingLevel = 2 }: { headingLevel?: 2 | 3 }) {
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return (
    <section className="legend" aria-labelledby="tier-legend-heading">
      <Heading id="tier-legend-heading" className="legend__title">
        Each tier must earn its place
      </Heading>
      <p className="legend__lede">
        Every number and sentence carries a badge saying what produced it. Work starts in the cheapest tier and moves up only
        when the simpler method is shown to fall short.
      </p>
      <dl className="legend__list">
        {TIER_ORDER.map((tier) => (
          <div key={tier} className="legend__item" data-tier={tier}>
            <dt>
              <TierBadge tier={tier} />
            </dt>
            <dd>{TIERS[tier].meaning}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

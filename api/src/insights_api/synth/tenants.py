"""Behaviour recipes for the two demo tenants.

Each tenant is a mix of customer *segments*. A segment says how a customer
behaves in their first days, how often they buy afterwards, how much, in
which categories and channels, and how long they stay.

The recipes are tuned so the two tenants show both outcomes of the model gate:

* ``orchard`` (retail): the customers who become valuable start with *small*
  baskets spread over *several categories*, mostly in the app, while one-off
  gift buyers start with one large basket. A recency/frequency/spend rule ranks
  the gift buyers first and misses the explorers; a fitted model that sees
  category breadth and channel mix does not. So the learned model wins.
* ``harbor`` (travel): frequent travellers differ from everyone else mainly in
  how often and how recently they book, which is exactly what the rule
  measures. Many of them stop booking without warning, and holidaymakers
  occasionally take one large trip, so neither scorer is near perfect; the
  model has nothing systematic to add, so the simpler rule is kept.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Segment:
    name: str
    share: float  # probability that a new customer belongs to this segment
    early_orders: tuple[tuple[int, float], ...]  # (count, probability) of orders at the start
    early_window_days: float  # those early orders fall within this many days of the first one
    rate_per_day: float  # purchase rate after the early window
    lifetime_days: float  # mean of an exponential lifetime
    basket_mean: float  # mean basket in currency units (lognormal)
    basket_sigma: float
    first_basket_factor: float  # multiplier on the very first basket
    category_loyalty: float  # chance a purchase reuses the customer's home category
    channel_weights: tuple[float, ...]  # aligned with Tenant.channels


@dataclass(frozen=True, slots=True)
class Tenant:
    slug: str
    categories: tuple[str, ...]
    channels: tuple[str, ...]
    customers: int
    default_seed: int
    segments: tuple[Segment, ...]


ORCHARD = Tenant(
    slug="orchard",
    categories=(
        "home",
        "kitchen",
        "garden",
        "apparel",
        "footwear",
        "toys",
        "books",
        "beauty",
        "outdoor",
        "stationery",
        "pets",
        "crafts",
    ),
    channels=("store", "online", "app"),
    customers=2500,
    default_seed=11,
    segments=(
        Segment(
            name="explorer",
            share=0.11,
            early_orders=((2, 0.45), (3, 0.40), (4, 0.15)),
            early_window_days=30,
            rate_per_day=1 / 10,
            lifetime_days=900,
            basket_mean=38.0,
            basket_sigma=0.45,
            first_basket_factor=0.8,
            category_loyalty=0.05,
            channel_weights=(0.10, 0.15, 0.75),
        ),
        Segment(
            name="gifter",
            share=0.17,
            early_orders=((1, 0.75), (2, 0.25)),
            early_window_days=30,
            rate_per_day=1 / 240,
            lifetime_days=200,
            basket_mean=70.0,
            basket_sigma=0.40,
            first_basket_factor=3.2,
            category_loyalty=0.95,
            channel_weights=(0.45, 0.50, 0.05),
        ),
        Segment(
            name="regular",
            share=0.72,
            early_orders=((1, 0.45), (2, 0.40), (3, 0.15)),
            early_window_days=30,
            rate_per_day=1 / 40,
            lifetime_days=420,
            basket_mean=34.0,
            basket_sigma=0.50,
            first_basket_factor=1.0,
            category_loyalty=0.90,
            channel_weights=(0.50, 0.40, 0.10),
        ),
    ),
)

_HARBOR_CHANNELS = (
    0.35,
    0.35,
    0.20,
    0.10,
)  # identical for every segment: channel carries no signal

HARBOR = Tenant(
    slug="harbor",
    categories=(
        "flights",
        "hotels",
        "rail",
        "car_hire",
        "tours",
        "cruises",
        "insurance",
        "lounge",
        "transfers",
        "packages",
    ),
    channels=("web", "app", "agent", "phone"),
    customers=2500,
    default_seed=23,
    segments=(
        Segment(
            name="frequent_traveller",
            share=0.12,
            early_orders=((3, 0.4), (4, 0.4), (5, 0.2)),
            early_window_days=5,
            rate_per_day=1 / 3,
            lifetime_days=300,  # short: many stop booking, which no history can foresee
            basket_mean=65.0,
            basket_sigma=0.5,
            first_basket_factor=1.0,
            category_loyalty=0.40,
            channel_weights=_HARBOR_CHANNELS,
        ),
        Segment(
            name="holidaymaker",
            share=0.58,
            early_orders=((1, 0.85), (2, 0.15)),
            early_window_days=30,
            rate_per_day=1 / 90,
            lifetime_days=600,
            basket_mean=380.0,
            basket_sigma=1.1,  # the occasional large trip puts some in the valuable group
            first_basket_factor=0.35,  # first booking is a modest one
            category_loyalty=0.40,
            channel_weights=_HARBOR_CHANNELS,
        ),
        Segment(
            name="one_off",
            share=0.30,
            early_orders=((1, 1.0),),
            early_window_days=30,
            rate_per_day=1 / 900,
            lifetime_days=150,
            basket_mean=60.0,
            basket_sigma=0.6,
            first_basket_factor=1.0,
            category_loyalty=0.40,
            channel_weights=_HARBOR_CHANNELS,
        ),
    ),
)

TENANTS: dict[str, Tenant] = {ORCHARD.slug: ORCHARD, HARBOR.slug: HARBOR}

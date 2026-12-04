"""Profile of the most valuable customers, its holdout test and the promising scorer.

Pure numpy and scikit-learn: no web framework, no database.
"""

from insights_api.analytics.insight import CustomerClaim, CustomerInsight, customer_insight
from insights_api.analytics.profile import build_profile

__all__ = ["CustomerClaim", "CustomerInsight", "build_profile", "customer_insight"]

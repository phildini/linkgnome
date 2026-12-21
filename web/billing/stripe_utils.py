"""Helpers for reading Stripe objects.

Stripe's SDK returns ``StripeObject`` instances, which support item access but
do not implement ``dict.get``. These helpers keep the billing code working with
both plain dicts (tests) and real Stripe objects (production).
"""


def obj_get(obj, key, default=None):
    if obj is None:
        return default
    try:
        return obj[key]
    except (KeyError, TypeError):
        return default


def obj_metadata(obj) -> dict:
    metadata = obj_get(obj, "metadata", {}) or {}
    if hasattr(metadata, "to_dict"):
        return metadata.to_dict()
    try:
        return dict(metadata)
    except (TypeError, ValueError):
        return {}

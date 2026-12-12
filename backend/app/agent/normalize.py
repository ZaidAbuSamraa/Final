"""Normalize raw tool records into ProductRecord, then de-duplicate across sources.

Policy: never fill a gap with a guess. Missing values stay None and are listed in
`missing_fields`; disagreements between sources are kept in `conflicts`.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ..schemas import FieldConflict, ProductRecord, SourceRef
from .rules import extract_specs
from .tools.fx import FxService, FxUnavailable

_FILLER = {"the", "new", "with", "and", "inch", "inches", "laptop", "smartphone", "phone", "tablet", "edition",
           "space", "grey", "gray", "silver", "black", "white", "gold", "blue", "starlight", "midnight", "plum",
           "wireless", "-", "gb", "5g"}


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _availability_from_stock(stock: int | None) -> str:
    if stock is None:
        return "unknown"
    if stock <= 0:
        return "out_of_stock"
    if stock <= 3:
        return "low_stock"
    return "in_stock"


_STATUS_MAP = {"in stock": "in_stock", "low stock": "low_stock", "out of stock": "out_of_stock"}


def _specs_from_text(text: str) -> dict[str, Any]:
    specs: dict[str, Any] = {}
    for req in extract_specs(text):
        value: Any = req.value
        try:
            value = float(value) if "." in value else int(value)
        except ValueError:
            pass
        specs[req.name] = value
    return specs


async def normalize_raw(raw: dict[str, Any], fx: FxService, target_currency: str, stale_after_days: int) -> tuple[ProductRecord, list[str]]:
    """Returns the normalized record and any warnings (e.g. a currency that could not be converted)."""
    warnings: list[str] = []
    now = datetime.now(timezone.utc)
    source = raw["source"]
    retrieved_at = _parse_dt(raw.get("retrieved_at")) or now

    if source == "catalog":
        specs = dict(raw.get("specs") or {})
        availability = _availability_from_stock(raw.get("stock"))
        data_updated_at = _parse_dt(raw.get("last_updated"))
    else:
        specs = _specs_from_text(f"{raw.get('name', '')}. {raw.get('description', '')}")
        status = (raw.get("availability_status") or "").lower()
        availability = _STATUS_MAP.get(status) or _availability_from_stock(raw.get("stock"))
        # live API: the price is current at retrieval time
        data_updated_at = retrieved_at

    is_stale = bool(data_updated_at and (now - data_updated_at).days > stale_after_days)
    price = raw.get("price")
    price = float(price) if isinstance(price, (int, float)) and price > 0 else None
    currency = raw.get("currency")

    price_converted = fx_rate = fx_source = None
    missing: list[str] = []
    if price is None:
        missing.append("price")
    elif currency:
        try:
            price_converted, fx_rate, fx_source = await fx.convert(price, currency, target_currency)
            fx_rate = round(fx_rate, 6)
        except FxUnavailable as exc:
            missing.append("price_converted")
            warnings.append(f"could not convert {currency} to {target_currency}: {exc}")
    if availability == "unknown":
        missing.append("availability")
    if raw.get("rating") is None:
        missing.append("rating")
    if not specs:
        missing.append("specs")

    key = f"{source}:{raw['source_id']}"
    ref = SourceRef(source=source, source_id=str(raw["source_id"]), url=raw["url"], retrieved_at=retrieved_at,
                    price=price, currency=currency)
    record = ProductRecord(
        product_key=key, name=raw["name"], brand=raw.get("brand"), category=raw.get("category"),
        price=price, currency=currency, price_converted=price_converted, target_currency=target_currency,
        fx_rate=fx_rate, fx_source=fx_source, availability=availability, stock=raw.get("stock"),
        rating=raw.get("rating"), specs=specs, source=source, source_id=str(raw["source_id"]),
        source_url=raw["url"], retrieved_at=retrieved_at, data_updated_at=data_updated_at,
        is_stale=is_stale, missing_fields=missing, sources=[ref],
    )
    return record, warnings


# --------------------------------------------------------------------------- #
# De-duplication
# --------------------------------------------------------------------------- #
def name_tokens(record: ProductRecord) -> set[str]:
    text = record.name.lower()
    if record.brand:
        text = text.replace(record.brand.lower(), " ")
    return {t for t in re.findall(r"[a-z0-9]+", text) if t not in _FILLER}


def is_duplicate(a: ProductRecord, b: ProductRecord) -> bool:
    if a.source == b.source and a.source_id == b.source_id:
        return True
    if a.brand and b.brand and a.brand.lower() != b.brand.lower():
        return False
    ta, tb = name_tokens(a), name_tokens(b)
    if not ta or not tb:
        return False
    jaccard = len(ta & tb) / len(ta | tb)
    models_a = {t for t in ta if any(c.isdigit() for c in t)}
    models_b = {t for t in tb if any(c.isdigit() for c in t)}
    if models_a != models_b:  # "iPhone 13" must not merge with "iPhone 13 Pro"... unless the model numbers match
        return False
    return jaccard >= 0.75


def _completeness(r: ProductRecord) -> int:
    return len(r.specs) + (r.price is not None) * 3 + (r.availability != "unknown") * 2 + (r.rating is not None)


def _merge(primary: ProductRecord, other: ProductRecord) -> ProductRecord:
    merged = primary.model_copy(deep=True)
    merged.sources.extend(other.sources)
    for k, v in other.specs.items():
        merged.specs.setdefault(k, v)

    # Price conflict: compare in the target currency.
    if primary.price_converted is not None and other.price_converted is not None:
        a, b = primary.price_converted, other.price_converted
        if abs(a - b) / max(a, b) > 0.02:
            # Resolution: trust the fresher source; the alternative value stays visible.
            fresher = other if (primary.is_stale and not other.is_stale) else primary
            merged.conflicts.append(FieldConflict(
                field="price",
                values=[{"source": primary.product_key, "value": a, "currency": primary.target_currency,
                         "stale": primary.is_stale},
                        {"source": other.product_key, "value": b, "currency": other.target_currency,
                         "stale": other.is_stale}],
                resolution=f"using {fresher.product_key} (fresher data); both values shown",
            ))
            if fresher is other:
                merged.price, merged.currency = other.price, other.currency
                merged.price_converted, merged.fx_rate, merged.fx_source = other.price_converted, other.fx_rate, other.fx_source
                merged.is_stale = other.is_stale
                merged.data_updated_at = other.data_updated_at
    elif merged.price is None and other.price is not None:
        merged.price, merged.currency = other.price, other.currency
        merged.price_converted, merged.fx_rate, merged.fx_source = other.price_converted, other.fx_rate, other.fx_source

    if other.availability != "unknown" and primary.availability != "unknown" and other.availability != primary.availability:
        fresher = other if (primary.is_stale and not other.is_stale) else primary
        merged.conflicts.append(FieldConflict(
            field="availability",
            values=[{"source": primary.product_key, "value": primary.availability},
                    {"source": other.product_key, "value": other.availability}],
            resolution=f"using {fresher.product_key} (fresher data)",
        ))
        merged.availability, merged.stock = fresher.availability, fresher.stock
    elif merged.availability == "unknown":
        merged.availability, merged.stock = other.availability, other.stock
    if merged.rating is None:
        merged.rating = other.rating
    merged.missing_fields = [
        f for f in merged.missing_fields
        if not ((f == "price" and merged.price is not None)
                or (f == "availability" and merged.availability != "unknown")
                or (f == "rating" and merged.rating is not None)
                or (f == "specs" and merged.specs))
    ]
    return merged


def deduplicate(records: list[ProductRecord]) -> tuple[list[ProductRecord], list[dict[str, Any]]]:
    """Merge duplicates (same source id, or same brand + model across sources)."""
    out: list[ProductRecord] = []
    merges: list[dict[str, Any]] = []
    for rec in records:
        match_idx = next((i for i, existing in enumerate(out) if is_duplicate(existing, rec)), None)
        if match_idx is None:
            out.append(rec)
            continue
        existing = out[match_idx]
        if existing.source == rec.source and existing.source_id == rec.source_id:
            continue  # same record returned twice (e.g. by two searches)
        primary, other = (existing, rec) if _completeness(existing) >= _completeness(rec) else (rec, existing)
        out[match_idx] = _merge(primary, other)
        merges.append({"kept": primary.product_key, "merged": other.product_key,
                       "conflicts": [c.field for c in out[match_idx].conflicts]})
    return out, merges

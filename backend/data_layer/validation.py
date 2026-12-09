"""Catalogue validation. Runs at start-up and in the test-suite.

Rejects records that would mislead users: missing sources, non-https links,
homepage instead of product links, unknown categories or attribute values,
negative prices, invented certification kinds, banned absolute claims.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from ..engine.ecoscore import MATERIAL_SCORES, REUSE_SCORES, EOL_SCORES, PACKAGING_SCORES
from ..engine.query_parser import CATEGORIES, PRODUCT_TYPES

REQUIRED = [
    "id", "name", "brand", "category", "product_type", "swap_group", "description", "availability",
    "purchase_url", "retailer", "materials", "packaging", "certifications", "attrs", "sources", "verification",
]
AVAILABILITY = {"in_stock", "sold_out", "partial", "unknown"}
CERT_KINDS = {"third_party_product", "energy_label", "company_level", "quality_mgmt", "claim"}
BANNED = re.compile(r"(100\s*%\s*eco[\s-]?friendly|zero\s*carbon|completely\s+sustainable|100\s*%\s*sustainable|"
                    r"carbon\s*neutral\s*product)", re.I)
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,80}$")


class ValidationError(Exception):
    pass


def _https(url: str | None) -> bool:
    if not url or not isinstance(url, str):
        return False
    u = urlparse(url)
    return u.scheme == "https" and bool(u.netloc)


def validate_product(p: dict) -> list[str]:
    errs: list[str] = []
    pid = p.get("id", "<no id>")
    for field in REQUIRED:
        if field not in p:
            errs.append(f"{pid}: missing field '{field}'")
    if errs:
        return errs

    if not ID_RE.match(p["id"]):
        errs.append(f"{pid}: id must be lowercase kebab-case")
    if p["category"] not in CATEGORIES:
        errs.append(f"{pid}: unknown category '{p['category']}'")
    if p["swap_group"] not in PRODUCT_TYPES:
        errs.append(f"{pid}: unknown swap_group '{p['swap_group']}'")
    elif p["category"] != PRODUCT_TYPES[p["swap_group"]][0]:
        errs.append(f"{pid}: swap_group '{p['swap_group']}' does not belong to category '{p['category']}'")
    if p["availability"] not in AVAILABILITY:
        errs.append(f"{pid}: bad availability '{p['availability']}'")

    for field in ("price_inr", "mrp_inr"):
        v = p.get(field)
        if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0):
            errs.append(f"{pid}: {field} must be a positive number or null")
    if p.get("price_inr") and p.get("mrp_inr") and p["price_inr"] > p["mrp_inr"]:
        errs.append(f"{pid}: price above MRP")

    if not _https(p["purchase_url"]):
        errs.append(f"{pid}: purchase_url must be an https URL")
    else:
        path = urlparse(p["purchase_url"]).path
        if path in ("", "/"):
            errs.append(f"{pid}: purchase_url points to a homepage, not a product page")
    if p.get("image_url") is not None and not _https(p["image_url"]):
        errs.append(f"{pid}: image_url must be https or null")
    if p.get("image") is not None and not str(p["image"]).startswith(("images/", "/images/", "http")):
        errs.append(f"{pid}: image must be a local images/ path or null")

    if not p["sources"]:
        errs.append(f"{pid}: at least one source is required")
    for s in p["sources"]:
        if not _https(s.get("url")):
            errs.append(f"{pid}: every source url must be https")
    if p["verification"] not in ("page", "listing"):
        errs.append(f"{pid}: verification must be 'page' or 'listing'")

    for m in p["materials"]:
        if not isinstance(m, list) or len(m) != 3 or m[2] not in ("verified", "inferred", "unknown", "typical"):
            errs.append(f"{pid}: materials entries must be [part, material, verified|inferred|unknown|typical]")

    if not isinstance(p["packaging"], dict) or p["packaging"].get("status") not in ("verified", "unknown"):
        errs.append(f"{pid}: packaging.status must be verified|unknown")

    for c in p["certifications"]:
        if c.get("kind") not in CERT_KINDS:
            errs.append(f"{pid}: certification kind '{c.get('kind')}' invalid")

    attrs = p["attrs"]
    checks = {
        "material_key": MATERIAL_SCORES,
        "reuse_class": REUSE_SCORES,
        "eol": EOL_SCORES,
        "packaging_class": PACKAGING_SCORES,
    }
    for key, table in checks.items():
        value = attrs.get(key)
        if value is not None and value not in table:
            errs.append(f"{pid}: attrs.{key} '{value}' is not a known value")
    if attrs.get("contains_plastic") not in (True, False, "unknown"):
        errs.append(f"{pid}: attrs.contains_plastic must be true, false or 'unknown'")
    wm = attrs.get("warranty_months")
    if wm is not None and (not isinstance(wm, (int, float)) or wm < 0):
        errs.append(f"{pid}: attrs.warranty_months must be a non-negative number")

    for field in ("name", "description", "claims"):
        value = p.get(field)
        texts = value if isinstance(value, list) else [value]
        for t in texts:
            if isinstance(t, str) and BANNED.search(t):
                errs.append(f"{pid}: banned absolute claim in {field}: '{t}'")
    return errs


def validate_catalogue(products: list[dict]) -> None:
    errors: list[str] = []
    seen: set[str] = set()
    for p in products:
        errors.extend(validate_product(p))
        if p.get("id") in seen:
            errors.append(f"{p.get('id')}: duplicate id")
        seen.add(p.get("id"))
    if errors:
        raise ValidationError("Catalogue validation failed:\n  - " + "\n  - ".join(errors))

"""Hybrid content-based recommendation engine.

Pipeline (each stage is reported back to the UI in `pipeline`):

    query -> preprocessing -> requirement extraction -> candidate hardening
          -> TF-IDF cosine similarity -> Eco Score integration
          -> weighted ranking -> explanations

Final score (every input normalised to 0..1):

    score = 0.45 * relevance
          + 0.25 * eco_score / 100
          + 0.10 * budget_fit
          + 0.10 * durability
          + 0.10 * preference_match

Relevance blends an exact product-type match, a category match and TF-IDF
cosine similarity, so a highly sustainable but irrelevant product can never
outrank a relevant one. Hard constraints (budget, category, material,
availability) are applied before scoring and every exclusion is counted, so the
UI can explain why a product list is short instead of padding it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .ecoscore import compute_eco_score, EcoScore
from .query_parser import parse_query, Requirements, CATEGORIES, PRODUCT_TYPES, MATERIAL_FAMILY
from .text import preprocess, tokenize

WEIGHTS = {"relevance": 0.45, "eco": 0.25, "budget": 0.10, "durability": 0.10, "preference": 0.10}
MIN_RELEVANCE = 0.22
MIN_ABS_COSINE = 0.20  # a free-text match below this is noise, not relevance
COS_SCALE = 0.35       # cosine 0.35+ is treated as a strong textual match (0..1)
REUSABLE_CLASSES = {"durable_reusable", "durable_appliance", "reusable_long", "refill_system", "reusable_months"}
AVAILABILITY_FACTOR = {"in_stock": 1.0, "partial": 0.97, "unknown": 0.94, "sold_out": 0.85}


def _doc_text(p: dict) -> str:
    """Field-weighted document for TF-IDF indexing (name and type weigh most)."""
    parts = [
        (p["name"] + " ") * 3,
        (p.get("product_type", "") + " ") * 3,
        (p["swap_group"].replace("_", " ") + " ") * 2,
        CATEGORIES.get(p["category"], p["category"]),
        p.get("brand", ""),
        " ".join(str(m[1]) for m in p.get("materials", [])),
        p.get("description", ""),
        (" ".join(p.get("tags", [])) + " ") * 2,
        " ".join(str(v) for v in (p.get("specs") or {}).values()),
    ]
    return preprocess(" ".join(parts))


def material_keys_for(words: Iterable[str]) -> set[str]:
    keys: set[str] = set()
    for word in words:
        keys |= MATERIAL_FAMILY.get(word, set())
    return keys


@dataclass
class Indexed:
    product: dict
    eco: EcoScore


class Recommender:
    def __init__(self, products: list[dict]):
        if not products:
            raise ValueError("Recommender needs at least one product")
        self.items = [Indexed(p, compute_eco_score(p)) for p in products]
        self.by_id = {it.product["id"]: it for it in self.items}
        self.vectorizer = TfidfVectorizer(
            analyzer="word", tokenizer=str.split, lowercase=False, token_pattern=None,
            ngram_range=(1, 2), sublinear_tf=True,
        )
        self.matrix = self.vectorizer.fit_transform([_doc_text(it.product) for it in self.items])

    # ------------------------------------------------------------------ cards
    @staticmethod
    def card(p: dict, eco: EcoScore) -> dict:
        return {
            "id": p["id"],
            "name": p["name"],
            "brand": p["brand"],
            "category": p["category"],
            "category_label": CATEGORIES.get(p["category"], p["category"]),
            "product_type": p.get("product_type"),
            "swap_group": p["swap_group"],
            "price_inr": p.get("price_inr"),
            "mrp_inr": p.get("mrp_inr"),
            "price_note": p.get("price_note"),
            "availability": p.get("availability"),
            "image": p.get("image"),
            "image_url": p.get("image_url"),
            "eco": {"total": eco.total, "grade": eco.grade, "evidence_coverage": round(eco.evidence_coverage, 3)},
            "material_key": p["attrs"].get("material_key"),
            "tags": p.get("tags", []),
            "verified_on": p.get("verified_on"),
            "verification": p.get("verification"),
        }

    def detail(self, product_id: str) -> dict | None:
        it = self.by_id.get(product_id)
        if not it:
            return None
        p = it.product
        d = self.card(p, it.eco)
        d.update({
            "description": p.get("description"),
            "materials": p.get("materials", []),
            "specs": p.get("specs", {}),
            "packaging": p.get("packaging", {}),
            "certifications": p.get("certifications", []),
            "claims": p.get("claims", []),
            "sources": p.get("sources", []),
            "retailer": p.get("retailer"),
            "purchase_url": p.get("purchase_url"),
            "eco": it.eco.to_dict(),
            "attrs": p.get("attrs", {}),
        })
        return d

    # --------------------------------------------------------------- helpers
    def _similarities(self, query: str) -> list[float]:
        q = preprocess(query)
        if not q.strip():
            return [0.0] * len(self.items)
        qv = self.vectorizer.transform([q])
        return [float(x) for x in cosine_similarity(qv, self.matrix)[0]]

    def _preference_match(self, p: dict, req: Requirements) -> tuple[float, list[str]]:
        reasons: list[str] = []
        checks: list[bool] = []

        if req.materials:
            keys = material_keys_for(req.materials)
            ok = p["attrs"].get("material_key") in keys
            checks.append(ok)
            if ok:
                reasons.append(f"Material matches your preference ({p['attrs'].get('material_key', '').replace('_', ' ')})")
        if req.plastic_free():
            ok = p["attrs"].get("contains_plastic") is False
            checks.append(ok)
            if ok:
                reasons.append("Recorded as plastic-free")
        if "refillable" in req.sustainability:
            ok = p["attrs"].get("reuse_class") in {"refill_system", "consumable_refill"}
            checks.append(ok)
            if ok:
                reasons.append("Refill-based, so the container is reused")
        if "compostable" in req.sustainability:
            ok = str(p["attrs"].get("eol", "")).startswith(("home_compostable", "compostable", "industrial_compostable"))
            checks.append(ok)
            if ok:
                reasons.append("Compostable at end of life")
        if "recycled" in req.sustainability:
            ok = p["attrs"].get("material_key") in {"recycled_paper", "recycled_plastic"}
            checks.append(ok)
            if ok:
                reasons.append("Made with recycled material")
        if req.uses:
            tags = {t.lower() for t in p.get("tags", [])}
            hits = [u for u in req.uses if u in tags]
            checks.append(bool(hits))
            if hits:
                reasons.append("Tagged for " + ", ".join(hits))
        if not checks:
            for t in p.get("tags", [])[:2]:
                reasons.append(f"Popular for {t}")
            return 0.5, reasons
        return sum(checks) / len(checks), reasons

    def _hard_filter(self, it: Indexed, req: Requirements, filters: dict) -> str | None:
        """Return a rejection reason, or None if the product survives."""
        p = it.product
        price = p.get("price_inr")
        budget = filters.get("max_price") or req.budget_max
        if budget and (price is None or price > budget):
            return f"above ₹{int(budget):,}"
        if req.budget_min and (price is None or price < req.budget_min):
            return "below minimum price"
        if filters.get("category") and p["category"] != filters["category"]:
            return "different category"
        if req.categories and not filters.get("category") and p["category"] not in req.categories:
            return "different category"
        if req.product_types and p["swap_group"] not in req.product_types:
            return "different product type"
        if filters.get("material"):
            keys = material_keys_for([filters["material"]])
            if p["attrs"].get("material_key") not in keys:
                return "different material"
        if filters.get("reusable_only") and p["attrs"].get("reuse_class") not in REUSABLE_CLASSES:
            return "not reusable"
        if filters.get("min_eco") and it.eco.total < int(filters["min_eco"]):
            return f"Eco Score below {int(filters['min_eco'])}"
        if req.plastic_free() and p["attrs"].get("contains_plastic") is True:
            return "contains plastic"
        if filters.get("availability") == "in_stock" and p.get("availability") != "in_stock":
            return "not in stock"
        return None

    # ---------------------------------------------------------------- search
    def search(self, query: str, filters: dict | None = None, limit: int = 24) -> dict:
        filters = filters or {}
        req = parse_query(query or "")
        sims = self._similarities(query or "")
        max_sim = max(sims) if sims else 0.0

        rejected: dict[str, int] = {}
        candidates: list[tuple[Indexed, float]] = []
        for it, sim in zip(self.items, sims):
            reason = self._hard_filter(it, req, filters)
            if reason:
                rejected[reason] = rejected.get(reason, 0) + 1
                continue
            candidates.append((it, sim))

        lowest_price = min((it.product["price_inr"] for it, _ in candidates if it.product.get("price_inr")), default=0)
        browse_mode = not (query or "").strip()
        scored: list[dict] = []
        for it, sim in candidates:
            p = it.product
            cos_norm = min(1.0, sim / COS_SCALE)
            type_match = 1.0 if p["swap_group"] in req.product_types else 0.0
            category_match = 1.0 if p["category"] in req.categories else 0.0
            if browse_mode:
                # No text to match: every product that passed the filters is equally
                # relevant, and the order then comes from the Eco Score and the sort.
                relevance = 1.0
            elif req.product_types:
                relevance = 0.62 * type_match + 0.24 * cos_norm + 0.14 * category_match
            elif req.categories:
                relevance = 0.55 * category_match + 0.45 * cos_norm
            else:
                # No structured requirement was understood: only a genuinely similar
                # description counts, so an unrelated query returns nothing.
                if sim < MIN_ABS_COSINE:
                    continue
                relevance = 0.85 * cos_norm + 0.15 * category_match
            if not browse_mode and relevance < MIN_RELEVANCE:
                continue

            budget = filters.get("max_price") or req.budget_max
            price = p.get("price_inr")
            budget_fit = 1.0 if (budget and price is not None and price <= budget) else (0.5 if not budget else 0.0)
            if req.product_types and price:
                budget_fit = lowest_price / price
            durability = min(1.0, (it.eco.component("durability").points / 10))
            pref, reasons = self._preference_match(p, req)

            score = (WEIGHTS["relevance"] * relevance
                     + WEIGHTS["eco"] * (it.eco.total / 100)
                     + WEIGHTS["budget"] * budget_fit
                     + WEIGHTS["durability"] * durability
                     + WEIGHTS["preference"] * pref)
            score *= AVAILABILITY_FACTOR.get(p.get("availability", "unknown"), 0.9)

            why: list[str] = []
            if type_match:
                why.append(f"Matches the {p['swap_group'].replace('_', ' ')} you asked for")
            elif category_match:
                why.append(f"In the {CATEGORIES.get(p['category'], p['category']).lower()} category you asked for")
            if cos_norm > 0.5:
                why.append("High textual similarity to your description")
            if budget and price is not None:
                why.append(f"₹{int(price):,} — within your ₹{int(budget):,} budget")
            why.append(f"Eco Score {it.eco.total}/100 ({it.eco.grade})")
            why.extend(reasons[:2])

            card = self.card(p, it.eco)
            card["score"] = round(score, 4)
            card["breakdown"] = {
                "relevance": round(relevance, 3),
                "eco": round(it.eco.total / 100, 3),
                "budget": round(budget_fit, 3),
                "durability": round(durability, 3),
                "preference": round(pref, 3),
            }
            card["why"] = why
            scored.append(card)

        sort = filters.get("sort", "relevance")
        if sort == "price_asc":
            scored.sort(key=lambda c: (c["price_inr"] is None, c["price_inr"] or 0))
        elif sort == "price_desc":
            scored.sort(key=lambda c: -(c["price_inr"] or 0))
        elif sort == "eco":
            scored.sort(key=lambda c: -c["eco"]["total"])
        else:
            scored.sort(key=lambda c: -c["score"])

        results = scored[:limit]
        pipeline = [
            {"stage": "Query pre-processing", "detail": "lower-case, tokenise, remove stop words, stem, expand synonyms"},
            {"stage": "Requirement extraction", "detail": ", ".join(req.summary()) or "no explicit constraints detected"},
            {"stage": "Hard constraints", "detail": f"{len(candidates)} of {len(self.items)} products passed"},
            {"stage": "TF-IDF cosine similarity", "detail": f"max similarity {max_sim:.2f} across the catalogue"},
            {"stage": "Eco Score integration", "detail": "25% of the final rank comes from the Eco Score"},
            {"stage": "Ranking", "detail": f"{len(results)} recommendations returned"},
        ]
        message = None
        if not results:
            plastic_rejections = rejected.get("contains plastic", 0)
            if plastic_rejections and not req.unsupported:
                message = (f"{plastic_rejections} matching product(s) were excluded because you asked for plastic-free: each of them "
                           "has a plastic part recorded (for example nylon toothbrush bristles or a plastic lid). EcoFind will not "
                           "call a product plastic-free when the record says otherwise.")
            elif req.unsupported:
                message = (f"EcoFind does not cover {', '.join(req.unsupported)} yet. The catalogue focuses on reusable "
                           "drinkware, kitchen, storage, personal care, cleaning, energy, stationery, bags, clothing and composting.")
            elif req.product_types or req.categories:
                what = ", ".join(req.product_types or req.categories)
                message = (f"No verified product in the catalogue matches '{what}'"
                           + (f" under ₹{int(filters.get('max_price') or req.budget_max):,}" if (filters.get('max_price') or req.budget_max) else "")
                           + ". Rather than pad the list with unrelated items, EcoFind returns nothing here.")
            else:
                message = ("I could not map that description to any product type in the catalogue. Try naming the product "
                           "(for example 'stainless steel water bottle' or 'bamboo toothbrush').")

        note = None
        plastic_rejections = rejected.get("contains plastic", 0)
        if results and plastic_rejections:
            note = (f"{plastic_rejections} further matching product(s) were excluded because you asked for plastic-free "
                    "and their records include a plastic part.")
        elif results and req.budget_max and rejected.get(f"above ₹{int(req.budget_max):,}"):
            note = (f"{rejected[f'above ₹{int(req.budget_max):,}']} product(s) of this type were excluded for costing "
                    f"more than ₹{int(req.budget_max):,}.")

        return {
            "query": query,
            "requirements": req.to_dict(),
            "results": results,
            "pipeline": pipeline,
            "rejected": rejected,
            "message": message,
            "note": note,
            "total": len(scored),
        }

    # --------------------------------------------------------- alternatives
    def alternatives(self, product_id: str, budget: float | None = None, limit: int = 6) -> list[dict]:
        """Same swap group, strictly higher Eco Score, budget respected."""
        base = self.by_id.get(product_id)
        if not base:
            return []
        out: list[dict] = []
        for it in self.items:
            p = it.product
            if p["id"] == product_id or p["swap_group"] != base.product["swap_group"]:
                continue
            if it.eco.total <= base.eco.total:
                continue
            if budget and p.get("price_inr") is not None and p["price_inr"] > budget:
                continue
            card = self.card(p, it.eco)
            card["eco_delta"] = it.eco.total - base.eco.total
            out.append(card)
        out.sort(key=lambda c: (c["price_inr"] or math.inf, -c["eco_delta"]))
        return out[:limit]

    def by_group(self, swap_group: str) -> list[Indexed]:
        return [it for it in self.items if it.product["swap_group"] == swap_group]

    def featured(self, limit: int = 6) -> list[dict]:
        scored = []
        for it in self.items:
            p = it.product
            bonus = (6 if p.get("image") and "/illustrations/" not in p["image"] else 0) + (4 if p.get("availability") == "in_stock" else 0) \
                    + (3 if p.get("verification") == "page" else 0)
            scored.append((it.eco.total + bonus, it))
        scored.sort(key=lambda t: -t[0])
        return [self.card(it.product, it.eco) for _, it in scored[:limit]]

    def categories(self) -> list[dict]:
        counts: dict[str, int] = {}
        for it in self.items:
            counts[it.product["category"]] = counts.get(it.product["category"], 0) + 1
        return [{"key": k, "label": v, "count": counts.get(k, 0)} for k, v in CATEGORIES.items()]

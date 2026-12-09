"""EcoSwap: compare a conventional product type with a better, comparable alternative.

Rules enforced:
* The alternative must be in the SAME swap group (genuinely comparable function).
* It must have a strictly higher Eco Score than the conventional baseline.
* The user's budget is respected when given.
* If no alternative qualifies, EcoSwap says so instead of inventing one.

Baselines are generic conventional product types (see data/baselines.json). They
have no brand, price or link, and the UI states that the price comparison uses a
typical price for the conventional item.
"""
from __future__ import annotations

from typing import Any

from .ecoscore import compute_eco_score, shared_scores, grade_for
from .recommender import Recommender

TRADE_OFFS: dict[str, list[str]] = {
    "pen": ["Check that replacement ink refills are available for the model."],
    "bin_liner": ["Recycled material reduces demand for new plastic. Each used liner still goes out with the rubbish."],
    "water_bottle": [
        "Higher upfront cost than a bottle of packaged water, recovered after repeated refills.",
        "Steel and glass bottles are heavier than a PET bottle.",
        "Needs washing; insulated bottles are often hand-wash only.",
    ],
    "coffee_cup": ["You have to remember to carry it.", "Must be washed after each use."],
    "straw": ["Needs the cleaning brush to clean properly.", "Metal conducts heat and cold."],
    "cutlery": ["Wood must be dried well to avoid mould.", "Needs washing and carrying."],
    "cookware": ["Cast iron is heavy and needs occasional re-seasoning.", "Acidic foods can strip seasoning; avoid storing food in it."],
    "lunch_box": ["Steel and glass boxes are heavier than plastic.", "Glass can break if dropped."],
    "food_container": ["Glass and steel are heavier; glass can break.", "Lids may still be plastic — check the product details."],
    "food_wrap": ["Wax wraps need hand washing in cold water and re-waxing over time.", "They are not airtight, so they suit short storage rather than long-term freezing."],
    "toothbrush": ["Bristles are nylon and must be pulled out before composting the handle.", "Bamboo handles must be kept dry between uses."],
    "shampoo": ["Takes a few washes to adjust; behaves differently in hard water.", "Keep the bar dry between uses so it lasts."],
    "body_wash": ["Keep the bar on a draining dish so it does not go soft."],
    "period_care": ["There is a learning curve and the right size matters.", "Needs sterilising between cycles and access to clean water."],
    "hand_wash": ["Powder or concentrate has to be mixed with water first.", "You may need to keep a dispenser bottle."],
    "dishwash": ["Plant-based formulas can be gentler than synthetic degreasers on burnt-on grease."],
    "laundry": ["Refill packs still use some plastic; check the pouch material.", "Stain performance varies with water hardness."],
    "shopping_bag": ["A cotton or jute bag has a larger production footprint than one plastic bag, so the benefit depends on reusing it many times."],
    "ceiling_fan": ["Higher upfront cost than an induction-motor fan; savings come from lower electricity use over the years.", "Contains electronics: send to an authorised e-waste recycler at end of life."],
    "lighting": ["Contains electronics: dispose of as e-waste, not household waste.", "Colour temperature and dimmability vary by model."],
    "notebook": ["Recycled paper can be slightly rougher and less bright than virgin paper."],
    "pencil": ["Paper barrels can feel different from wood and must not be soaked."],
    "tshirt": ["Organic and fair-trade clothing usually costs more upfront.", "The biggest benefit comes from wearing it for many years."],
    "composter": ["Needs daily handling and the right carbon-nitrogen mix.", "Terracotta units are heavy and can crack if dropped."],
}

_FLAG_LABELS = {"verified": "verified", "inferred": "inferred", "unknown": "not stated"}


class EcoSwap:
    def __init__(self, recommender: Recommender, baselines: list[dict]):
        self.rec = recommender
        self.baselines = []
        for b in baselines:
            eco = compute_eco_score(b)
            self.baselines.append({"raw": b, "eco": eco})
        self.by_id = {b["raw"]["id"]: b for b in self.baselines}

    # ------------------------------------------------------------- helpers
    def _baseline_card(self, entry: dict) -> dict:
        b, eco = entry["raw"], entry["eco"]
        return {
            "id": b["id"],
            "name": b["name"],
            "swap_group": b["swap_group"],
            "category": b["category"],
            "description": b.get("description"),
            "typical_price_inr": b.get("typical_price_inr"),
            "materials": b.get("materials", []),
            "eco": {"total": eco.total, "grade": eco.grade, "evidence_coverage": round(eco.evidence_coverage, 3),
                    "components": [{"key": c.key, "label": c.label, "points": c.points, "max_points": c.max_points,
                                    "basis": c.basis} for c in eco.components]},
            "is_baseline": True,
        }

    def _product_card(self, product_id: str) -> dict | None:
        it = self.rec.by_id.get(product_id)
        if not it:
            return None
        p = it.product
        eco = it.eco
        return {
            "id": p["id"],
            "name": p["name"],
            "brand": p["brand"],
            "swap_group": p["swap_group"],
            "category": p["category"],
            "description": p.get("description"),
            "price_inr": p.get("price_inr"),
            "mrp_inr": p.get("mrp_inr"),
            "price_note": p.get("price_note"),
            "availability": p.get("availability"),
            "purchase_url": p.get("purchase_url"),
            "image": p.get("image"),
            "image_url": p.get("image_url"),
            "materials": p.get("materials", []),
            "packaging": p.get("packaging", {}),
            "certifications": p.get("certifications", []),
            "eco": {"total": eco.total, "grade": eco.grade, "evidence_coverage": round(eco.evidence_coverage, 3),
                    "components": [{"key": c.key, "label": c.label, "points": c.points, "max_points": c.max_points,
                                    "basis": c.basis} for c in eco.components]},
            "is_baseline": False,
        }

    @staticmethod
    def _components(card: dict) -> dict[str, dict]:
        return {c["key"]: c for c in card["eco"]["components"]}

    def _rows(self, before: dict, after: dict) -> list[dict]:
        b_comp, a_comp = self._components(before), self._components(after)
        price_before = before.get("typical_price_inr")
        price_after = after.get("price_inr")
        rows = [{
            "label": "Price",
            "before": f"₹{int(price_before):,} (typical)" if price_before else "—",
            "after": f"₹{int(price_after):,}" if price_after else "—",
            "better": "after" if (price_before and price_after and price_after <= price_before) else "before",
        }]
        if not (price_before and price_after):
            rows.clear()
        for key in ("material", "reusability", "end_of_life", "packaging", "durability", "certifications"):
            b, a = b_comp[key], a_comp[key]
            if "unknown" in (a["basis"], b["basis"]):
                continue
            rows.append({
                "label": a["label"],
                "before": f"{b['points']}/{b['max_points']}",
                "after": f"{a['points']}/{a['max_points']}",
                "better": "after" if a["points"] > b["points"] else ("before" if b["points"] > a["points"] else "same"),
                "before_note": _FLAG_LABELS.get(b["basis"], b["basis"]),
                "after_note": _FLAG_LABELS.get(a["basis"], a["basis"]),
            })
        rows.append({
            "label": "Eco Score",
            "before": f"{before['eco']['total']}/100 ({before['eco']['grade']})",
            "after": f"{after['eco']['total']}/100 ({after['eco']['grade']})",
            "better": "after" if after["eco"]["total"] > before["eco"]["total"] else "before",
        })
        return rows

    def _compare_pair(self, before: dict, after: dict) -> dict:
        group = before["swap_group"]
        totals, weight = shared_scores([before["eco"], after["eco"]])
        for card, total in zip((before, after), totals):
            if total is not None:
                card["eco"].update(total=total, grade=grade_for(total), evidence_coverage=weight / 100)
        delta = after["eco"]["total"] - before["eco"]["total"] if weight else 0
        price_before = before.get("typical_price_inr")
        price_after = after.get("price_inr")
        verdict = (
            f"{after.get('brand', 'The alternative')} {after['name']} scores {after['eco']['total']}/100 "
            f"against {before['eco']['total']}/100 for {before['name'].lower()}, a difference of {delta:+d} points."
        )
        if price_before and price_after:
            diff = price_after - price_before
            verdict += f" It costs about ₹{int(diff):,} more upfront" if diff > 0 else f" It costs about ₹{int(-diff):,} less upfront"
            verdict += "; whether that pays back depends on how often you would have bought the disposable version."
        return {
            "swap_group": group,
            "before": before,
            "after": after,
            "rows": self._rows(before, after),
            "delta": {"eco": delta, "price": (price_after - price_before) if (price_before and price_after) else None},
            "tradeoffs": TRADE_OFFS.get(group, []),
            "verdict": verdict,
        }

    # ------------------------------------------------------------- public API
    def scenarios(self) -> list[dict]:
        """One entry per swap group that has both a conventional baseline and verified products."""
        out = []
        for entry in self.baselines:
            comparison = self.compare_baseline(entry["raw"]["id"])
            if comparison.get("after"):
                out.append({"swap_group": comparison["swap_group"], "baseline": comparison["before"],
                            "alternative_count": comparison["alternative_count"], "best": comparison["after"],
                            "eco_gain": comparison["delta"]["eco"]})
        out.sort(key=lambda s: -s["eco_gain"])
        return out

    def baseline_for_group(self, group: str) -> dict | None:
        for entry in self.baselines:
            if entry["raw"]["swap_group"] == group:
                return entry
        return None

    def compare_baseline(self, baseline_id: str, budget: float | None = None) -> dict:
        entry = self.by_id.get(baseline_id)
        if not entry:
            return {"error": "Unknown conventional product type", "status": 404}
        group = entry["raw"]["swap_group"]
        before = self._baseline_card(entry)
        candidates = []
        for item in self.rec.by_group(group):
            price = item.product.get("price_inr")
            if budget and (price is None or price > budget):
                continue
            comparison = self._compare_pair(self._baseline_card(entry), self._product_card(item.product["id"]))
            if comparison["delta"]["eco"] > 0:
                candidates.append(comparison)
        if not candidates:
            reason = (f"No verified alternative in the catalogue is both comparable and within ₹{int(budget):,}."
                      if budget else "No verified alternative in the catalogue is comparable and scores higher.")
            return {"swap_group": group, "before": before, "after": None,
                    "message": reason + " EcoSwap will not suggest an unrelated product just to fill the comparison."}
        candidates.sort(key=lambda c: (c["after"]["availability"] == "sold_out",
                                       c["after"]["price_inr"] or float("inf"), -c["delta"]["eco"]))
        result = candidates[0]
        result["alternative_count"] = len(candidates)
        result["alternatives"] = [c["after"] for c in candidates[1:6]]
        return result

    def compare_products(self, before_id: str, after_id: str) -> dict:
        before, after = self._product_card(before_id), self._product_card(after_id)
        if not before or not after:
            return {"error": "Unknown product id", "status": 404}
        if before["swap_group"] != after["swap_group"]:
            return {"error": "EcoSwap only compares products that do the same job. These two belong to different product types.",
                    "status": 400}
        return self._compare_pair(before, after)

    def swap_for_product(self, product_id: str, budget: float | None = None) -> dict:
        """Show the conventional baseline this product replaces, if there is one."""
        it = self.rec.by_id.get(product_id)
        if not it:
            return {"error": "Unknown product id", "status": 404}
        entry = self.baseline_for_group(it.product["swap_group"])
        after = self._product_card(product_id)
        if not entry:
            return {"swap_group": it.product["swap_group"], "before": None, "after": after,
                    "message": "There is no conventional baseline defined for this product type, so EcoSwap shows only product-to-product comparisons here."}
        result = self._compare_pair(self._baseline_card(entry), after)
        result["alternatives"] = self.rec.alternatives(product_id, budget)
        return result

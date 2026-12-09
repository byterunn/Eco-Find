"""Tests for the Eco Score, query parser, recommender and EcoSwap."""
from __future__ import annotations

import pytest

from backend.data_layer.repository import load_json_catalogue
from backend.data_layer.validation import validate_catalogue
from backend.engine.ecoscore import compute_eco_score, grade_for, MATERIAL_SCORES
from backend.engine.ecoswap import EcoSwap
from backend.engine.query_parser import parse_query
from backend.engine.recommender import Recommender

META, PRODUCTS, BASELINES = load_json_catalogue()
REC = Recommender(PRODUCTS)
SWAP = EcoSwap(REC, BASELINES)


def test_catalogue_is_valid_and_large_enough():
    validate_catalogue(PRODUCTS)
    assert len(PRODUCTS) >= 60
    assert len({p["category"] for p in PRODUCTS}) >= 8


def test_baselines_are_comparable_to_real_groups():
    groups = {p["swap_group"] for p in PRODUCTS}
    for b in BASELINES:
        assert b["swap_group"] in groups, f"baseline {b['id']} has no products to compare with"
        assert b.get("purchase_url") is None


def test_eco_score_is_bounded_and_explained():
    for p in PRODUCTS:
        eco = compute_eco_score(p)
        assert 0 <= eco.total <= 100
        assert eco.grade == grade_for(eco.total)
        assert len(eco.components) == 6
        assessed = [c for c in eco.components if not c.unknown]
        assert eco.total == round(100 * sum(c.points for c in assessed) / sum(c.max_points for c in assessed))
        assert 0 <= eco.evidence_coverage <= 1


def test_unknown_information_scores_zero_and_is_flagged():
    minimal = {
        "materials": [["body", "not stated", "unknown"]],
        "certifications": [],
        "attrs": {"material_key": "unknown", "contains_plastic": "unknown", "reuse_class": "unknown",
                  "eol": "unknown", "packaging_class": "unknown"},
    }
    eco = compute_eco_score(minimal)
    assert eco.component("material").points == 0
    assert eco.component("material").basis == "unknown"
    assert eco.evidence_coverage < 0.5
    assert "Material" in eco.unknown


def test_reusable_steel_beats_single_use_pet():
    steel = next(p for p in PRODUCTS if p["id"] == "borosil-thermo-steel-bottle-1l")
    pet = next(b for b in BASELINES if b["id"] == "base-pet-water-bottle")
    assert compute_eco_score(steel).total > compute_eco_score(pet).total + 20


def test_plastic_penalty_applies():
    assert MATERIAL_SCORES["stainless_steel"][0] > MATERIAL_SCORES["virgin_plastic"][0]


def test_parse_budget_and_type():
    req = parse_query("I want a reusable water bottle under ₹800 that doesn't contain plastic for college")
    assert req.budget_max == 800
    assert "water_bottle" in req.product_types
    assert req.plastic_free()
    assert "college" in req.uses


def test_parse_kitchen_budget():
    req = parse_query("Suggest eco-friendly kitchen products for a small apartment. My budget is ₹1500.")
    assert req.budget_max == 1500
    assert "kitchen_dining" in req.categories


def test_parse_budget_does_not_mistake_capacity_for_price():
    req = parse_query("1 litre stainless steel bottle for the gym")
    assert req.budget_max is None
    assert "water_bottle" in req.product_types


def test_search_respects_budget_and_type():
    out = REC.search("reusable water bottle under ₹800")
    assert out["results"], "expected water bottle recommendations"
    assert all((r["price_inr"] or 0) <= 800 for r in out["results"])
    assert all(r["swap_group"] == "water_bottle" for r in out["results"])


def test_browse_by_category_without_a_query():
    out = REC.search("", {"category": "drinkware"})
    assert out["results"]
    assert all(card["category"] == "drinkware" for card in out["results"])


def test_browse_all_without_a_query():
    out = REC.search("", {"sort": "eco"})
    assert len(out["results"]) > 10
    scores = [card["eco"]["total"] for card in out["results"]]
    assert scores == sorted(scores, reverse=True)


def test_search_is_not_padded_when_nothing_matches():
    out = REC.search("industrial welding machine for shipyard")
    assert out["results"] == []
    assert out["message"]


def test_plastic_filter_is_explained_not_silently_ignored():
    out = REC.search("plastic free toothbrush")
    assert out["message"]
    assert "plastic" in out["message"].lower()
    # Personal care does have plastic-free options, so that query must return them.
    personal = REC.search("plastic free personal care")
    assert personal["results"]
    for card in personal["results"]:
        assert REC.by_id[card["id"]].product["attrs"]["contains_plastic"] is False


def test_ecoswap_requires_higher_score_and_same_group():
    out = SWAP.compare_baseline("base-plastic-straw")
    assert out["after"], "expected a steel straw alternative"
    assert out["after"]["swap_group"] == "straw"
    assert out["delta"]["eco"] > 0
    assert any(row["label"] == "Eco Score" for row in out["rows"])


def test_ecoswap_refuses_when_budget_excludes_every_alternative():
    out = SWAP.compare_baseline("base-plastic-straw", budget=5)
    assert out["after"] is None
    assert "within ₹5" in out["message"]
    assert "unrelated product" in out["message"]


def test_ecoswap_product_to_product_rejects_different_groups():
    out = SWAP.compare_products("borosil-crysto-glass-bottle-1l", "iv-neem-wood-spoon")
    assert out.get("status") == 400
    assert "same job" in out["error"]


def test_alternatives_only_improve_eco_within_group():
    alts = REC.alternatives("borosil-crysto-glass-bottle-1l")
    base = REC.by_id["borosil-crysto-glass-bottle-1l"].eco.total
    for a in alts:
        assert a["swap_group"] == "water_bottle"
        assert a["eco"]["total"] > base


@pytest.mark.parametrize("query", [
    "bamboo toothbrush", "reusable shopping bags", "sustainable stationery",
    "energy efficient lighting", "something for my kitchen that is not plastic",
])
def test_common_queries_return_results(query):
    assert REC.search(query)["results"], f"no results for {query!r}"

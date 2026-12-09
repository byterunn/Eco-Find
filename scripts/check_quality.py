"""Print the top recommendations for the scenarios in the project brief.

Usage:  python scripts/check_quality.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.data_layer.repository import load_json_catalogue  # noqa: E402
from backend.engine.ecoswap import EcoSwap  # noqa: E402
from backend.engine.recommender import Recommender  # noqa: E402

QUERIES = [
    "I want a reusable water bottle under ₹800 that doesn't contain plastic and is suitable for everyday college use",
    "Suggest eco-friendly kitchen products for a small apartment. My budget is ₹1500.",
    "plastic-free personal care products",
    "reusable shopping bags",
    "sustainable stationery",
    "energy-efficient lighting product",
    "something to help me waste less in the kitchen",
    "industrial welding machine for a shipyard",
]

meta, products, baselines = load_json_catalogue()
rec = Recommender(products)
swap = EcoSwap(rec, baselines)

print(f"Catalogue: {len(products)} products, {len({p['category'] for p in products})} categories\n")
for q in QUERIES:
    out = rec.search(q, limit=4)
    print("=" * 96)
    print("Q:", q)
    print("   understood:", ", ".join(out["requirements"]["summary"]) or "(nothing explicit)")
    if out["message"]:
        print("   message:", out["message"][:180])
    for r in out["results"]:
        print(f"   {r['score']:.3f}  eco {r['eco']['total']:>3}  ₹{str(r['price_inr']):>6}  {r['brand']} {r['name'][:56]}")
    if not out["results"]:
        print("   (no results)")

print("\n" + "=" * 96)
print("EcoSwap scenarios")
for s in swap.scenarios():
    print(f"   {s['baseline']['name'][:45]:<46} -> {s['best']['brand']} {s['best']['name'][:40]:<42} +{s['eco_gain']}  ({s['alternative_count']} options)")

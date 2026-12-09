"""Requirement extraction from natural-language queries.

Turns e.g. "reusable water bottle under Rs 800 that doesn't contain plastic for
college" into a structured Requirements object: product type, category, budget,
material preferences and exclusions, intended use and sustainability
preferences.

The extractor is rule-based NLP (regular expressions + curated lexicons). It is
deterministic, explainable, needs no external API and cannot invent a
requirement that is not in the text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict

from .text import tokenize, normalise

CATEGORIES = {
    "drinkware": "Drinkware",
    "kitchen_dining": "Kitchen & dining",
    "food_storage": "Food storage",
    "personal_care": "Personal care",
    "household_cleaning": "Household cleaning",
    "energy": "Energy-efficient home",
    "stationery": "Stationery & office",
    "bags": "Bags & totes",
    "clothing": "Clothing & accessories",
    "composting": "Composting & waste",
}

# product type (swap group) -> (category, trigger phrases)
PRODUCT_TYPES: dict[str, tuple[str, list[str]]] = {
    "water_bottle": ("drinkware", ["water bottle", "bottle", "flask", "sipper", "thermos", "thermosteel", "drinkware"]),
    "coffee_cup": ("drinkware", ["coffee cup", "coffee mug", "travel mug", "mug", "chai cup", "tea cup", "tumbler",
                                 "takeaway cup", "disposable cup", "paper cup", "coffee"]),
    "straw": ("kitchen_dining", ["straw", "straws", "drinking straw"]),
    "cutlery": ("kitchen_dining", ["cutlery", "spoon", "spoons", "fork", "utensil", "utensils", "spatula", "ladle"]),
    "cookware": ("kitchen_dining", ["tawa", "kadai", "pan", "cookware", "cooking", "griddle", "non stick", "nonstick",
                                    "frying pan", "pressure cooker"]),
    "lunch_box": ("food_storage", ["lunchbox", "lunch box", "tiffin", "dabba", "lunch"]),
    "food_container": ("food_storage", ["container", "jar", "storage", "leftover", "leftovers", "cling film",
                                        "cling wrap", "ziplock", "zip lock"]),
    "food_wrap": ("food_storage", ["beeswax wrap", "wax wrap", "reusable food wrap", "food wrap", "wraps"]),
    "toothbrush": ("personal_care", ["toothbrush", "tooth brush", "oral care", "brush"]),
    "shampoo": ("personal_care", ["shampoo", "hair wash", "hair bar"]),
    "deodorant": ("personal_care", ["deodorant", "deo"]),
    "body_wash": ("personal_care", ["soap", "body wash", "shower gel", "bath", "bathing bar"]),
    "lip_balm": ("personal_care", ["lip balm", "lip care"]),
    "period_care": ("personal_care", ["menstrual", "period", "sanitary", "pads", "pad", "tampon", "period cup"]),
    "hand_wash": ("household_cleaning", ["handwash", "hand wash", "hand soap"]),
    "dishwash": ("household_cleaning", ["dishwash", "dish wash", "dish soap", "vessel cleaner", "utensil cleaner"]),
    "floor_cleaner": ("household_cleaning", ["floor cleaner", "floor", "mop", "phenyl", "surface cleaner"]),
    "laundry": ("household_cleaning", ["laundry", "detergent", "washing powder", "washing liquid", "soapnut", "reetha"]),
    "bin_liner": ("household_cleaning", [
        f"{kind} {noun}" for kind in ("garbage", "trash", "rubbish", "waste", "bin", "dustbin", "refuse")
        for noun in ("bag", "bags", "liner", "liners", "sack", "sacks")
    ] + ["bags for garbage", "bags for trash", "bags for waste"]),
    "specialty_bag": ("bags", [
        f"{kind} {noun}" for kind in ("laptop", "school", "sleeping", "camera", "travel", "diaper", "gym", "laundry")
        for noun in ("bag", "bags")
    ]),
    "pen_accessory": ("stationery", [
        f"pen {part}" for part in ("holder", "holders", "case", "cases", "stand", "stands", "pouch", "pouches", "refill", "refills")
    ]),
    "shopping_bag": ("bags", ["shopping bag", "tote", "carry bag", "bag", "bags", "jhola", "polythene", "grocery bag",
                              "produce bag"]),
    "ceiling_fan": ("energy", ["ceiling fan", "fan", "bldc"]),
    "lighting": ("energy", ["bulb", "led", "light", "lamp", "lighting", "solar", "lantern", "power cut", "battens"]),
    "notebook": ("stationery", ["notebook", "journal", "diary", "notepad", "paper"]),
    "pencil": ("stationery", ["pencil", "pencils"]),
    "pen": ("stationery", ["pen", "pens", "refillable pen", "plastic pen", "plastic pens", "ballpoint pen", "ball pen"]),
    "tshirt": ("clothing", ["tshirt", "t-shirt", "tee", "clothes", "clothing", "apparel", "shirt"]),
    "composter": ("composting", ["composter", "compost", "composting", "bokashi", "khamba", "wet waste",
                                 "kitchen waste", "compost bin"]),
    "recycling_bin": ("composting", ["dustbin", "bin", "waste bin", "segregation", "recycling bin", "trash can"]),
}

CATEGORY_WORDS: dict[str, list[str]] = {
    "kitchen_dining": ["kitchen", "dining", "cooking", "cookware"],
    "food_storage": ["food storage", "storage", "kitchen"],
    "personal_care": ["personal care", "bathroom", "grooming", "hygiene"],
    "household_cleaning": ["cleaning", "cleaner", "home cleaning", "household"],
    "energy": ["energy", "electricity", "power", "appliance"],
    "stationery": ["stationery", "office", "school", "study"],
    "bags": ["bag", "shopping", "grocery", "carry"],
    "clothing": ["clothing", "clothes", "apparel", "wear", "fashion"],
    "composting": ["compost", "waste", "garbage", "kitchen waste"],
    "drinkware": ["drinkware", "bottle", "hydration", "water"],
}

# material word -> canonical material family keys found in the catalogue
MATERIAL_FAMILY: dict[str, set[str]] = {
    "stainless": {"stainless_steel"},
    "glass": {"glass", "borosilicate_glass"},
    "wood": {"neem_wood", "bamboo"},
    "bamboo": {"bamboo"},
    "cotton": {"cotton", "organic_cotton"},
    "jute": {"jute"},
    "clay": {"terracotta"},
    "paper": {"paper", "recycled_paper"},
    "silicone": {"medical_silicone"},
    "metal": {"stainless_steel", "cast_iron"},
}

MATERIAL_WORDS: dict[str, list[str]] = {
    "stainless": ["stainless", "steel", "ss", "steel bottle"],
    "glass": ["glass", "borosilicate"],
    "wood": ["wood", "wooden", "neem"],
    "bamboo": ["bamboo"],
    "cotton": ["cotton", "khadi", "fabric"],
    "jute": ["jute"],
    "clay": ["clay", "terracotta", "earthen"],
    "paper": ["paper", "recycled paper", "cardboard"],
    "silicone": ["silicone", "medical grade silicone"],
    "plastic": ["plastic", "pet", "polythene"],
}

USE_WORDS: dict[str, list[str]] = {
    "college": ["college", "student", "hostel", "campus"],
    "office": ["office", "work", "desk"],
    "gym": ["gym", "workout", "fitness"],
    "travel": ["travel", "trip", "trek", "commute"],
    "kitchen": ["kitchen", "cooking", "home cooking"],
    "home": ["home", "household", "family"],
    "baby": ["baby", "kids", "children", "toddler"],
    "gifting": ["gift", "gifting", "diwali", "wedding"],
    "daily": ["daily", "everyday", "regular"],
}

SUSTAIN_PREFS: dict[str, list[str]] = {
    "plastic_free": ["plastic free", "no plastic", "without plastic", "doesn't contain plastic", "does not contain plastic",
                     "zero plastic", "avoid plastic", "non plastic", "plastic-free"],
    "compostable": ["compostable", "biodegradable"],
    "recycled": ["recycled", "upcycled"],
    "refillable": ["refill", "refillable"],
    "certified": ["certified", "certification", "fsc", "gots", "bis", "isi", "energy star", "bee star"],
    "zero_waste": ["zero waste", "low waste", "minimal waste"],
    "durable": ["durable", "long lasting", "long-lasting", "sturdy"],
}

UNSUPPORTED_HINTS = [
    "laptop", "mobile phone", "smartphone", "car", "motorbike", "scooter", "air conditioner", "refrigerator",
    "television", "furniture", "mattress", "solar panel", "protein powder", "medicine", "insurance", "flight",
]

BUDGET_RE = re.compile(
    r"(?:(under|below|less than|lesser than|within|upto|up to|max(?:imum)?|budget(?:\s*(?:is|of|:))?|around|about|approx\.?)"
    r"\s*[₹]?\s*)?(\d[\d,]*(?:\.\d+)?)\s*(k|thousand)?\b",
    re.I,
)
RANGE_RE = re.compile(r"(?:between|from)\s*[₹]?\s*(\d[\d,]*)\s*(?:and|to|-)\s*[₹]?\s*(\d[\d,]*)", re.I)
BUDGET_CONTEXT = re.compile(r"(under|below|less than|within|upto|up to|max|budget|around|about|₹|rs|inr|between)", re.I)


@dataclass
class Requirements:
    query: str = ""
    raw_tokens: list[str] = field(default_factory=list)
    product_types: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    budget_max: float | None = None
    budget_min: float | None = None
    materials: list[str] = field(default_factory=list)
    avoid_materials: list[str] = field(default_factory=list)
    uses: list[str] = field(default_factory=list)
    sustainability: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def has_constraints(self) -> bool:
        return bool(self.product_types or self.categories or self.budget_max or self.materials
                    or self.avoid_materials or self.sustainability or self.uses)

    def plastic_free(self) -> bool:
        return "plastic_free" in self.sustainability or "plastic" in self.avoid_materials

    def summary(self) -> list[str]:
        """Human-readable requirement chips shown in the UI."""
        out: list[str] = []
        for pt in self.product_types:
            out.append(f"Product: {pt.replace('_', ' ')}")
        if self.categories and not self.product_types:
            out.append("Category: " + ", ".join(CATEGORIES.get(c, c) for c in self.categories))
        if self.budget_max:
            out.append(f"Budget: up to ₹{int(self.budget_max):,}")
        if self.budget_min:
            out.append(f"At least ₹{int(self.budget_min):,}")
        for m in self.materials:
            out.append(f"Material: {m}")
        if self.plastic_free():
            out.append("Plastic-free")
        for s in self.sustainability:
            if s != "plastic_free":
                out.append(s.replace("_", " ").capitalize())
        for u in self.uses:
            out.append(f"For {u}")
        return out

    def to_dict(self) -> dict:
        d = asdict(self)
        d["summary"] = self.summary()
        d["plastic_free"] = self.plastic_free()
        return d


def _to_int(s: str, k: str | None) -> float:
    value = float(s.replace(",", ""))
    if k:
        value *= 1000
    return value


def _find_phrases(text: str, table: dict[str, list[str]]) -> list[str]:
    """Match lexicons longest-phrase-first so 'coffee cup' beats 'cup'."""
    found: list[str] = []
    padded = f" {text} "
    candidates = sorted(((key, phrase) for key, phrases in table.items() for phrase in phrases),
                        key=lambda kv: len(kv[1]), reverse=True)
    consumed: list[str] = []
    for key, phrase in candidates:
        p = f" {phrase} "
        if p in padded and not any(p in c for c in consumed):
            if key not in found:
                found.append(key)
            consumed.append(p)
    return found


def parse_query(query: str) -> Requirements:
    """Extract structured requirements from a natural-language query."""
    req = Requirements(query=query.strip())
    text = normalise(query)
    padded = f" {re.sub(r'\s+', ' ', text).strip()} "

    # ---- budget ------------------------------------------------------------
    rng = RANGE_RE.search(text)
    if rng:
        lo, hi = _to_int(rng.group(1), None), _to_int(rng.group(2), None)
        req.budget_min, req.budget_max = min(lo, hi), max(lo, hi)
    else:
        for match in BUDGET_RE.finditer(text):
            prefix, number, thousand = match.group(1), match.group(2), match.group(3)
            before = text[max(0, match.start() - 18):match.start()]
            if not (prefix or BUDGET_CONTEXT.search(before)):
                continue
            value = _to_int(number, thousand)
            if 0 < value <= 500000:
                req.budget_max = value
                break

    # ---- product type & category ------------------------------------------
    product_words = re.sub(r"[^\w]+", " ", text)
    req.product_types = _find_phrases(product_words, {k: v for k, (c, v) in PRODUCT_TYPES.items()})
    for pt in req.product_types:
        cat = PRODUCT_TYPES[pt][0]
        if cat not in req.categories:
            req.categories.append(cat)
    if not req.categories:
        for cat, words in CATEGORY_WORDS.items():
            if any(f" {w} " in padded for w in words):
                req.categories.append(cat)

    # ---- materials ---------------------------------------------------------
    for mat, words in MATERIAL_WORDS.items():
        if any(f" {w} " in padded for w in words):
            if mat == "plastic":
                continue  # 'plastic' is handled as a negative preference
            if mat not in req.materials:
                req.materials.append(mat)

    # ---- sustainability preferences ---------------------------------------
    for pref, phrases in SUSTAIN_PREFS.items():
        if any(f" {p} " in padded for p in phrases):
            if pref not in req.sustainability:
                req.sustainability.append(pref)
    if re.search(r"(bpa[\s-]?free)", text):
        req.notes.append("BPA-free mentioned")
    if re.search(r"(no plastic|plastic[\s-]?free|without plastic|non[\s-]?plastic|avoid plastic)", text):
        req.avoid_materials.append("plastic")

    # ---- intended use ------------------------------------------------------
    for use, words in USE_WORDS.items():
        if any(f" {w} " in padded for w in words):
            req.uses.append(use)

    # ---- unsupported requests ---------------------------------------------
    for hint in UNSUPPORTED_HINTS:
        if re.search(rf"\b{re.escape(hint)}\b", text):
            req.unsupported.append(hint)

    # ---- free-text keywords ----------------------------------------------
    req.raw_tokens = tokenize(query)
    return req

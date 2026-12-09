"""Local retrieval assistant grounded in EcoFind's guide and catalogue."""
import re
from functools import lru_cache

from sklearn.feature_extraction.text import TfidfVectorizer

from ..data_layer.content import load_learn
from .query_parser import parse_query

EVERYDAY_TIPS = [
    ("save water conserve water tap shower washing laundry",
     "Start with the water you use every day. Fix dripping taps, turn the tap off while brushing, and run the washing machine with a full load.",
     "everyday"),
    ("save electricity energy cooling air conditioning bills",
     "Start with the appliance you run longest. Use a fan when it keeps you comfortable, switch off cooling in empty rooms, and check the energy label when replacing an appliance.",
     "everyday"),
    ("food waste leftovers groceries kitchen meals",
     "Before shopping, plan one meal around what you already have. Keep leftovers visible and freeze portions you will not eat soon.",
     "everyday"),
    ("commute travel transport car cycle bus emissions",
     "For a trip you make regularly, see whether walking, cycling, public transport or sharing a ride fits your route. Combining errands can also cut the number of trips.",
     "everyday"),
    ("clothes fashion repair secondhand clothing wardrobe",
     "Check whether you can repair or alter a garment you already own. If you need another, look for secondhand options and inspect seams and fastenings for wear.",
     "everyday"),
]

_STOP_STEMS = (
    ("reducing", "reduce"),
    ("reduction", "reduce"),
    ("usage", "use"),
    ("using", "use"),
    ("alternatives", "alternative"),
    ("disposing", "dispose"),
    ("disposal", "dispose"),
    ("recycling", "recycle"),
    ("recyclable", "recycle"),
    ("reusables", "reusable"),
    ("buying", "buy"),
    ("overbuying", "overbuy"),
    ("labels", "label"),
    ("plastics", "plastic"),
    ("straws", "straw"),
    ("bottles", "bottle"),
    ("bags", "bag"),
    ("cups", "cup"),
)

_DISPOSAL_RE = re.compile(r"\b(dispos\w*|throw(?:ing)?\s+away|trash|bin|landfill|recycl\w*|kabadiwala|compost\w*|e-waste|ewaste)\b", re.I)
_PLASTIC_REDUCE_RE = re.compile(r"\b(reduce|reducing|cut\s*down|avoid|stop|less|single[- ]use|usage)\b.*\bplastic\b|\bplastic\b.*\b(reduce|reducing|usage|avoid|stop|less)\b", re.I)
_SWAP_RE = re.compile(r"\b(alternative\w*|swap\w*|replace\w*|instead\s+of|switch|buy|recommend\w*|suggest\w*|under|budget|cheaper|option\w*|eco[- ]friendly|greener|better)\b", re.I)


def _normalize_text(text: str) -> str:
    low = text.lower()
    for src, dst in _STOP_STEMS:
        low = re.sub(r"\b" + src + r"\b", dst, low)
    return low


@lru_cache(maxsize=1)
def _index():
    learn = load_learn()
    entries = list(EVERYDAY_TIPS)
    section_summaries = {}
    for section in learn["sections"]:
        sid = section["id"]
        bullets = [f"- {p['label']}: {p['text']}" for p in section["points"][:4]]
        section_summaries[sid] = f"{section['title']} — {section['summary']}\n" + "\n".join(bullets)
        for point in section["points"]:
            key = f"{point['label']} {point['text']} {section['title']} {section['summary']}"
            entries.append((key, f"{point['label']}: {point['text']}", sid))
    vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
    matrix = vectorizer.fit_transform([_normalize_text(key) for key, _, _ in entries])
    return entries, section_summaries, vectorizer, matrix


def _catalogue_reply(query: str, rec) -> str:
    results = rec.search(query, limit=3)["results"]
    if not results:
        return ""
    lines = []
    for p in results:
        price = f" (₹{p['price_inr']:g})" if p.get("price_inr") else ""
        mat = p.get("material_key", "").replace("_", " ")
        mat_note = f" — {mat}" if mat and mat != "unknown" else ""
        score = p.get("eco", {}).get("total")
        score_note = f" (Eco Score {score}/100)" if score is not None else ""
        lines.append(f"- {p['name']}{price}{mat_note}{score_note}")
    return "Greener options in EcoFind's catalogue:\n" + "\n".join(lines)


def answer(mode, messages, rec):
    question = messages[-1].strip()
    query = question
    if len(messages) > 1 and re.search(r"\b(another|cheaper|instead|what about|under|it|that|more|why)\b", question, re.I):
        query = messages[-2] + " " + question

    entries, section_summaries, vectorizer, matrix = _index()
    parsed = parse_query(query)
    is_disposal = bool(_DISPOSAL_RE.search(query))

    # 1. Product / swap / alternative queries: prioritize catalogue alternatives when a product type is recognized.
    if parsed.product_types and not is_disposal:
        cat_reply = _catalogue_reply(query, rec)
        if cat_reply:
            if _SWAP_RE.search(query) or "plastic" in query.lower():
                return (
                    f"{cat_reply}\n\n"
                    "Tip: Choose a durable, reusable option you will carry and use regularly rather than replacing items before they wear out."
                )
            return cat_reply

    # 2. Broad "how do I reduce plastic usage" queries -> actionable plastics section summary.
    if _PLASTIC_REDUCE_RE.search(query) and not parsed.product_types:
        return section_summaries["plastics"]

    # 3. Specific retrieval across Everyday Tips and Make Greener Choices guide.
    scores = (matrix @ vectorizer.transform([_normalize_text(query)]).T).toarray().ravel()
    ranked = scores.argsort()[::-1]
    best_idx = ranked[0]
    best_score = float(scores[best_idx])

    if best_score > 0.14:
        _, best_text, best_sid = entries[best_idx]
        # If the user asked a broad "how to ..." question and multiple points from the same section match,
        # give a concise multi-point answer instead of a single narrow sentence.
        if re.search(r"\b(how\s+(?:do|can|to)|tips|ways|guide|what\s+should)\b", query, re.I) and best_sid in section_summaries:
            same_section = [
                entries[i][1] for i in ranked[:4]
                if scores[i] > 0.12 and entries[i][2] == best_sid
            ]
            if len(same_section) >= 2:
                return "\n".join(f"- {line}" for line in same_section)
        return best_text

    # 4. Fallback to catalogue if product types were detected even with disposal/other wording.
    if parsed.product_types:
        cat_reply = _catalogue_reply(query, rec)
        if cat_reply:
            return cat_reply

    return "Ask me about greener swaps for a specific item (like straws, bottles, bags, or pens), how to read sustainability labels (FSC, GOTS, BEE), or how to dispose of something properly."

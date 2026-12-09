"""Text preprocessing shared by the TF-IDF index and query processing.

Pipeline: lower-case -> normalise currency / unit spellings -> tokenise
-> drop stop words -> light stemming -> synonym expansion.

The module is deliberately dependency-free so the behaviour is easy to
explain, inspect and unit-test.
"""
from __future__ import annotations

import re

STOP_WORDS = {
    "a", "an", "the", "and", "or", "for", "to", "of", "in", "on", "with", "my", "me", "i",
    "want", "need", "needed", "looking", "look", "suggest", "recommend", "recommendation",
    "some", "something", "anything", "any", "is", "are", "be", "that", "this", "it", "its",
    "which", "can", "could", "would", "should", "please", "find", "show", "get", "buy",
    "good", "best", "nice", "budget", "rs", "inr", "rupee", "rupees", "around", "about",
    "upto", "from", "at", "by", "as", "so", "very", "really", "also", "use", "using",
    "used", "everyday", "eco", "friendly", "ecofriendly", "sustainable", "sustainably",
    "green", "product", "products", "item", "items", "thing", "things", "stuff", "help",
    "alternative", "alternatives", "option", "options", "doesn", "doesnt", "don", "dont",
    "do", "does", "will", "have", "has", "had", "suitable", "our", "your", "daily", "k",
    "kind", "type", "types", "si", "one", "two", "set", "pack", "piece", "pieces",
    "there", "their", "them", "they", "am", "was", "were", "if", "then", "than", "like",
    "into", "out", "over", "under", "within", "less", "more", "much", "many", "make",
    "made", "making", "give", "given", "tell", "find", "prefer", "preferred", "wanting",
}

# Light stemming: map common English inflections to a base form.
_STEM_RULES = [
    (re.compile(r"(ies)$"), "y"),
    (re.compile(r"(sses)$"), "ss"),
    (re.compile(r"(ches|shes|xes)$"), "ch"),
    (re.compile(r"([^su])s$"), r"\1"),
]

# Domain synonyms. Each key expands to extra tokens used for matching only.
SYNONYMS: dict[str, list[str]] = {
    "flask": ["bottle"],
    "thermos": ["bottle", "insulated"],
    "sipper": ["bottle"],
    "thermosteel": ["bottle", "insulated", "stainless"],
    "tumbler": ["cup", "bottle"],
    "mug": ["cup"],
    "tiffin": ["lunch", "box"],
    "dabba": ["lunch", "box"],
    "lunchbox": ["lunch", "box"],
    "container": ["storage"],
    "jar": ["storage"],
    "tote": ["bag"],
    "jhola": ["bag"],
    "carrybag": ["bag"],
    "thaila": ["bag"],
    "toothbrush": ["oral", "brush"],
    "brush": ["toothbrush"],
    "shampoo": ["hair", "bar"],
    "soap": ["bath", "bar"],
    "pad": ["period", "pad"],
    "menstrual": ["period"],
    "periods": ["period"],
    "bulb": ["light", "led"],
    "lamp": ["light"],
    "lighting": ["light"],
    "lantern": ["light", "solar"],
    "fan": ["ceiling", "appliance"],
    "compost": ["composter"],
    "composter": ["compost"],
    "composting": ["compost"],
    "tshirt": ["tee", "shirt"],
    "tee": ["tshirt"],
    "clothing": ["tshirt", "clothes"],
    "notebook": ["journal", "diary"],
    "diary": ["notebook", "journal"],
    "journal": ["notebook"],
    "pen": ["stationery", "refillable"],
    "pencil": ["stationery"],
    "detergent": ["laundry"],
    "handwash": ["hand", "wash"],
    "tawa": ["cookware", "pan"],
    "kadai": ["cookware", "pan"],
    "pan": ["cookware"],
    "cookware": ["cooking"],
    "steel": ["stainless"],
    "ss": ["stainless", "steel"],
    "solar": ["light", "lamp"],
    "straws": ["straw"],
    "cutlery": ["spoon", "fork"],
    "reuse": ["reusable"],
    "refill": ["refillable"],
    "disposable": ["single", "use"],
    "bamboo": ["bamboo"],
    "cloth": ["fabric"],
    "jute": ["fabric"],
    "khadi": ["cotton", "fabric"],
}

TOKEN_RE = re.compile(r"[a-z0-9]+")
NUMBER_UNIT_RE = re.compile(r"(?:rs\.?|inr|₹)\s*", re.I)


def stem(token: str) -> str:
    """Very light suffix stripping; deterministic and reversible to the base form."""
    if len(token) <= 3:
        return token
    out = token
    for pat, rep in _STEM_RULES:
        new = pat.sub(rep, out)
        if new != out:
            out = new
            break
    return out


def normalise(text: str) -> str:
    """Lower-case and rewrite currency/unit shorthands to canonical words."""
    t = text.lower()
    t = NUMBER_UNIT_RE.sub(" ", t)
    t = t.replace("₹", " ")
    t = re.sub(r"\brs\.?\s*(\d)", r" \1", t)
    t = re.sub(r"\b(\d+(?:\.\d+)?)\s*(?:k|thousand)\b", lambda m: str(int(float(m.group(1)) * 1000)), t)
    t = t.replace("&", " and ")
    t = t.replace("\u2019", "'")
    return t


def tokenize(text: str, expand: bool = True) -> list[str]:
    """Normalise, tokenise, remove stop words, stem and (optionally) expand synonyms."""
    tokens = [stem(t) for t in TOKEN_RE.findall(normalise(text))]
    tokens = [t for t in tokens if t and t not in STOP_WORDS]
    if not expand:
        return tokens
    out: list[str] = []
    for t in tokens:
        out.append(t)
        for extra in SYNONYMS.get(t, ()):
            if extra not in out:
                out.append(extra)
    return out


def preprocess(text: str) -> str:
    """Return the space-joined token string used by the TF-IDF vectorizer."""
    return " ".join(tokenize(text))

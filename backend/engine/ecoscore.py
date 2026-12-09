"""Evidence-weighted Eco Score with explicitly identified design inferences."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

MAX_POINTS = {
    "material": 25,
    "reusability": 20,
    "end_of_life": 20,
    "packaging": 15,
    "durability": 10,
    "certifications": 10,
}

LABELS = {
    "material": "Material",
    "reusability": "Reusability",
    "end_of_life": "Recyclability & disposal",
    "packaging": "Packaging",
    "durability": "Durability",
    "certifications": "Certifications",
}

# ---------------------------------------------------------------- lookup tables
# key -> (points out of the component maximum, plain-language reason)
MATERIAL_SCORES: dict[str, tuple[int, str]] = {
    "stainless_steel": (21, "Durable and among the most widely recycled metals; steelmaking is energy-intensive, which long use pays back."),
    "cast_iron": (21, "Very long-lived, no synthetic coating, recyclable as scrap metal; heavy to transport."),
    "borosilicate_glass": (18, "Inert, heat-resistant and long-lasting; breakable, and glassmaking is energy-intensive."),
    "glass": (18, "Inert and reusable; breakable, and glassmaking is energy-intensive."),
    "terracotta": (19, "Fired clay, low-tech and locally made, inert at end of life; fragile."),
    "neem_wood": (18, "Untreated hardwood from a fast-growing tree; biodegradable, but not recyclable and slowly sourced."),
    "bamboo": (16, "Fast-growing and renewable, but sourcing, glues and coatings are rarely disclosed."),
    "jute": (18, "Fast-growing natural fibre needing little irrigation; biodegradable."),
    "organic_cotton": (17, "Natural fibre grown without synthetic pesticides; still water-intensive."),
    "cotton": (15, "Natural fibre, but conventional cotton is water- and pesticide-intensive."),
    "recycled_paper": (19, "Uses recovered fibre instead of virgin pulp."),
    "soapnut": (18, "Dried fruit shell used directly as a cleanser, with minimal processing."),
    "solid_bar": (16, "Solid formulation avoids a bottle and the water weight; the formulation's own impact is not assessed."),
    "powder_concentrate": (16, "Concentrate ships far less water and packaging than a ready-to-use liquid."),
    "plant_based_liquid": (10, "Plant-derived surfactants replace petroleum-based ones; the plastic bottle still dominates the product's waste."),
    "medical_silicone": (14, "Durable and long-lasting, but derived from fossil inputs and not easily recycled."),
    "beeswax": (15, "Natural wax used as a reusable wrap; sourcing and food contact depend on the maker."),
    "virgin_plastic": (4, "Made from fossil feedstock and rarely recycled more than once."),
    "recycled_plastic": (10, "Uses recovered plastic, but the material still degrades and is rarely recycled again."),
    "coated_aluminium": (7, "Light and recyclable as metal, but the synthetic non-stick coating wears out and blocks easy recycling."),
    "electronics": (11, "Contains metals and plastics that are recyclable through authorised e-waste channels, but manufacture is resource-heavy."),
    "paper": (13, "Renewable fibre; recycling depends on the local stream and any lamination."),
    "unknown": (0, "Material not stated on the product page."),
}

REUSE_SCORES: dict[str, tuple[int, str]] = {
    "durable_reusable": (20, "Designed to be used hundreds of times."),
    "durable_appliance": (18, "Long-life appliance that replaces a daily consumable or cuts energy use."),
    "reusable_long": (16, "Reusable for years, though it wears out faster than a durable good."),
    "refill_system": (17, "The container is refilled instead of replaced."),
    "reusable_months": (13, "Reusable for months; a consumable with a long replacement cycle."),
    "consumable_refill": (9, "A consumable, but supplied as a concentrate or refill."),
    "consumable_low_packaging": (12, "A consumable supplied with little or no packaging, replacing a bottled version."),
    "consumable": (5, "A consumable product: the environmental benefit comes from how it is made, not from reuse."),
    "single_use": (0, "Used once and discarded."),
    "unknown": (0, "Reusability not stated."),
}

EOL_SCORES: dict[str, tuple[int, str]] = {
    "recyclable_metal": (20, "Scrap metal has a well-established, high-value recycling stream in India."),
    "recyclable_glass": (18, "Glass is endlessly recyclable where a collection stream exists."),
    "home_compostable": (20, "Can be composted at home at end of life."),
    "compostable_natural": (18, "Natural fibre or wood that breaks down in soil or compost."),
    "compostable_with_nonrecyclable_part": (10, "The natural part composts, but a non-compostable part (usually nylon bristles) must be removed and landfilled."),
    "textile_reuse": (12, "Suited to donation, resale or textile recycling rather than home composting, especially if blended."),
    "inert_ceramic": (14, "Inert fired clay: reusable for years and can be broken up and returned to soil at the end of its life."),
    "recyclable_paper": (15, "Recyclable with household paper, if not laminated or food-soiled."),
    "industrial_compostable": (13, "Compostable only in an industrial facility, which is not widely available in India."),
    "recyclable_plastic_limited": (9, "Technically recyclable, but India's collection rates for this plastic stream are low."),
    "e_waste_recyclable": (11, "Belongs in authorised e-waste recycling; never in household bins."),
    "not_readily_recyclable": (3, "Composite or mixed material with no practical recycling route."),
    "hazardous": (0, "Requires special disposal; must not go into household waste."),
    "unknown": (0, "End-of-life handling not stated."),
}

PACKAGING_SCORES: dict[str, tuple[int, str]] = {
    "plastic_free_compostable": (15, "Ships in paper or compostable packaging with no plastic."),
    "plastic_free_recyclable": (14, "Ships in plastic-free, recyclable packaging."),
    "reusable_container": (15, "Comes in a container the buyer keeps and reuses."),
    "paper_recyclable": (11, "Paper or board packaging, likely recyclable with household waste."),
    "mixed": (7, "Mixed materials: some plastic, some paper."),
    "plastic": (3, "Ships in plastic packaging."),
    "unknown": (0, "Packaging not described on the product page."),
}

# Points per certification kind. Only product-level, third-party schemes score
# meaningfully; company-level schemes and unverifiable claims score little or 0.
CERT_POINTS: dict[str, int] = {
    "third_party_product": 6,
    "energy_label": 5,
    "company_level": 2,
    "quality_mgmt": 2,
    "claim": 0,
}
CERT_CAP = MAX_POINTS["certifications"]

DURABILITY_BANDS = [(36, 10), (24, 9), (12, 8), (6, 6), (1, 3)]


@dataclass
class Component:
    key: str
    label: str
    max_points: int
    points: int
    basis: str            # "verified" | "inferred" | "unknown"
    reason: str
    evidence: str = ""

    @property
    def unknown(self) -> bool:
        return self.basis == "unknown"


@dataclass
class EcoScore:
    total: int
    grade: str
    components: list[Component] = field(default_factory=list)
    evidence_coverage: float = 0.0   # 0..1 share of max points that could be assessed
    unknown: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)

    def component(self, key: str) -> Component:
        return next(c for c in self.components if c.key == key)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "grade": self.grade,
            "evidence_coverage": round(self.evidence_coverage, 3),
            "unknown": list(self.unknown),
            "flags": list(self.flags),
            "components": [asdict(c) for c in self.components],
        }


def grade_for(total: int) -> str:
    if total >= 80:
        return "A+"
    if total >= 70:
        return "A"
    if total >= 58:
        return "B"
    if total >= 45:
        return "C"
    if total >= 30:
        return "D"
    return "E"


def durability_points(months: Any) -> tuple[int, str]:
    if not isinstance(months, (int, float)) or months <= 0:
        return 0, "Service life or warranty not stated."
    for threshold, pts in DURABILITY_BANDS:
        if months >= threshold:
            return pts, f"Stated warranty / service life: {int(months)} months."
    return 1, f"Short stated warranty: {int(months)} months."


def compute_eco_score(product: dict) -> EcoScore:
    """Deterministic Eco Score for one catalogue record. Never raises."""
    attrs = product.get("attrs") or {}
    parts: list[Component] = []
    flags: list[str] = []

    # ---- material -----------------------------------------------------------
    mkey = attrs.get("material_key") or "unknown"
    m_points, m_why = MATERIAL_SCORES.get(mkey, MATERIAL_SCORES["unknown"])
    m_basis = "unknown" if mkey == "unknown" else "inferred"
    plastic = attrs.get("contains_plastic", "unknown")
    if mkey != "unknown" and plastic is True:
        m_points = max(0, m_points - 4)
        m_why += " A plastic component is present, so 4 points are deducted."
        flags.append("Contains plastic")
    elif mkey != "unknown" and plastic == "unknown":
        m_why += " Whether it contains plastic is not stated."
        flags.append("Plastic content not stated")
    parts.append(Component("material", LABELS["material"], MAX_POINTS["material"], min(m_points, MAX_POINTS["material"]),
                           m_basis, m_why, mkey.replace("_", " ")))

    # ---- reusability --------------------------------------------------------
    rkey = attrs.get("reuse_class") or "unknown"
    r_points, r_why = REUSE_SCORES.get(rkey, REUSE_SCORES["unknown"])
    r_basis = "unknown" if rkey == "unknown" else "verified"
    parts.append(Component("reusability", LABELS["reusability"], MAX_POINTS["reusability"], r_points, r_basis, r_why,
                           rkey.replace("_", " ")))

    # ---- end of life --------------------------------------------------------
    ekey = attrs.get("eol") or "unknown"
    e_points, e_why = EOL_SCORES.get(ekey, EOL_SCORES["unknown"])
    e_basis = "unknown" if ekey == "unknown" else ("verified" if attrs.get("eol_basis") == "seller" else "inferred")
    parts.append(Component("end_of_life", LABELS["end_of_life"], MAX_POINTS["end_of_life"], e_points, e_basis, e_why,
                           ekey.replace("_", " ")))

    # ---- packaging ----------------------------------------------------------
    pkey = attrs.get("packaging_class") or "unknown"
    p_points, p_why = PACKAGING_SCORES.get(pkey, PACKAGING_SCORES["unknown"])
    p_basis = "unknown" if pkey == "unknown" else "verified"
    parts.append(Component("packaging", LABELS["packaging"], MAX_POINTS["packaging"], p_points, p_basis, p_why,
                           pkey.replace("_", " ")))

    # ---- durability ---------------------------------------------------------
    d_points, d_why = durability_points(attrs.get("warranty_months"))
    basis = "verified" if d_points else "unknown"
    # Design supports an ordinal serviceability estimate, never a lifespan in months.
    design = {
        "refill_system": (7, "Replaceable contents let the body remain in service across refills."),
        "single_use": (0, "Designed for disposal after one use."),
        "durable_reusable": (8, "Designed for repeated long-term use."),
        "reusable_long": (7, "Designed for extended reuse."),
        "reusable_months": (5, "Designed for repeated use over months."),
        "durable_appliance": (8, "Designed for long-term appliance service."),
    }
    if not d_points and rkey in design:
        d_points, rationale = design[rkey]
        basis, d_why = "inferred", rationale + " Design estimate, without a measured lifespan."
    elif not d_points and product.get("swap_group") == "pen" and rkey == "consumable" and attrs.get("fixed_cartridge"):
        basis, d_points, d_why = "inferred", 2, "The fixed cartridge limits service to the original ink supply."
    parts.append(Component("durability", LABELS["durability"], MAX_POINTS["durability"], d_points, basis, d_why))

    # ---- certifications -----------------------------------------------------
    certs = product.get("certifications") or []
    c_points = 0
    scored: list[str] = []
    for cert in certs:
        kind = cert.get("kind", "claim")
        pts = CERT_POINTS.get(kind, 0)
        if pts:
            c_points += pts
            scored.append(cert.get("name", "certification"))
    c_points = min(c_points, CERT_CAP)
    if scored:
        c_note = "Scored: " + ", ".join(scored) + "."
    elif certs:
        c_note = "Only unverified marketing claims were found, which score 0."
    else:
        c_note = "No third-party certification was stated for this product."
    parts.append(Component("certifications", LABELS["certifications"], MAX_POINTS["certifications"], c_points,
                           "verified" if scored else "unknown", c_note,
                           ", ".join(scored)))

    total = int(sum(p.points for p in parts))
    total = max(0, min(100, total))
    assessable = sum(p.max_points for p in parts if not p.unknown)
    total = round(100 * total / assessable) if assessable else 0
    coverage = assessable / sum(MAX_POINTS.values())
    unknown = [p.label for p in parts if p.unknown]
    return EcoScore(total=total, grade=grade_for(total), components=parts,
                    evidence_coverage=coverage, unknown=unknown, flags=flags)


def shared_scores(scores):
    """Calculate comparable totals over the intersection of assessable criteria."""
    shared = set.intersection(*[{c["key"] for c in score["components"] if c["basis"] != "unknown"}
                                for score in scores])
    totals = []
    weight = 0
    for score in scores:
        parts = [c for c in score["components"] if c["key"] in shared]
        weight = sum(c["max_points"] for c in parts)
        totals.append(round(100 * sum(c["points"] for c in parts) / weight) if weight else None)
    return totals, weight

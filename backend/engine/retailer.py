"""Resolve retailer links and score product-specific structured data."""
import hashlib
import http.client
import ipaddress
import json
import re
import socket
import ssl
from html import unescape
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from .ecoscore import MATERIAL_SCORES, compute_eco_score
from .query_parser import PRODUCT_TYPES, parse_query

_MATERIAL_SYNONYMS: list[tuple[str, str]] = [
    ("stainless_steel", r"\b(?:stainless\s*steel|thermosteel|thermo\s*steel|ss\s*304|ss304|304\s*steel|18/8\s*steel|inox)\b|\bsteel\b(?!\s+wool)"),
    ("cast_iron", r"\bcast\s*iron\b"),
    ("borosilicate_glass", r"\bborosilicate(?:\s*glass)?\b"),
    ("glass", r"\bglass\b"),
    ("terracotta", r"\b(?:terracotta|earthen(?:ware)?|clay|kulhad|matka)\b"),
    ("neem_wood", r"\b(?:neem\s*wood|neem)\b"),
    ("bamboo", r"\bbamboo\b"),
    ("jute", r"\b(?:jute|burlap|hessian)\b"),
    ("organic_cotton", r"\borganic\s*cotton\b"),
    ("cotton", r"\b(?:cotton|khadi)\b"),
    ("recycled_paper", r"\brecycled\s*paper\b"),
    ("paper", r"\b(?:paper|paperboard|cardboard|kraft)\b"),
    ("soapnut", r"\b(?:soapnut|soapnuts|reetha|ritha)\b"),
    ("solid_bar", r"\b(?:solid\s*bar|shampoo\s*bar|soap\s*bar|bathing\s*bar)\b"),
    ("powder_concentrate", r"\b(?:powder\s*concentrate|concentrate)\b"),
    ("plant_based_liquid", r"\bplant[- ]based\b"),
    ("medical_silicone", r"\b(?:medical(?:\s*grade)?\s*silicone|silicone)\b"),
    ("beeswax", r"\bbeeswax\b"),
    ("recycled_plastic", r"\b(?:recycled\s*plastic|rpet|post[- ]consumer\s*plastic)\b"),
    ("virgin_plastic", r"\b(?:virgin\s*plastic|polypropylene|tritan|hdpe|ldpe|polycarbonate|acrylic|melamine)\b|(?<!no\s)(?<!without\s)(?<!zero\s)(?<!non[- ])\bplastic\b(?!\s*free|-free)"),
    ("coated_aluminium", r"\b(?:coated\s*alumin(?:i)?um|non[- ]?stick|teflon|ptfe)\b"),
    ("electronics", r"\b(?:electronics|bldc|circuit)\b"),
]

_EOL_BY_MATERIAL = {
    "stainless_steel": "recyclable_metal",
    "cast_iron": "recyclable_metal",
    "borosilicate_glass": "recyclable_glass",
    "glass": "recyclable_glass",
    "jute": "textile_reuse",
    "organic_cotton": "textile_reuse",
    "cotton": "textile_reuse",
    "terracotta": "inert_ceramic",
    "neem_wood": "compostable_natural",
    "bamboo": "compostable_natural",
    "recycled_paper": "recyclable_paper",
    "paper": "recyclable_paper",
    "virgin_plastic": "recyclable_plastic_limited",
    "recycled_plastic": "recyclable_plastic_limited",
}

_REUSABLE_GROUPS = {
    "water_bottle", "coffee_cup", "lunch_box", "food_container", "cookware",
    "cutlery", "straw", "shopping_bag", "composter", "recycling_bin",
}
_DURABLE_MATERIALS = {
    "stainless_steel", "cast_iron", "borosilicate_glass", "glass", "terracotta",
    "medical_silicone", "jute", "cotton", "organic_cotton", "bamboo", "neem_wood",
}
_BLOCKED_TITLES = re.compile(r"^(?:access denied|just a moment|robot check|attention required|403 forbidden|blocked)\b", re.I)


def parts_for(url):
    if not isinstance(url, str) or not url.strip() or len(url) > 262144:
        raise ValueError("Enter a retailer product link under 256 KiB")
    url = url.strip()
    if any(ord(c) < 32 for c in url) or "\\" in url:
        raise ValueError("Enter a valid retailer product link")
    parts = urlsplit(url if "://" in url else "https://" + url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or "." not in parts.hostname
            or parts.username is not None or parts.password is not None
            or parts.port not in (None, 443 if parts.scheme == "https" else 80)):
        raise ValueError("Enter a public HTTP or HTTPS retailer product link")
    return parts


def read_page(url):
    for _ in range(7):
        parts = parts_for(url)
        host = parts.hostname.encode("idna").decode()
        port = 443 if parts.scheme == "https" else 80
        targets = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not targets or any(not ipaddress.ip_address(t[4][0]).is_global for t in targets):
            raise ValueError("The link must point to a public retailer")
        # Connect to the checked address and verify TLS against the original host.
        con = http.client.HTTPConnection(host, port, timeout=5)
        try:
            with socket.create_connection((targets[0][4][0], port), timeout=5) as raw:
                con.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host) if port == 443 else raw
                path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
                con.request("GET", quote(path, safe="/?&=+%:@,!$()*;~-"), headers={"Accept": "text/html", "User-Agent": "EcoFind/1.0"})
                response = con.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.getheader("Location", ""))
                    continue
                if response.status != 200:
                    raise ValueError("The retailer could not provide this page. Try a direct product link.")
                data = response.read(4_000_000)
                return data.decode("utf8", "replace"), url
        finally:
            con.close()
    raise ValueError("This link redirects too many times")


class ProductMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.blocks = []
        self.meta = {}
        self.heading = None
        self.headings = {}

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "title"):
            self.heading = tag
        if tag == "meta":
            fields = dict(attrs)
            key = fields.get("property") or fields.get("name") or fields.get("itemprop")
            if key and fields.get("content"):
                self.meta[key.lower()] = fields["content"]
        if tag == "script":
            self.active = (dict(attrs).get("type") or "").lower().split(";")[0].strip() == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == self.heading:
            self.heading = None
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.heading:
            self.headings[self.heading] = self.headings.get(self.heading, "") + data
        if self.active:
            try:
                self.blocks.append(json.loads(data))
            except ValueError:
                pass


def products_in(node):
    if isinstance(node, list):
        for child in node:
            yield from products_in(child)
    elif isinstance(node, dict):
        kinds = node.get("@type", [])
        if "Product" in (kinds if isinstance(kinds, list) else [kinds]):
            yield node
        elif "@graph" in node:
            yield from products_in(node["@graph"])
        elif "mainEntity" in node:
            yield from products_in(node["mainEntity"])


def listing_query(query):
    tracking = {"gclid", "fbclid", "ref_", "ref", "tag", "msclkid"}
    return [q for q in query.split("&") if q and not q.lower().startswith("utm_")
            and q.partition("=")[0].lower() not in tracking]


def identity(link):
    p = urlsplit(link)
    return (p.hostname, p.path.rstrip("/"), tuple(sorted(listing_query(p.query))))


def _slug_text(url: str) -> str:
    segments = [s for s in urlsplit(url).path.split("/") if s]
    words = []
    for seg in segments:
        cleaned = re.sub(r"[-_]+", " ", re.sub(r"\.[a-z0-9]{2,5}$", "", seg, flags=re.I)).strip()
        if cleaned and not cleaned.isdigit() and cleaned.lower() not in ("p", "dp", "gp", "product", "products", "item", "buy"):
            words.append(cleaned)
    return " ".join(words)


def _detect_material(*texts: str) -> str:
    for text in texts:
        if not text:
            continue
        low = text.lower()
        for material_key, pattern in _MATERIAL_SYNONYMS:
            if re.search(pattern, low):
                return material_key
    return "unknown"


def resolve_link(url, rec):
    url = parts_for(url).geturl()

    key = identity(url)
    for item in rec.items:
        if key == identity(item.product["purchase_url"]):
            return rec.detail(item.product["id"])
    try:
        parts = urlsplit(url)
        # Remove marketing parameters before fetching oversized links. Keep variant identifiers.
        if len(url) > 4096:
            url = parts._replace(query="&".join(listing_query(parts.query)), fragment="").geturl()
        html, url = read_page(url)
    except (OSError, http.client.HTTPException, UnicodeError, ValueError) as exc:
        slug = _slug_text(url)
        if len(slug.split()) >= 2:
            try:
                return listing_detail(url, {"name": slug.title()}, repr(identity(url)))
            except ValueError:
                pass
        if isinstance(exc, ValueError):
            raise
        raise ValueError("EcoFind could not read this retailer page.") from exc
    parser = ProductMarkup()
    parser.feed(html)
    records = list(products_in(parser.blocks))
    title = parser.meta.get("og:title") or parser.meta.get("twitter:title") or parser.meta.get("name") or parser.headings.get("h1") or parser.headings.get("title", "")
    if _BLOCKED_TITLES.search((title or "").strip()) and not records:
        slug = _slug_text(url)
        title = slug.title() if len(slug.split()) >= 2 else title
    if len(records) > 1:
        records = [r for r in records if (isinstance(r.get("url"), str)
                   and identity(urljoin(url, r["url"])) == identity(url))
                   or (r.get("name") and str(r["name"]).lower() in title.lower())]
    if len(records) > 1:
        raise ValueError("This listing contains several products. Enter the details of the one you want.")
    record = records[0] if records else {"name": title, "material": parser.meta.get("material"), "description":
        parser.meta.get("og:description") or parser.meta.get("description") or parser.meta.get("twitter:description", ""),
        "offers": {"price": parser.meta.get("product:price:amount"),
                   "priceCurrency": parser.meta.get("product:price:currency")}}
    return listing_detail(url, record, repr(identity(url)))


def listing_detail(url, record, identity_key):
    if not isinstance(record.get("name"), str) or not record["name"].strip():
        raise ValueError("This page has no readable product name.")
    name = unescape(record["name"]).strip()
    slug = _slug_text(url)
    types = parse_query(name).product_types or parse_query(slug).product_types
    group = types[0] if len(types) == 1 else None
    raw_material = record.get("material")
    raw_material = raw_material.strip().lower() if isinstance(raw_material, str) else ""
    mapping = {key.replace("_", " "): key for key in MATERIAL_SCORES if key != "unknown"}
    description = re.sub(r"<[^>]+>", " ", str(record.get("description") or ""))
    wording = (name + " " + unescape(description) + " " + slug).lower()

    material_key = mapping.get(raw_material, "unknown")
    if material_key == "unknown":
        material_key = _detect_material(raw_material, name, slug, unescape(description))

    attrs = {"material_key": material_key}
    warranty = re.search(r"\b(\d{1,2})[ -](year|month)s?\s+(?:limited )?warranty\b", wording)
    if warranty:
        attrs["warranty_months"] = int(warranty[1]) * (12 if warranty[2] == "year" else 1)
    if re.search(r"\b(?:packed|packaged|ships) in (?:a )?(?:cardboard|paperboard) box\b", wording):
        attrs["packaging_class"] = "paper_recyclable"
    if material_key in ("virgin_plastic", "recycled_plastic"):
        attrs["contains_plastic"] = True
    if re.search(r"\b(single[ -]use|disposable)\b", name, re.I):
        attrs["reuse_class"] = "consumable" if types == ["pen"] else "single_use"
    elif re.search(r"\brefillable\b", wording) and not re.search(r"\b(non[ -]?|not (?:a |even )?)refillable", wording):
        attrs["reuse_class"] = "refill_system"
    elif re.search(r"\breusable\b", wording) and not re.search(r"\b(non[ -]?|not )reusable", wording):
        attrs["reuse_class"] = "durable_reusable"
    elif group in _REUSABLE_GROUPS and material_key != "unknown":
        attrs["reuse_class"] = "durable_reusable" if material_key in _DURABLE_MATERIALS else "reusable_long"

    if material_key in _EOL_BY_MATERIAL:
        attrs["eol"] = _EOL_BY_MATERIAL[material_key]

    eco = compute_eco_score({"attrs": attrs}).to_dict()
    if not eco["evidence_coverage"]:
        raise ValueError("This listing has too little product-specific evidence to calculate a score.")
    offers = record.get("offers")
    if isinstance(offers, list):
        offers = next((offer for offer in offers if isinstance(offer, dict)), {})
    offer = offers if isinstance(offers, dict) else {}
    price = str(offer.get("price", ""))
    return {"id": "link-" + hashlib.sha256(identity_key.encode()).hexdigest(), "name": name,
            "swap_group": group, "category": PRODUCT_TYPES[group][0] if group else None, "purchase_url": url,
            "retailer": urlsplit(url).hostname, "external": True, "eco": eco,
            "price_inr": float(price) if offer.get("priceCurrency") == "INR" and re.fullmatch(r"\d{1,10}(?:\.\d{1,2})?", price) else None}

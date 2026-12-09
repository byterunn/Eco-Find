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
from urllib.parse import urljoin, urlsplit, urlunsplit

from .ecoscore import compute_eco_score
from .query_parser import PRODUCT_TYPES, parse_query


def parts_for(url):
    if not isinstance(url, str) or len(url) > 4096:
        raise ValueError("Enter a retailer product link")
    parts = urlsplit(url.strip())
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.port not in (None, 443)):
        raise ValueError("Enter a public HTTPS retailer product link")
    return parts


def read_page(url):
    for _ in range(4):
        parts = parts_for(url)
        host = parts.hostname.encode("idna").decode()
        targets = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not targets or any(not ipaddress.ip_address(t[4][0]).is_global for t in targets):
            raise ValueError("The link must point to a public retailer")
        # Connect to the checked address and verify TLS against the original host.
        con = http.client.HTTPSConnection(host, timeout=5)
        try:
            with socket.create_connection((targets[0][4][0], 443), timeout=5) as raw:
                con.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
                path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
                con.request("GET", path, headers={"Accept": "text/html", "User-Agent": "EcoFind/1.0"})
                response = con.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.getheader("Location", ""))
                    continue
                if response.status != 200:
                    raise ValueError("The retailer could not provide this page. Try a direct product link.")
                data = response.read(2_000_001)
                if len(data) > 2_000_000:
                    raise ValueError("This retailer page is too large to analyse")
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

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            fields = dict(attrs)
            key = fields.get("property") or fields.get("name")
            if key and fields.get("content"):
                self.meta[key.lower()] = fields["content"]
        if tag == "script":
            self.active = dict(attrs).get("type", "") == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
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


def resolve_link(url, rec):
    parts_for(url)

    def identity(link):
        p = urlsplit(link)
        return (p.hostname, p.path.rstrip("/"), tuple(q for q in p.query.split("&") if q and not q.startswith("utm_")))
    for item in rec.items:
        if identity(url) == identity(item.product["purchase_url"]):
            return rec.detail(item.product["id"])
    try:
        html, url = read_page(url)
    except (OSError, http.client.HTTPException, UnicodeError) as exc:
        raise ValueError("EcoFind could not read this retailer. Try another direct product link.") from exc
    parser = ProductMarkup()
    parser.feed(html)
    records = list(products_in(parser.blocks))
    if not records and parser.meta.get("og:type", "").lower() in ("product", "product.item"):
        records = [{"name": parser.meta.get("og:title"),
                    "description": parser.meta.get("og:description", ""),
                    "offers": {"price": parser.meta.get("product:price:amount"),
                               "priceCurrency": parser.meta.get("product:price:currency")}}]
    if len(records) != 1 or not isinstance(records[0].get("name"), str):
        raise ValueError("This page needs a single identifiable product. Try the manufacturer's product link.")
    record = records[0]
    name = unescape(record["name"])
    types = parse_query(name).product_types
    if len(types) != 1:
        raise ValueError("Could not identify one comparable product type from this listing")
    material = record.get("material")
    material = material.strip().lower() if isinstance(material, str) else ""
    mapping = {"stainless steel":"stainless_steel", "bamboo":"bamboo", "glass":"glass",
               "recycled paper":"recycled_paper", "cotton":"cotton", "jute":"jute", "paper":"paper",
               "virgin plastic":"virgin_plastic", "recycled plastic":"recycled_plastic"}
    attrs = {"material_key": mapping.get(material, "unknown")}
    description = re.sub(r"<[^>]+>", " ", str(record.get("description") or ""))
    wording = (name + " " + unescape(description)).lower()
    if not material:
        for candidate in sorted(mapping, key=len, reverse=True):
            if re.search(r"\b(?:made (?:from|of)|body material:)\s+" + candidate + r"\b", wording):
                material = candidate
                attrs["material_key"] = mapping[material]
                break
    warranty = re.search(r"\b(\d{1,2})[ -](year|month)s?\s+(?:limited )?warranty\b", wording)
    if warranty:
        attrs["warranty_months"] = int(warranty[1]) * (12 if warranty[2] == "year" else 1)
    if re.search(r"\b(?:packed|packaged|ships) in (?:a )?(?:cardboard|paperboard) box\b", wording):
        attrs["packaging_class"] = "paper_recyclable"
    if material in ("virgin plastic", "recycled plastic"):
        attrs["contains_plastic"] = True
    if re.search(r"\b(single[ -]use|disposable)\b", name, re.I):
        attrs["reuse_class"] = "consumable" if types == ["pen"] else "single_use"
    elif re.search(r"\brefillable\b", wording) and not re.search(r"\b(non[ -]?|not (?:a |even )?)refillable", wording):
        attrs["reuse_class"] = "refill_system"
    eol = {"stainless steel":"recyclable_metal", "glass":"recyclable_glass", "jute":"textile_reuse"}
    if material in eol:
        attrs["eol"] = eol[material]
    eco = compute_eco_score({"attrs":attrs}).to_dict()
    if not eco["evidence_coverage"]:
        raise ValueError("This listing has too little product-specific evidence to calculate a score.")
    offers = record.get("offers")
    offer = offers if isinstance(offers, dict) else {}
    price = str(offer.get("price", ""))
    return {"id":"link-" + hashlib.sha256(repr(identity(url)).encode()).hexdigest(), "name":name,
            "swap_group":types[0], "category":PRODUCT_TYPES[types[0]][0], "purchase_url":url,
            "retailer":urlsplit(url).hostname, "external":True, "eco":eco,
            "price_inr":float(price) if offer.get("priceCurrency") == "INR" and re.fullmatch(r"\d{1,10}(?:\.\d{1,2})?", price) else None}

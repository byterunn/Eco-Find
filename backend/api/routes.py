"""REST API. All responses are JSON; errors use {"error": "..."} with a 4xx status."""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import time
from werkzeug.security import check_password_hash, generate_password_hash
from flask import Blueprint, current_app, jsonify, request

from ..engine.ecoscore import (MAX_POINTS, MATERIAL_SCORES, REUSE_SCORES, EOL_SCORES,
                               PACKAGING_SCORES, CERT_POINTS, compute_eco_score, shared_scores)
from ..engine.retailer import identity, parts_for, resolve_link
from ..engine.query_parser import CATEGORIES, PRODUCT_TYPES
from ..engine.recommender import Recommender, WEIGHTS

api = Blueprint("api", __name__, url_prefix="/api")

MAX_COMPARE = 4


def svc():
    return current_app.config["SERVICES"]


def err(msg: str, status: int = 400):
    return jsonify({"error": msg}), status


def user_id() -> str:
    account = active_account()
    if account:
        return account["id"]
    guest = request.headers.get("X-User-Id", "")
    return svc().repo.ensure_user(None if guest.startswith("acct-") else guest)


def token_digest():
    return hashlib.sha256(request.cookies.get("ecofind_session", "").encode()).hexdigest()


def active_account():
    with svc().repo.connect() as con:
        return con.execute("SELECT id,email FROM accounts JOIN account_sessions ON accounts.id=account_id "
                           "WHERE digest=? AND expires>?", (token_digest(), time.time())).fetchone()


@api.get("/account")
def account_status():
    account = active_account()
    return jsonify(email=account["email"] if account else None)


@api.post("/account/<action>")
def authenticate(action):
    if not request.is_json:
        return err("Submit the account form")
    with svc().repo.connect() as con:
        if action == "logout":
            con.execute("DELETE FROM account_sessions WHERE digest=?", (token_digest(),))
            con.commit()
            response = jsonify(email=None)
            response.delete_cookie("ecofind_session")
            return response
        if action not in ("register", "login"):
            return err("Unknown account action", 404)
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return err("Enter an email address and password")
        email, password = body.get("email"), body.get("password")
        if not isinstance(email, str) or not isinstance(password, str):
            return err("Enter an email address and password")
        email = email.strip().lower()
        if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(password) > 256:
            return err("Check your email address and password")
        if action == "register":
            if len(password) < 10:
                return err("Choose a password of at least 10 characters")
            uid = "acct-" + secrets.token_hex(16)
            try:
                con.execute("INSERT INTO users VALUES (?,CURRENT_TIMESTAMP)", (uid,))
                con.execute("INSERT INTO accounts VALUES (?,?,?)", (uid, email, generate_password_hash(password)))
            except sqlite3.IntegrityError:
                return err("An account already exists for this email", 409)
        else:
            row = con.execute("SELECT * FROM accounts WHERE email=?", (email,)).fetchone()
            if not row or not check_password_hash(row["password_hash"], password):
                return err("Email or password is incorrect", 401)
            uid = row["id"]
        token = secrets.token_urlsafe(32)
        duration = 30 * 86400
        con.execute("DELETE FROM account_sessions WHERE expires<=? OR digest=?", (time.time(), token_digest()))
        con.execute("INSERT INTO account_sessions VALUES (?,?,?)",
                    (hashlib.sha256(token.encode()).hexdigest(), uid, int(time.time()) + duration))
        con.commit()
        response = jsonify(email=email)
        response.set_cookie("ecofind_session", token, max_age=duration, httponly=True,
                            secure=request.is_secure, samesite="Lax")
        return response


def _int_arg(name: str, default: int, lo: int, hi: int):
    raw = request.args.get(name)
    if raw is None:
        return default
    try:
        return max(lo, min(int(raw), hi))
    except ValueError:
        return None


@api.get("/health")
def health():
    return jsonify({"status": "ok", "products": len(svc().rec.items)})


@api.get("/meta")
def meta():
    s = svc()
    prices = [it.product["price_inr"] for it in s.rec.items if it.product.get("price_inr")]
    return jsonify({
        "catalogue": s.meta,
        "stats": s.repo.stats(),
        "categories": s.rec.categories(),
        "price_range": [min(prices), max(prices)] if prices else [0, 0],
        "materials": sorted({it.product["attrs"].get("material_key") for it in s.rec.items} - {"unknown", None}),
        "weights": WEIGHTS,
        "score_max": MAX_POINTS,
        "eco_rules": {
            "material": {k: {"points": v[0], "why": v[1]} for k, v in MATERIAL_SCORES.items()},
            "reusability": {k: {"points": v[0], "why": v[1]} for k, v in REUSE_SCORES.items()},
            "end_of_life": {k: {"points": v[0], "why": v[1]} for k, v in EOL_SCORES.items()},
            "packaging": {k: {"points": v[0], "why": v[1]} for k, v in PACKAGING_SCORES.items()},
            "certifications": CERT_POINTS,
        },
        "product_types": reserved_product_types(),
    })


def reserved_product_types() -> dict:
    counts: dict[str, int] = {}
    for it in svc().rec.items:
        counts[it.product["swap_group"]] = counts.get(it.product["swap_group"], 0) + 1
    return {k: {"category": v[0], "count": counts.get(k, 0)} for k, v in PRODUCT_TYPES.items() if counts.get(k)}


@api.get("/products")
def products():
    s = svc()
    cat = request.args.get("category")
    sort = request.args.get("sort", "featured")
    limit = _int_arg("limit", 100, 1, 200)
    if limit is None:
        return err("limit must be an integer")
    if cat and cat not in CATEGORIES:
        return err(f"Unknown category '{cat}'")
    items = [it for it in s.rec.items if not cat or it.product["category"] == cat]
    if sort == "eco":
        items.sort(key=lambda it: -it.eco.total)
    elif sort == "price_asc":
        items.sort(key=lambda it: (it.product.get("price_inr") is None, it.product.get("price_inr") or 0))
    elif sort == "price_desc":
        items.sort(key=lambda it: -(it.product.get("price_inr") or 0))
    elif sort == "recent":
        items = list(reversed(items))
    elif sort == "featured":
        items.sort(key=lambda it: -(it.eco.total + (8 if it.product.get("image") and "/illustrations/" not in it.product["image"] else 0)
                                    + (5 if it.product.get("availability") == "in_stock" else 0)
                                    + (4 if it.product.get("verification") == "page" else 0)))
    else:
        return err(f"Unknown sort '{sort}'")
    return jsonify({"products": [Recommender.card(it.product, it.eco) for it in items[:limit]], "total": len(items)})


@api.get("/products/<product_id>")
def product_detail(product_id: str):
    s = svc()
    detail = s.rec.detail(product_id)
    if not detail:
        return err("Product not found", 404)
    detail["alternatives"] = s.rec.alternatives(product_id)
    detail["saved"] = product_id in s.repo.saved_ids(user_id())
    return jsonify(detail)


@api.get("/featured")
def featured():
    s = svc()
    return jsonify({
        "featured": s.rec.featured(6),
        "recent": [Recommender.card(it.product, it.eco) for it in list(reversed(s.rec.items))[:4]],
    })


@api.post("/search")
def search():
    s = svc()
    body = request.get_json(silent=True) or {}
    query = (body.get("query") or "").strip()
    filters = body.get("filters") or {}
    if not isinstance(filters, dict):
        return err("filters must be an object")
    if len(query) > 300:
        return err("Query is too long (300 characters max)")
    if not query and not any(filters.values()):
        return err("Enter a description of what you need, or choose a category")

    clean: dict = {}
    for key in ("category", "material", "sort", "availability"):
        if filters.get(key):
            clean[key] = str(filters[key])
    if clean.get("category") and clean["category"] not in CATEGORIES:
        return err(f"Unknown category '{clean['category']}'")
    for key in ("max_price", "min_eco"):
        if filters.get(key) not in (None, ""):
            try:
                clean[key] = float(filters[key])
            except (TypeError, ValueError):
                return err(f"{key} must be a number")
            if clean[key] < 0:
                return err(f"{key} must be positive")
    if filters.get("reusable_only"):
        clean["reusable_only"] = True
    try:
        limit = int(filters.get("limit", 24))
    except (TypeError, ValueError):
        return err("limit must be an integer")
    clean["limit"] = max(1, min(limit, 48))

    uid = user_id()
    result = s.rec.search(query, clean, limit=clean["limit"])
    s.repo.log_search(uid, query, result["requirements"], [r["id"] for r in result["results"]])
    result["swaps"] = _suggest_swaps(s, result, clean.get("max_price") or result["requirements"].get("budget_max"))
    return jsonify(result)


def _suggest_swaps(s, result: dict, budget) -> list[dict]:
    """Offer an EcoSwap for the top product type found, if a conventional baseline exists."""
    types = result["requirements"].get("product_types") or []
    for group in types:
        entry = s.swap.baseline_for_group(group)
        if not entry:
            continue
        for candidate in result["results"]:
            if candidate["swap_group"] != group:
                continue
            comparison = s.swap.swap_for_product(candidate["id"], budget)
            if comparison["delta"]["eco"] > 0:
                return [{
                    "swap_group": group, "baseline": comparison["before"],
                    "alternative": comparison["after"], "eco_gain": comparison["delta"]["eco"],
                    "comparison": comparison,
                }]
    return []


@api.get("/ecoswap")
def ecoswap_scenarios():
    s = svc()
    return jsonify({"scenarios": s.swap.scenarios()})


@api.get("/ecoswap/<baseline_id>")
def ecoswap_compare(baseline_id: str):
    s = svc()
    budget = request.args.get("budget")
    parsed = None
    if budget:
        try:
            parsed = float(budget)
        except ValueError:
            return err("budget must be a number")
    result = s.swap.compare_baseline(baseline_id, parsed)
    if result.get("error"):
        return err(result["error"], result.get("status", 400))
    return jsonify(result)


@api.get("/products/<product_id>/swap")
def product_swap(product_id: str):
    s = svc()
    result = s.swap.swap_for_product(product_id)
    if result.get("error"):
        return err(result["error"], result.get("status", 400))
    return jsonify(result)


def external_detail(item, manual=False):
    name = item.get("name")
    category = item.get("category")
    if not isinstance(name, str) or not name.strip() or len(name) > 160:
        raise ValueError("Enter a product name of up to 160 characters")
    if not isinstance(category, str) or (category not in CATEGORIES and not manual):
        raise ValueError("Select a catalogue category")
    attrs = {}
    for key, rules in (("material_key", MATERIAL_SCORES), ("reuse_class", REUSE_SCORES),
                       ("eol", EOL_SCORES), ("packaging_class", PACKAGING_SCORES)):
        value = item.get(key, "unknown")
        if not isinstance(value, str) or value not in rules:
            raise ValueError("Invalid " + key)
        attrs[key] = value
    plastic = item.get("contains_plastic", "unknown")
    if plastic not in ("yes", "no", "unknown"):
        raise ValueError("Invalid plastic content")
    attrs["contains_plastic"] = {"yes": True, "no": False, "unknown": "unknown"}[plastic]
    for key in ("price_inr", "warranty_months"):
        value = item.get(key)
        if value is not None and (type(value) not in (int, float) or not 0 <= value <= 1e9):
            raise ValueError("Enter a valid " + key.replace("_", " "))
    attrs["warranty_months"] = item.get("warranty_months")
    cert = item.get("certification")
    if cert is not None and (not isinstance(cert, str) or cert not in CERT_POINTS):
        raise ValueError("Invalid certification kind")
    eco = compute_eco_score({"attrs": attrs, "certifications": [{"kind": cert}] if cert else []}).to_dict()
    for component in eco["components"]:
        if component["basis"] != "unknown":
            component["basis"] = "user supplied"
    return {"name": name.strip(), "category": category, "external": True,
            "price_inr": item.get("price_inr"), "material_key": attrs["material_key"], "eco": eco}


@api.post("/compare")
def compare():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return err("Provide a list of products to compare")
    items = body.get("items", body.get("ids", body.get("product_ids")))
    if not isinstance(items, list) or not 2 <= len(items) <= MAX_COMPARE:
        return err(f"Choose between 2 and {MAX_COMPARE} products")
    details = []
    for index, item in enumerate(items):
        if isinstance(item, dict) and "url" in item:
            try:
                url = parts_for(item["url"]).geturl()
            except ValueError as exc:
                return err(f"Product {index + 1}: {exc}")
            try:
                if "facts" in item:
                    facts = item["facts"]
                    if not isinstance(facts, dict):
                        raise ValueError("Enter the product details")
                    product = external_detail({**facts, "category": "other"}, manual=True)
                    if not product["eco"]["evidence_coverage"]:
                        raise ValueError("Enter at least one environmental attribute from the listing")
                    product.update(id="link-" + hashlib.sha256(repr(identity(url)).encode()).hexdigest(),
                                   category=None, purchase_url=url)
                else:
                    product = resolve_link(url, svc().rec)
            except ValueError as exc:
                return jsonify(error=str(exc), detail_index=index), 422
        elif isinstance(item, dict):
            try:
                product = external_detail(item)
            except ValueError as exc:
                return err(str(exc))
            product["id"] = f"external:{index}"
        elif isinstance(item, str):
            product = svc().rec.detail(item)
            if not product:
                return err("Product not found", 404)
        else:
            return err("Invalid selection")
        details.append(product)
    if len({p["id"] for p in details}) != len(details):
        return err("Choose distinct products")
    if len({p["category"] for p in details if p["category"]}) > 1:
        return err("Choose products from the same category")
    if any(isinstance(i, dict) and "url" in i for i in items) and len({p["swap_group"] for p in details if p.get("swap_group")}) > 1:
        return err("Choose two products that do the same job")
    totals, _ = shared_scores([p["eco"] for p in details])
    for product, total in zip(details, totals):
        product["comparison_score"] = total
    assessed = [p for p in details if p["comparison_score"] is not None]
    highest = max((p["comparison_score"] for p in assessed), default=None)
    leaders = [p["id"] for p in assessed if p["comparison_score"] == highest]
    cheapest = min((p for p in details if p["price_inr"] is not None),
                   key=lambda p: p["price_inr"], default=None)
    return jsonify({"products": details, "category": details[0]["category"],
                    "group": details[0].get("swap_group") or details[0]["category"],
                    "best_eco": leaders[0] if len(leaders) == 1 else None, "leaders": leaders,
                    "cheapest": cheapest["id"] if cheapest else None})


@api.get("/saved")
def list_saved():
    s = svc()
    ids = s.repo.saved_ids(user_id())
    products = [s.rec.detail(pid) for pid in ids if s.rec.by_id.get(pid)]
    return jsonify({"ids": ids, "products": products})


@api.post("/saved")
def save_product():
    s = svc()
    body = request.get_json(silent=True) or {}
    pid = str(body.get("product_id") or "")
    if not pid:
        return err("product_id is required")
    if not s.repo.save(user_id(), pid):
        return err("Product not found", 404)
    return jsonify({"saved": True, "ids": s.repo.saved_ids(user_id())})


@api.delete("/saved/<product_id>")
def unsave_product(product_id: str):
    svc().repo.unsave(user_id(), product_id)
    return jsonify({"saved": False, "ids": svc().repo.saved_ids(user_id())})


@api.route("/preferences", methods=["GET", "PUT"])
def preferences():
    s = svc()
    uid = user_id()
    if request.method == "GET":
        return jsonify({"preferences": s.repo.preferences(uid)})
    body = request.get_json(silent=True) or {}
    prefs = {k: v for k, v in body.items() if k in ("max_price", "category", "material", "reusable_only", "min_eco")}
    return jsonify({"preferences": s.repo.set_preferences(uid, prefs)})


@api.get("/score/<product_id>")
def score(product_id: str):
    s = svc()
    if not s.rec.by_id.get(product_id):
        return err("Product not found", 404)
    return jsonify(s.rec.by_id[product_id].eco.to_dict())


@api.get("/learn")
def learn():
    from ..data_layer.content import load_learn
    return jsonify(load_learn())


@api.errorhandler(404)
def api_not_found(_):
    return err("Not found", 404)
@api.post("/eeko")
def eeko():
    from ..engine.eeko import answer
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("mode", "green") != "green":
        return err("Choose a chat")
    messages = body.get("messages")
    if (not isinstance(messages, list) or not 1 <= len(messages) <= 8 or
            any(not isinstance(m, str) or not m.strip() or len(m) > 1500 for m in messages)):
        return err("Enter a question of up to 1500 characters")
    return jsonify(reply=answer("green", messages, svc().rec))

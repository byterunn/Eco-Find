"""API tests against the real Flask app and a temporary SQLite database."""
from __future__ import annotations

import pytest

from backend.app import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "test.db"))
    app.config.update(TESTING=True)
    with app.test_client() as c:
        yield c


def test_health_and_meta(client):
    r = client.get("/api/health").get_json()
    assert r["status"] == "ok" and r["products"] >= 60
    meta = client.get("/api/meta").get_json()
    assert meta["stats"]["products"] == r["products"]
    assert any(c["key"] == "drinkware" and c["count"] > 0 for c in meta["categories"])


def test_search_endpoint(client):
    r = client.post("/api/search", json={"query": "reusable water bottle under ₹800"})
    assert r.status_code == 200
    data = r.get_json()
    assert data["results"]
    assert data["requirements"]["budget_max"] == 800
    assert data["pipeline"]


def test_search_validation(client):
    assert client.post("/api/search", json={}).status_code == 400
    assert client.post("/api/search", json={"query": "x", "filters": {"category": "nope"}}).status_code == 400
    assert client.post("/api/search", json={"query": "x", "filters": {"max_price": "abc"}}).status_code == 400


def test_product_detail_and_404(client):
    detail = client.get("/api/products/borosil-crysto-glass-bottle-1l").get_json()
    assert detail["brand"] == "Borosil"
    assert detail["eco"]["total"] > 0
    assert detail["purchase_url"].startswith("https://")
    assert client.get("/api/products/does-not-exist").status_code == 404


def test_ecoswap_endpoints(client):
    scenarios = client.get("/api/ecoswap").get_json()["scenarios"]
    assert scenarios, "expected at least one EcoSwap scenario"
    first = scenarios[0]["baseline"]["id"]
    comparison = client.get(f"/api/ecoswap/{first}").get_json()
    assert comparison["after"]["eco"]["total"] > comparison["before"]["eco"]["total"]
    assert client.get("/api/ecoswap/base-unknown").status_code == 404


def test_compare_rejects_mixed_categories(client):
    ok = client.post("/api/compare", json={"ids": [
        "borosil-crysto-glass-bottle-1l", "borosil-neo-glass-bottle-550"]})
    assert ok.status_code == 200
    bad = client.post("/api/compare", json={"ids": [
        "borosil-crysto-glass-bottle-1l", "iv-neem-wood-spoon"]})
    assert bad.status_code == 400


def test_saved_products_persist_per_user(client):
    headers = {"X-User-Id": "test-user-1234"}
    assert client.post("/api/saved", json={"product_id": "iv-neem-wood-spoon"}, headers=headers).status_code == 200
    saved = client.get("/api/saved", headers=headers).get_json()
    assert "iv-neem-wood-spoon" in saved["ids"]
    other = client.get("/api/saved", headers={"X-User-Id": "another-user-999"}).get_json()
    assert "iv-neem-wood-spoon" not in other["ids"]
    client.delete("/api/saved/iv-neem-wood-spoon", headers=headers)
    assert client.get("/api/saved", headers=headers).get_json()["ids"] == []


def test_learn_content(client):
    data = client.get("/api/learn").get_json()
    assert len(data["sections"]) >= 5


def test_pen_search_ranks_standalone_affordable_items(client):
    products = client.post("/api/search", json={"query": "normal pen under ₹15"}).get_json()["results"]
    assert products and all(p["swap_group"] == "pen" and p["price_inr"] <= 15 for p in products)
    low_budget = client.post("/api/search", json={"query": "pen under ₹5"}).get_json()
    assert not low_budget["results"] and not low_budget["swaps"]


def test_compare_category_and_external_scores(client):
    ids = ["rescript-eco-notepads-10", "linc-pentonic-black-pen"]
    outside = {"name": "Local refill pen", "category": "stationery", "reuse_class": "refill_system"}
    data = client.post("/api/compare", json={"items": ids + [outside]}).get_json()
    custom = data["products"][-1]
    assert custom["external"] and custom["eco"]["total"] == 80
    assert sum(c["points"] for c in custom["eco"]["components"]) == 24
    assert custom["eco"]["evidence_coverage"] == 0.3
    assert client.post("/api/compare", json={"items": [ids[0], dict(outside, category="bags")]}).status_code == 400


def test_all_product_images_served_locally(client):
    products = client.get("/api/products?limit=200").get_json()["products"]
    for product in products:
        response = client.get("/" + product["image"])
        assert response.status_code == 200 and response.mimetype.startswith("image/"), product["id"]

@pytest.mark.parametrize(("query", "expected"), [
    ("plastic pen", "pen"), ("garbage bags", "bin_liner"), ("trash bag", "bin_liner"),
    ("shopping bags", "shopping_bag"),
])
def test_swap_preserves_product_function(client, query, expected):
    data = client.post("/api/search", json={"query": query}).get_json()
    assert data["results"] and all(p["swap_group"] == expected for p in data["results"])
    swap = data["swaps"][0]
    assert swap["alternative"]["swap_group"] == expected
    assert swap["comparison"]["delta"]["eco"] > 0


def test_account_saves_survive_restart(tmp_path):
    db = str(tmp_path / "account.db")
    credentials = {"email": "reader@example.org", "password": "sample-passphrase"}
    client = create_app(db).test_client()
    assert client.post("/api/account/register", json=credentials).status_code == 200
    client.post("/api/saved", json={"product_id": "iv-neem-wood-spoon"})
    client.post("/api/account/logout", json={})
    assert client.get("/api/account").get_json()["email"] is None
    assert not client.get("/api/saved").get_json()["ids"]
    client = create_app(db).test_client()
    assert client.post("/api/account/login", json=credentials).status_code == 200
    assert client.get("/api/saved").get_json()["ids"] == ["iv-neem-wood-spoon"]


def test_link_comparison_uses_shared_evidence(client, monkeypatch):
    from backend.engine import retailer
    page = '<script type="application/ld+json">{"@type":"Product","name":"Disposable ball pen"}</script>'
    monkeypatch.setattr(retailer, "read_page", lambda url: (page, url))
    response = client.post("/api/compare", json={"items": [
        "linc-pentonic-black-pen", {"url":"https://example.com/pen"}]})
    assert response.status_code == 200
    a, b = response.get_json()["products"]
    assert a["comparison_score"] == 85 and b["comparison_score"] == 25
    assert next(c for c in a["eco"]["components"] if c["key"] == "durability")["basis"] == "inferred"
def test_eeko_responses(client):
    for query, expected in [
        ("What does FSC mean?", "forest"),
        ("how do i reduce plastic usage", "Use what you have first"),
        ("what are the alternatives for plastic straws", "Steel Straw"),
    ]:
        response = client.post("/api/eeko", json={"mode": "green", "messages": [query]})
        assert response.status_code == 200
        assert expected in response.get_json()["reply"]


def test_compare_extracts_material_and_reusability_from_link(client, monkeypatch):
    from backend.engine import retailer
    decathlon_html = (
        '<script type="application/ld+json">'
        '{"@type":"Product","name":"BPA Free Plastic Water Bottle with Handle - 0.75 Litre Green",'
        '"description":"Simple and lightweight flask in polypropylene (0.75L).",'
        '"offers":{"priceCurrency":"INR","price":99}}'
        '</script>'
    )
    monkeypatch.setattr(retailer, "read_page", lambda url: (decathlon_html, url))
    response = client.post("/api/compare", json={"items": [
        {"url": "https://www.milton.in/products/aura-thermosteel-bottle"},
        {"url": "https://www.decathlon.in/p/8331853/bpa-free-plastic-water-bottle-with-handle-0-75-litre-green"},
    ]})
    assert response.status_code == 200
    data = response.get_json()
    a, b = data["products"]
    assert a["eco"]["total"] > b["eco"]["total"]
    assert b["price_inr"] == 99.0
    assert data["best_eco"] == a["id"]


def test_long_link_and_manual_fallback(client, monkeypatch):
    from backend.engine import retailer
    url = "retailer.example/products/pen?utm_source=" + "a" * 16000
    items = ["linc-pentonic-black-pen", {"url": url}]
    monkeypatch.setattr(retailer, "read_page", lambda url: ("<h1>Disposable pen</h1>", url))
    assert client.post("/api/compare", json={"items": items}).status_code == 200
    monkeypatch.setattr(retailer, "read_page", lambda url: ("<title>Access denied</title>", url))
    assert client.post("/api/compare", json={"items": items}).json["detail_index"] == 1
    items[1]["facts"] = {"name": "Paper pen", "material_key": "paper"}
    detail = client.post("/api/compare", json={"items": items}).json["products"][1]
    assert detail["eco"]["components"][0]["basis"] == "user supplied"

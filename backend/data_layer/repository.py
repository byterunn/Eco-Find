"""Persistent storage (SQLite) for products, scores, users, saved items and searches.

The curated JSON catalogue in backend/data is the source of truth. At start-up
it is validated and loaded into SQLite together with the computed Eco Scores,
so the API always reads products from the database. Saved products, user
preferences and search logs persist across restarts.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from ..engine.ecoscore import compute_eco_score
from .validation import validate_catalogue, ValidationError

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    brand TEXT NOT NULL,
    category TEXT NOT NULL,
    product_type TEXT NOT NULL,
    swap_group TEXT NOT NULL,
    price_inr REAL,
    mrp_inr REAL,
    availability TEXT NOT NULL,
    purchase_url TEXT NOT NULL,
    image TEXT,
    verification TEXT NOT NULL,
    verified_on TEXT NOT NULL,
    position INTEGER NOT NULL,
    record_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS product_materials (
    product_id TEXT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    part TEXT, material TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS product_certifications (
    product_id TEXT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    name TEXT, kind TEXT, scope TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS product_sources (
    product_id TEXT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    url TEXT, label TEXT, accessed TEXT
);
CREATE TABLE IF NOT EXISTS eco_scores (
    product_id TEXT PRIMARY KEY REFERENCES products(id) ON DELETE CASCADE,
    total INTEGER, grade TEXT, evidence_coverage REAL, breakdown_json TEXT, computed_at TEXT
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, created_at TEXT
);
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY REFERENCES users(id), email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS account_sessions (
    digest TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id), expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS support_tickets (
    reference TEXT PRIMARY KEY, user_id TEXT NOT NULL, issue TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Open', reply TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS saved_products (
    user_id TEXT NOT NULL,
    product_id TEXT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    saved_at TEXT,
    PRIMARY KEY (user_id, product_id)
);
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id TEXT PRIMARY KEY,
    prefs_json TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS search_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT, query TEXT, requirements_json TEXT, result_ids TEXT, created_at TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_json_catalogue(data_dir: Path = DATA_DIR) -> tuple[dict, list[dict], list[dict]]:
    """Read and lightly normalise the curated catalogue + EcoSwap baselines.

    Products live in data/products/*.json (one file per category); the meta file
    in data/catalogue.json describes how they were collected.
    """
    catalogue = json.loads((data_dir / "catalogue.json").read_text(encoding="utf-8"))
    baselines = json.loads((data_dir / "baselines.json").read_text(encoding="utf-8"))
    meta = catalogue["meta"]
    products: list[dict] = []
    product_dir = data_dir / "products"
    if product_dir.is_dir():
        for f in sorted(product_dir.glob("*.json")):
            products.extend(json.loads(f.read_text(encoding="utf-8"))["products"])
    products.extend(catalogue.get("products", []))
    for p in products:
        p.setdefault("verified_on", meta["verified_on"])
        p.setdefault("tags", [])
        p.setdefault("specs", {})
        p.setdefault("claims", [])
        p.setdefault("image_url", None)
        if not p.get("image"):
            p["image"] = f"images/illustrations/{p['swap_group']}.svg"
        p.setdefault("price_inr", None)
        p.setdefault("mrp_inr", None)
        for s in p["sources"]:
            s.setdefault("accessed", meta["verified_on"])
    return meta, products, baselines["baselines"]


class Repository:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self.connect() as con:
            con.executescript(SCHEMA)
            con.commit()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        try:
            yield con
        finally:
            con.close()

    # ---------------------------------------------------------------- seeding
    def seed(self, products: list[dict]) -> None:
        """Validate then reload the catalogue and its derived scores."""
        validate_catalogue(products)
        with self.connect() as con:
            con.executescript(
                "DELETE FROM product_materials; DELETE FROM product_certifications;"
                "DELETE FROM product_sources; DELETE FROM eco_scores;"
            )
            for pos, p in enumerate(products):
                eco = compute_eco_score(p)
                con.execute(
                    "INSERT INTO products (id,name,brand,category,product_type,swap_group,price_inr,mrp_inr,"
                    "availability,purchase_url,image,verification,verified_on,position,record_json) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                    + ",".join(f"{key}=excluded.{key}" for key in (
                        "name","brand","category","product_type","swap_group","price_inr","mrp_inr",
                        "availability","purchase_url","image","verification","verified_on","position","record_json")),
                    (p["id"], p["name"], p["brand"], p["category"], p["product_type"], p["swap_group"],
                     p.get("price_inr"), p.get("mrp_inr"), p["availability"], p["purchase_url"],
                     p.get("image"), p["verification"], p["verified_on"], pos,
                     json.dumps(p, ensure_ascii=False)),
                )
                for part, material, status in p["materials"]:
                    con.execute("INSERT INTO product_materials VALUES (?,?,?,?)",
                                (p["id"], part, material, status))
                for c in p["certifications"]:
                    con.execute("INSERT INTO product_certifications VALUES (?,?,?,?,?)",
                                (p["id"], c.get("name"), c.get("kind"), c.get("scope"), c.get("note")))
                for s in p["sources"]:
                    con.execute("INSERT INTO product_sources VALUES (?,?,?,?)",
                                (p["id"], s.get("url"), s.get("label"), s.get("accessed")))
                con.execute(
                    "INSERT INTO eco_scores VALUES (?,?,?,?,?,?)",
                    (p["id"], eco.total, eco.grade, eco.evidence_coverage,
                     json.dumps(eco.to_dict(), ensure_ascii=False), now()),
                )
            placeholders = ",".join("?" for _ in products)
            con.execute(f"DELETE FROM products WHERE id NOT IN ({placeholders})", [p["id"] for p in products])
            con.commit()

    # --------------------------------------------------------------- products
    def all_products(self) -> list[dict]:
        with self.connect() as con:
            rows = con.execute("SELECT record_json FROM products ORDER BY position").fetchall()
        return [json.loads(r["record_json"]) for r in rows]

    def product(self, product_id: str) -> dict | None:
        with self.connect() as con:
            row = con.execute("SELECT record_json FROM products WHERE id = ?", (product_id,)).fetchone()
        return json.loads(row["record_json"]) if row else None

    def eco_score(self, product_id: str) -> dict | None:
        with self.connect() as con:
            row = con.execute("SELECT * FROM eco_scores WHERE product_id = ?", (product_id,)).fetchone()
        if not row:
            return None
        data = json.loads(row["breakdown_json"])
        data["computed_at"] = row["computed_at"]
        return data

    def stats(self) -> dict[str, Any]:
        with self.connect() as con:
            products = con.execute("SELECT COUNT(*) c FROM products").fetchone()["c"]
            avg = con.execute("SELECT AVG(total) a FROM eco_scores").fetchone()["a"] or 0
            brands = con.execute("SELECT COUNT(DISTINCT brand) c FROM products").fetchone()["c"]
            certs = con.execute("SELECT COUNT(*) c FROM product_certifications WHERE kind != 'claim'").fetchone()["c"]
            sources = con.execute("SELECT COUNT(DISTINCT url) c FROM product_sources").fetchone()["c"]
            in_stock = con.execute("SELECT COUNT(*) c FROM products WHERE availability = 'in_stock'").fetchone()["c"]
            searches = con.execute("SELECT COUNT(*) c FROM search_logs").fetchone()["c"]
        return {"products": products, "brands": brands, "avg_eco": round(avg, 1), "certifications": certs,
                "sources": sources, "in_stock": in_stock, "searches": searches}

    # ------------------------------------------------------------------ users
    def ensure_user(self, user_id: str | None) -> str:
        uid = user_id if user_id and 8 <= len(user_id) <= 64 and user_id.replace("-", "").isalnum() else str(uuid.uuid4())
        with self.connect() as con:
            con.execute("INSERT OR IGNORE INTO users (id, created_at) VALUES (?,?)", (uid, now()))
            con.commit()
        return uid

    def saved_ids(self, user_id: str) -> list[str]:
        with self.connect() as con:
            rows = con.execute(
                "SELECT s.product_id FROM saved_products s JOIN products p ON p.id = s.product_id "
                "WHERE s.user_id = ? ORDER BY s.saved_at DESC", (user_id,)).fetchall()
        return [r["product_id"] for r in rows]

    def save(self, user_id: str, product_id: str) -> bool:
        if not self.product(product_id):
            return False
        with self.connect() as con:
            con.execute("INSERT OR IGNORE INTO saved_products VALUES (?,?,?)", (user_id, product_id, now()))
            con.commit()
        return True

    def unsave(self, user_id: str, product_id: str) -> None:
        with self.connect() as con:
            con.execute("DELETE FROM saved_products WHERE user_id = ? AND product_id = ?", (user_id, product_id))
            con.commit()

    def preferences(self, user_id: str) -> dict:
        with self.connect() as con:
            row = con.execute("SELECT prefs_json FROM user_preferences WHERE user_id = ?", (user_id,)).fetchone()
        return json.loads(row["prefs_json"]) if row else {}

    def set_preferences(self, user_id: str, prefs: dict) -> dict:
        with self.connect() as con:
            con.execute(
                "INSERT INTO user_preferences (user_id, prefs_json, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET prefs_json=excluded.prefs_json, updated_at=excluded.updated_at",
                (user_id, json.dumps(prefs, ensure_ascii=False), now()))
            con.commit()
        return prefs

    def log_search(self, user_id: str, query: str, requirements: dict, result_ids: list[str]) -> None:
        with self.connect() as con:
            con.execute("INSERT INTO search_logs (user_id, query, requirements_json, result_ids, created_at) "
                        "VALUES (?,?,?,?,?)",
                        (user_id, query, json.dumps(requirements, ensure_ascii=False),
                         json.dumps(result_ids), now()))
            con.commit()

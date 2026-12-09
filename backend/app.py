"""EcoFind application factory.

Run:  python run.py        (serves the API + frontend on http://127.0.0.1:5000)
"""
from __future__ import annotations

import click
import os
from dataclasses import dataclass
from pathlib import Path

from flask import Flask, jsonify, send_from_directory

from .api.routes import api
from .data_layer.repository import Repository, load_json_catalogue
from .engine.ecoswap import EcoSwap
from .engine.recommender import Recommender

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


@dataclass
class Services:
    repo: Repository
    rec: Recommender
    swap: EcoSwap
    meta: dict


def create_app(db_path: str | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.json.ensure_ascii = False
    app.json.sort_keys = False
    db_path = db_path or os.environ.get("ECOFIND_DB", str(ROOT / "ecofind.db"))

    meta, products, baselines = load_json_catalogue()
    repo = Repository(db_path)
    repo.seed(products)  # validates the catalogue and raises if a record is invalid
    rec = Recommender(repo.all_products())
    app.config["SERVICES"] = Services(repo=repo, rec=rec, swap=EcoSwap(rec, baselines), meta=meta)
    app.register_blueprint(api)

    @app.cli.command("tickets")
    def ticket_queue():
        """List open issues for the customer support executive."""
        with repo.connect() as con:
            for row in con.execute("SELECT reference,issue FROM support_tickets WHERE status='Open' ORDER BY created_at"):
                click.echo(f"{row['reference']}  {row['issue']}")

    @app.cli.command("resolve-ticket")
    @click.argument("reference")
    @click.option("--reply", prompt=True)
    def resolve_ticket(reference, reply):
        """Resolve a ticket and publish the executive's reply to its owner."""
        if not reply.strip():
            raise click.ClickException("Enter a resolution")
        with repo.connect() as con:
            changed = con.execute("UPDATE support_tickets SET status='Resolved',reply=? WHERE reference=? AND status='Open'",
                                  (reply.strip(), reference)).rowcount
            if not changed:
                raise click.ClickException("Open ticket not found")
            con.commit()
        click.echo("Resolution saved.")

    @app.get("/")
    def index():
        return send_from_directory(FRONTEND, "index.html")

    @app.get("/<path:path>")
    def static_files(path: str):
        target = FRONTEND / path
        if target.is_file():
            return send_from_directory(FRONTEND, path)
        if path.startswith("api/"):
            return jsonify({"error": "Not found"}), 404
        return send_from_directory(FRONTEND, "index.html")

    @app.errorhandler(500)
    def server_error(_):
        return jsonify({"error": "Internal server error"}), 500

    return app

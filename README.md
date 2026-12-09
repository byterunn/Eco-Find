# EcoFind — AI-Powered Sustainable Product Discovery (India)

EcoFind is a working web application that helps a shopper in India find genuinely more sustainable
versions of everyday products. You describe what you need in plain language, and the app:

1. extracts your requirements (product type, category, budget, material preferences, plastic-free
   requests, intended use) with a rule-based NLP parser;
2. ranks the catalogue with a hybrid content-based recommender (TF-IDF + cosine similarity, exact
   product-type matching, budget / material / availability constraints, Eco Score, durability and
   preference match);
3. explains every recommendation, including which facts are verified and which are not;
4. offers **EcoSwap**, a like-for-like comparison between a conventional product type and a verified
   alternative — or an honest refusal when no comparable alternative exists.

It is an academic Environmental Studies (EVS) project, but it is built as a real product: a Flask
JSON API, a SQLite database, a curated catalogue of real Indian products, and a responsive
single-page frontend with no build step.

---

## 1. Quick start

```bash
# from the project root
python -m pip install -r requirements.txt
python run.py
```

Open <http://127.0.0.1:5000>.

The database (`ecofind.db`) is created and seeded from the catalogue on first start. Delete the file
to reseed from scratch.

Run the automated tests:

```bash
python -m pytest tests -q
```

Optional — re-download the product photographs the retailers publish for each product page:

```bash
python scripts/fetch_images.py --delay 2
```

Cards use local retailer photographs where available and labelled product-type illustrations elsewhere.

Requirements: Python 3.10+ (tested on 3.14), Flask, scikit-learn, numpy, pytest.

---

## 2. What is implemented

| Area | Status |
| --- | --- |
| Landing page with AI search bar, featured products, categories, recent products, how-it-works | Done |
| Natural-language discovery with filters (category, budget slider, reusable-only, minimum Eco Score, 4 sort orders) | Done |
| Requirement extraction from free text (budget, type, category, material, plastic-free, use case) | Done |
| TF-IDF + cosine-similarity hybrid ranking with a transparent weighted formula | Done |
| Product pages with Eco Score breakdown, evidence labels, specifications, sources, purchase link | Done |
| EcoSwap (baseline → alternative, comparison table, trade-offs, budget aware, refuses unrelated swaps) | Done |
| Compare 2–4 catalogue or user-entered products in the same category | Done |
| Saved products persisted in SQLite against an anonymous user id | Done |
| "Make Greener Choices" educational section | Done |
| Method page documenting the score, the weights and the data process | Done |
| Catalogue validation at start-up (URLs, sources, enums, banned claims) | Done |
| Automated tests for scoring, parsing, ranking, EcoSwap and the API | Done |
| Catalogue of 77 real products across 10 categories | Done |
| Browsing with no query (category, budget, reusability, Eco Score, sort) | Done |
| Product images | Retailer photos and labelled product-type illustrations |
| Live price refresh | Not implemented — prices are the listed price on the verification date, shown on every product |

No feature is a placeholder: every button and filter in the UI calls the API and renders real data.

---

## 3. Architecture

```
run.py                     development entry point
backend/
  app.py                   Flask application factory + services container
  api/routes.py            REST API (all JSON)
  data/
    catalogue.json         catalogue metadata (method, verification date)
    products/*.json        one file per category — the curated source of truth
    baselines.json         generic conventional product types used by EcoSwap
    learn.json             educational content
  data_layer/
    repository.py          SQLite schema, seeding, users, saved products, search log
    validation.py          strict catalogue validation
    content.py             educational content loader
  engine/
    text.py                normalisation, tokenisation, stemming, synonyms
    query_parser.py        requirement extraction (regex + lexicons)
    ecoscore.py            Eco Score lookup tables and calculation
    recommender.py         TF-IDF index, hard constraints, weighted ranking
    ecoswap.py             baseline comparison, trade-offs, verdicts
frontend/
  index.html               app shell
  css/styles.css           full design system
  js/api.js                API client + anonymous user id
  js/ui.js                 shared components (cards, badges, toasts, actions)
  js/app.js                hash router and all views
  images/                  product photographs downloaded from retailer pages
tests/                     pytest suites (engine + API)
scripts/fetch_images.py    image collection helper
```

Layering is deliberate: product data, persistence, scoring, matching and comparison live in separate
modules and none of them imports Flask. The API is the only place that knows about HTTP.

Database tables: `products`, `product_materials`, `product_certifications`, `product_sources`,
`eco_scores`, `users`, `saved_products`, `user_preferences`, `search_logs`.

---

## 4. Recommendation engine

### 4.1 Query processing

`backend/engine/text.py` lower-cases, normalises currency (`₹`, `rs`, `k`), tokenises on
alphanumerics, removes a domain stop-word list, applies light suffix stemming and expands curated
synonyms (`flask → bottle`, `tiffin → lunch box`, `jhaadu`-style Hindi words included where used).

`backend/engine/query_parser.py` extracts:

* **budget** — `under ₹800`, `below 1.5k`, `budget is ₹1500`, `between 500 and 900`;
* **product type** — longest-phrase-first matching over a trigger lexicon (so “coffee cup” beats “cup”);
* **category** — from the product type, or from category words;
* **materials** — stainless, glass, wood, bamboo, cotton, jute, clay, paper, silicone;
* **plastic-free / BPA-free** and other sustainability preferences;
* **intended use** — college, office, gym, travel, kitchen, home, baby, gifting, daily;
* **unsupported requests** — e.g. laptops, cars, air conditioners, so the app can say so.

### 4.2 Indexing and similarity

Each product becomes a field-weighted document (name ×3, product type ×3, swap group ×2, category,
brand, materials, description, tags ×2, specifications). A scikit-learn `TfidfVectorizer` with
unigrams + bigrams and sublinear TF builds the matrix; a query is transformed the same way and
compared with cosine similarity.

### 4.3 Hard constraints (applied before scoring)

Budget, category, material, reusable-only, minimum Eco Score, plastic-free and availability. Every
exclusion is counted and reported, so a short list is explained rather than padded. If a request is
unsupported or nothing qualifies, the API returns an empty list plus a message — never unrelated
products.

### 4.4 Ranking formula

```
score = 0.45 · relevance
      + 0.25 · EcoScore / 100
      + 0.10 · budget_fit
      + 0.10 · durability
      + 0.10 · preference_match
```

```python
relevance (product type understood) = 0.62·type_match + 0.24·cos_norm + 0.14·category_match
relevance (only a category)         = 0.55·category_match + 0.45·cos_norm
relevance (free text only)          = 0.85·cos_norm + 0.15·category_match   # requires cosine ≥ 0.20
cos_norm = min(1, cosine / 0.35)
```

`budget_fit` is 1 inside the stated budget, 0.5 when no budget is given. `durability` is the
durability component of the Eco Score ÷ 10. `preference_match` is the share of satisfied material,
plastic-free, refill, compostable, recycled and use-case preferences. Availability applies a small
multiplier (sold-out products rank lower but are not hidden).

Every card carries its `breakdown`, its `why` reasons and a `pipeline` trace of the stages above.

The app works entirely offline from third-party AI services. No LLM API is used, and none is needed.

---

## 5. Eco Score (0–100)

```
material          25   primary material
reusability       20   how many times / how long it is used
end_of_life       20   what can realistically happen to it after use
packaging         15   what it ships in
durability        10   stated warranty / service life (36m→10, 24m→9, 12m→8, 6m→6, 1m→3)
certifications    10   third-party product certification only (6 each), BEE energy label 5,
                       company-level / quality-management certificates 2, unverifiable claims 0
```

Rules:

* **Score coverage.** The total is earned points divided by assessable points, scaled to 100.
  Durability uses a documented warranty or a labelled estimate from serviceable design.
  Link comparisons calculate both totals from the same assessable criteria.
* **Inferred is labelled.** Points that follow from a documented material property (e.g. stainless
  steel has a high-value scrap-recycling stream) are marked `inferred`, not `verified`.
* **Plastic costs points.** A known plastic component deducts 4 material points.
* **Claims do not score.** “FDA-approved”, “100% natural” or “Ecocert-compliant ingredients” with no
  named standard are stored as claims and earn zero certification points.
* The grade bands are A+ ≥80, A ≥70, B ≥58, C ≥45, D ≥30, E below 30.

The full lookup tables are served at `/api/meta` and rendered on the **How scores work** page.

> The Eco Score is a project-defined comparative indicator. It is **not** a certified environmental
> impact assessment and **not** a life-cycle assessment.

---

## 6. EcoSwap

`backend/engine/ecoswap.py` compares a conventional baseline (generic product type: PET bottle,
plastic straw, cling film, disposable pad, single-use bag, induction fan, incandescent bulb, virgin
paper notebook, painted pencil, conventional t-shirt, and so on) with catalogue products that:

1. belong to the **same swap group** (same job),
2. have a **strictly higher** Eco Score,
3. fit the **budget** when one is given.

It returns a row-by-row comparison (price, material, reusability, recyclability, packaging,
durability, certifications, Eco Score), the deltas, a written verdict and honest trade-offs. If no
alternative qualifies it returns a message — for example when the budget excludes every option.

Buying from a baseline is impossible by design: baselines have no brand, no price and no link. The
price side of the comparison uses a *typical* price for the conventional item, and the UI says so.

Product-to-product comparisons are also supported from each product page, and product-to-product
comparison across different swap groups is rejected with an explanation.

---

## 7. Product data: how it was collected

* **77 records, 10 categories**: drinkware, kitchen & dining, food storage, personal care, household
  cleaning, energy-efficient home, stationery, bags, clothing, composting.
* Each record was compiled by reading the retailer's own product page or its own product listing
  (official brand stores, Amazon India, Brown Living, Daily Dump, and similar) through a web research
  tool on **2026-12-04**. Name, brand, listed price, variant and purchase URL come from that page.
* `sources` on every product lists the pages read; `verification` is `page` (the product page itself
  was read) or `listing` (name, price, URL and image came from the brand's own listing page).
* Recorded fields are labelled: `verified` (the page states it), `inferred` (follows from the stated
  material and documented public recycling routes), `unknown` (the page does not say).
* Certifications are only recorded when a named standard appears on the page. Claims are stored as
  claims.
* No ratings, reviews, prices or certifications are invented. Where a price was not visible, the field
  is `null` and the UI says “Price not listed”.

### Refreshing the catalogue

1. Edit or add a file in `backend/data/products/` (one JSON object per product).
2. Restart the app. `Repository.seed()` validates the whole catalogue and refuses to start if any
   record is invalid (bad category, non-https link, homepage instead of product URL, missing source,
   price above MRP, banned absolute claim, unknown attribute value, duplicate id).
3. Optionally run `python scripts/fetch_images.py --delay 2` to fetch each product's own image.

---

## 8. API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Liveness + catalogue size |
| GET | `/api/meta` | Categories, stats, materials, weights, Eco Score tables |
| GET | `/api/products?category=&sort=&limit=` | Browse (sort: featured, eco, price_asc, price_desc, recent) |
| GET | `/api/products/<id>` | Full product, Eco Score breakdown, alternatives |
| POST | `/api/search` | `{query, filters}` → requirements, ranked results, pipeline, message |
| GET | `/api/ecoswap` | EcoSwap scenarios |
| GET | `/api/ecoswap/<baseline_id>?budget=` | Baseline vs best alternative |
| GET | `/api/products/<id>/swap` | Baseline this product replaces + better alternatives |
| POST | `/api/compare` | `{items: [...]}` — 2–4 catalogue IDs or outside product records in the same category |
| GET/POST/DELETE | `/api/saved` | Saved products (anonymous `X-User-Id`) |
| GET/PUT | `/api/preferences` | Stored filter preferences |
| GET | `/api/learn` | Educational content |

Errors are `{"error": "..."}` with a 4xx status.

---

## 9. Testing

`python -m pytest tests -q` — 31 tests covering:

* catalogue validity, size, category spread, baseline/group integrity;
* Eco Score bounds, component summing, unknown handling, plastic penalty, steel vs PET;
* query parsing (budget forms, product type, plastic-free, use case, capacity-not-price);
* ranking (budget respected, type respected, no padding for nonsense queries, explained plastic filter,
  category-only and catalogue-wide browsing);
* EcoSwap (higher score, same group, budget refusal, cross-type rejection);
* API behaviour (search, detail, 404s, comparison guards, per-user saved persistence, learn content).

Manual checks used while building: the ten scenarios in the project brief (water bottle under ₹800,
kitchen under ₹1500, plastic-free personal care, shopping bags, stationery, lighting, a vague query, an
unavailable category, multiple filters together, EcoSwap with a real alternative) and every purchase
link was opened during data collection.

---

## 10. Known limitations

* **Prices and availability are a snapshot.** Retail pages change constantly; the verification date is
  displayed on every product. There is no live price scraper.
* **Certifications are only as good as the seller's statement.** Where a page says “ISO certified”
  without a number or scope, it is scored as a company-level certificate and labelled as such.
* **Environmental attributes are partly inferred.** Material class, reusability, end-of-life route and
  packaging class are not printed on most Indian product pages, so they are inferred from the stated
  material and labelled `inferred`.
* **Photographs are incomplete.** Images come only from the retailer's own page; blocked pages leave a
  labelled illustration of the product type.
* **Accounts.** Users can register and sign in to keep saved products across devices.
  Guest saves are associated with the browser's guest identifier.
* **The Eco Score is not an LCA.** It compares recorded attributes on a fixed scale. A full life-cycle
  assessment would need bill-of-materials data that Indian retailers do not publish.

---

## 11. Project brief coverage

Every requirement in the brief is addressed: genuine product data with sources and verification
dates, a real NLP + TF-IDF + cosine recommendation engine, hard constraints, a documented Eco Score
with unknown/verified/inferred handling, a functioning EcoSwap, product detail pages, comparison,
saved products, an educational section, a persistent SQLite backend, validation, tests, and a
responsive premium interface. Where something could not be verified (an image, a price, a
certification), the application says so instead of inventing it.
## Customer support

Users can raise a ticket after chatting with eeko in Customer support. Signed-in users can see their tickets in the same account. Guest tickets are available in the browser that submitted them.

A support executive with access to the EcoFind installation can list open tickets and post a resolution using the same database as the running app.

```sh
python -m flask --app backend.app tickets
python -m flask --app backend.app resolve-ticket TICKET_REFERENCE
```

The second command prompts for the reply. The user can select **Refresh tickets** to read it.

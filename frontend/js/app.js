import { mountChat } from "./eeko.js";
import { accountView } from "./account.js";
import { compareView } from "./compare.js";
// EcoFind single-page application: hash router + views.
import { api, cachedSaved, cacheSaved } from "./api.js";
import {
  $, $$, esc, money, ecoBadge, ecoBar, chips, productCard, productImage, skeletonGrid,
  toast, errorBlock, emptyBlock, bindProductActions, updateNavCounts, materialLabel, basisBadge,
  gradeClass, toggleSave, fullName,
} from "./ui.js";

const state = { meta: null };
const main = $("#main");

/* ------------------------------------------------------------------ router */
function parseHash() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [path, queryString] = raw.split("?");
  const parts = path.split("/").filter(Boolean);
  const params = new URLSearchParams(queryString || "");
  return { parts, params, route: parts[0] || "home" };
}

async function router() {
  const { parts, params, route } = parseHash();
  window.scrollTo(0, 0);
  $$(".nav a").forEach((a) => a.classList.toggle("active", a.dataset.nav === route));
  document.body.dataset.route = route;
  try {
    if (route === "home") await homeView();
    else if (route === "discover") await discoverView(params);
    else if (route === "product") await productView(parts[1]);
    else if (route === "ecoswap") await ecoswapView(parts[1], params);
    else if (route === "compare") await compareView(params.get("product"));
    else if (route === "account") await accountView(parts[1]);
    else if (route === "saved") await savedView();
    else if (route === "learn") await learnView();
    else if (route === "method") await methodView();
    else main.innerHTML = `<div class="wrap section">${emptyBlock("Page not found", "That link does not point to a page in EcoFind.", '<a class="btn" href="#/">Back to home</a>')}</div>`;
  } catch (err) {
    console.error(err);
    main.innerHTML = `<div class="wrap section">${errorBlock(err.message || "Could not load this page", true)}</div>`;
    const retry = $("[data-retry]", main);
    if (retry) retry.addEventListener("click", router);
  }
}

/* -------------------------------------------------------------------- home */
async function homeView() {
  main.innerHTML = `
  <section class="hero">
    <div class="wrap hero-inner">
      <div class="hero-copy">
        <p class="eyebrow">Sustainable product discovery · India</p>
        <h1>Find the greener version of the thing you were going to buy anyway.</h1>
        <p class="lede">Tell us what you use, what matters to you, and how much you want to spend. See which products fit and why.</p>
        <form class="hero-search" id="hero-search" role="search">
          <label class="sr" for="hero-q">Describe what you need</label>
          <input id="hero-q" name="q" type="search" autocomplete="off"
            placeholder="e.g. reusable water bottle under ₹800 that doesn't contain plastic" required>
          <button class="btn" type="submit">Get recommendations</button>
        </form>
        <div class="hero-examples">
          <span class="muted small">Try:</span>
          ${["bamboo toothbrush for the family", "plastic-free kitchen tools under ₹600", "energy saving ceiling fan", "recycled paper notebook for college"]
            .map((t) => `<button class="example" data-q="${esc(t)}">${esc(t)}</button>`).join("")}
        </div>
      </div>
    </div>
  </section>
  <section class="section">
    <div class="wrap banner">
      <div>
        <p class="eyebrow">EcoSwap</p>
        <h2>What could replace your everyday disposable?</h2>
        <p class="muted">Pick a disposable item and EcoSwap finds a verified alternative that does the same job, scores higher and respects your budget — or tells you that no such alternative exists.</p>
      </div>
      <a class="btn" href="#/ecoswap">Open EcoSwap</a>
    </div>
  </section>`;

  const form = $("#hero-search");
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const q = new FormData(form).get("q").toString().trim();
    location.hash = q ? `#/discover?q=${encodeURIComponent(q)}` : "#/discover";
  });
  $$(".example", main).forEach((b) => b.addEventListener("click", () => {
    location.hash = `#/discover?q=${encodeURIComponent(b.dataset.q)}`;
  }));
}

/* ---------------------------------------------------------------- discover */
const SORTS = { relevance: "Relevance", eco: "Eco Score", price_asc: "Price: low to high", price_desc: "Price: high to low" };

async function discoverView(params) {
  const meta = state.meta || (state.meta = await api.meta());
  const query = params.get("q") || "";
  const filters = {
    category: params.get("category") || "",
    max_price: params.get("max_price") || "",
    min_eco: params.get("min_eco") || "",
    reusable_only: params.get("reusable_only") === "1",
    sort: params.get("sort") || "relevance",
  };

  main.innerHTML = `
  <section class="section discover">
    <div class="wrap">
      <p class="eyebrow">AI product discovery</p>
      <h1>Tell EcoFind what you need</h1>
      <form id="nl-search" class="nl-search" role="search">
        <label class="sr" for="nl-q">Describe what you need</label>
        <input id="nl-q" type="search" name="q" value="${esc(query)}" autocomplete="off"
          placeholder="e.g. eco-friendly kitchen products for a small apartment, budget ₹1500">
        <button class="btn" type="submit">Recommend products</button>
      </form>

      <div class="discover-layout">
        <aside class="filters" aria-label="Filters">
          <h2 class="filters-title">Refine</h2>
          <label class="field"><span>Category</span>
            <select name="category" id="f-category">
              <option value="">All categories</option>
              ${meta.categories.filter((c) => c.count).map((c) => `<option value="${esc(c.key)}" ${filters.category === c.key ? "selected" : ""}>${esc(c.label)} (${c.count})</option>`).join("")}
            </select>
          </label>
          <div class="field">
            <span>Budget <output id="budget-out">${filters.max_price ? money(Number(filters.max_price)) : "No limit"}</output></span>
            <input type="range" id="f-budget" min="0" max="8000" step="50" value="${filters.max_price || 0}">
            <p class="tiny muted">Clear the slider (0) to ignore budget.</p>
          </div>
          <div class="field">
            <span>Minimum Eco Score <output id="eco-out">${filters.min_eco || 0}</output></span>
            <input type="range" id="f-eco" min="0" max="80" step="5" value="${filters.min_eco || 0}">
          </div>
          <label class="check"><input type="checkbox" id="f-reusable" ${filters.reusable_only ? "checked" : ""}> Reusable products only</label>
          <label class="field"><span>Sort by</span>
            <select id="f-sort">
              ${Object.entries(SORTS).map(([k, label]) => `<option value="${k}" ${filters.sort === k ? "selected" : ""}>${label}</option>`).join("")}
            </select>
          </label>
          <button class="btn ghost wide" id="clear-filters">Reset filters</button>
        </aside>

        <div class="results-col">
          <div id="requirements" class="requirements"></div>
          <div id="results" aria-live="polite">${skeletonGrid()}</div>
        </div>
      </div>
    </div>
  </section>`;

  const runSearch = async () => {
    const results = $("#results");
    results.innerHTML = skeletonGrid(4);
    try {
      const data = await api.search(query, filters);
      renderResults(data, filters);
    } catch (err) {
      results.innerHTML = errorBlock(err.message);
    }
  };

  const apply = () => {
    const p = new URLSearchParams();
    if (query) p.set("q", query);
    if (filters.category) p.set("category", filters.category);
    if (Number(filters.max_price) > 0) p.set("max_price", filters.max_price);
    if (Number(filters.min_eco) > 0) p.set("min_eco", filters.min_eco);
    if (filters.reusable_only) p.set("reusable_only", "1");
    if (filters.sort !== "relevance") p.set("sort", filters.sort);
    location.hash = "#/discover?" + p.toString();
  };

  $("#nl-search").addEventListener("submit", (e) => {
    e.preventDefault();
    const value = $("#nl-q").value.trim();
    if (!value) { toast("Describe what you are looking for"); return; }
    const p = new URLSearchParams(location.hash.split("?")[1] || "");
    p.delete("material");
    p.set("q", value);
    location.hash = "#/discover?" + p.toString();
  });
  $("#f-category").addEventListener("change", (e) => { filters.category = e.target.value; apply(); });
  $("#f-sort").addEventListener("change", (e) => { filters.sort = e.target.value; apply(); });
  $("#f-reusable").addEventListener("change", (e) => { filters.reusable_only = e.target.checked; apply(); });
  $("#f-budget").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    $("#budget-out").textContent = v > 0 ? money(v) : "No limit";
  });
  $("#f-budget").addEventListener("change", (e) => { filters.max_price = Number(e.target.value) > 0 ? e.target.value : ""; apply(); });
  $("#f-eco").addEventListener("input", (e) => { $("#eco-out").textContent = e.target.value; });
  $("#f-eco").addEventListener("change", (e) => { filters.min_eco = Number(e.target.value) > 0 ? e.target.value : ""; apply(); });
  $("#clear-filters").addEventListener("click", () => { location.hash = query ? `#/discover?q=${encodeURIComponent(query)}` : "#/discover"; });

  if (!query && !filters.category && !Number(filters.max_price) && !Number(filters.min_eco) && !filters.reusable_only && filters.sort === "relevance") {
    $("#results").innerHTML = emptyBlock(
      "Describe what you need, or pick a category",
      "EcoFind works best with a sentence: type, budget, material preference and what you will use it for.",
      `<div class="quick-links">${["reusable water bottle under ₹800", "sustainable kitchen products under ₹1500", "plastic-free personal care", "reusable shopping bags", "sustainable stationery", "energy efficient lighting"]
        .map((q) => `<a class="chip link" href="#/discover?q=${encodeURIComponent(q)}">${esc(q)}</a>`).join("")}</div>`
    );
    $("#requirements").innerHTML = "";
    return;
  }
  await runSearch();
}

function renderResults(data, filters) {
  const req = data.requirements;

  const summary = (req.summary || []).filter(Boolean);
  $("#requirements").innerHTML = `
    <div class="req-head">
      ${summary.length ? `<span class="muted small">Understood:</span> ${chips(summary)}` : `<span class="muted small">No explicit constraints were found in that sentence, so EcoFind matched on meaning.</span>`}
    </div>
    ${data.note ? `<p class="small muted note-line">${esc(data.note)}</p>` : ""}
    ${data.swaps && data.swaps.length ? `
      <div class="swap-banner">
        <div>
          <span class="eyebrow">EcoSwap available</span>
          <p><strong>${esc(data.swaps[0].baseline.name)}</strong> → <strong>${esc(fullName(data.swaps[0].alternative))}</strong> (${data.swaps[0].eco_gain > 0 ? "+" : ""}${data.swaps[0].eco_gain} Eco Score points)</p>
        </div>
        <a class="btn ghost" href="#/ecoswap?${esc(new URLSearchParams({q:req.query, ...(filters.max_price ? {max_price:filters.max_price} : {})}))}">See the comparison</a>
      </div>` : ""}`;

  if (!data.results.length) {
    $("#results").innerHTML = emptyBlock(
      "Nothing matched",
      data.message || "Try a broader description, or remove a filter.",
      `<a class="btn ghost" href="#/discover">Reset the search</a>`
    );
    return;
  }
  $("#results").innerHTML = `
    <p class="result-count">${data.results.length} of ${data.total} matching products, ranked by ${SORTS[filters.sort] || "relevance"}.</p>
    <div class="grid products">${data.results.map((p) => productCard(p, { why: true })).join("")}</div>`;
}

/* ----------------------------------------------------------------- product */
async function productView(id) {
  if (!id) { location.hash = "#/discover"; return; }
  const p = await api.product(id);
  const eco = p.eco;
  const saved = cachedSaved().has(p.id);
  const packaged = p.packaging || {};
  const certs = p.certifications || [];

  main.innerHTML = `
  <article class="product-page">
    <div class="wrap">
      <nav class="crumbs" aria-label="Breadcrumb">
        <a href="#/">Home</a><span>/</span>
        <a href="#/discover?category=${esc(p.category)}">${esc(p.category_label)}</a><span>/</span>
        <span>${esc(p.name)}</span>
      </nav>

      <div class="product-hero">
        <div class="product-media">${productImage({ ...p, category_label: p.category_label }, { zoom: true })}</div>
        <div class="product-info">
          <p class="eyebrow">${esc(p.brand)}</p>
          <h1>${esc(p.name)}</h1>
          <p class="product-type">${esc(p.product_type)}</p>
          <div class="price-row">
            <span class="price big">${money(p.price_inr)}</span>
            ${p.mrp_inr && p.price_inr && p.mrp_inr > p.price_inr ? `<s class="mrp">MRP ${money(p.mrp_inr)}</s>` : ""}
            <span class="avail avail-${esc(p.availability)}">${p.availability === "in_stock" ? "In stock" : p.availability === "sold_out" ? "Sold out" : p.availability === "partial" ? "Availability varies" : "Availability unknown"}</span>
          </div>
          ${p.price_note ? `<p class="tiny muted">${esc(p.price_note)}</p>` : ""}
          <div class="cta-row">
            <a class="btn" href="${esc(p.purchase_url)}" target="_blank" rel="noopener noreferrer">Buy at ${esc(p.retailer)} ↗</a>
            <a class="btn ghost" href="#/compare?product=${encodeURIComponent(p.id)}">Compare with another product</a>
            <button class="btn ghost save-btn ${saved ? "on" : ""}" data-save="${esc(p.id)}" aria-pressed="${saved}">
              ${saved ? "Saved" : "Save for later"}
            </button>
          </div>

          <div class="eco-summary ${gradeClass(eco.grade)}">
            <div class="eco-score-big">
              <span class="eco-total">${eco.total}</span><span class="eco-max">/100</span>
              <span class="eco-grade">Grade ${esc(eco.grade)}</span>
            </div>
            <div class="eco-summary-text">
              <p>Eco Score is a project-defined comparative indicator, not a certified life-cycle assessment.</p>
              <p class="tiny muted">${Math.round(eco.evidence_coverage * 100)}% of the score's maximum points could be assessed from verified or inferable facts.</p>
            </div>
          </div>
        </div>
      </div>

      <div class="product-body">
        <section class="panel">
          <h2>About this product</h2>
          <p>${esc(p.description)}</p>

          <h3>Materials</h3>
          <table class="data-table">
            <thead><tr><th>Part</th><th>Material</th><th>Evidence</th></tr></thead>
            <tbody>${(p.materials || []).map(([part, material, status]) => `<tr><td>${esc(part)}</td><td>${esc(material)}</td><td>${basisBadge(status)}</td></tr>`).join("")}</tbody>
          </table>

          <h3>Specifications</h3>
          <dl class="spec-list">${Object.entries(p.specs || {}).map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("") || '<p class="muted">No specifications listed by the retailer.</p>'}</dl>

          <h3>Packaging</h3>
          <p>${esc(packaged.text || "Not described by the retailer.")} ${basisBadge(packaged.status === "verified" ? "verified" : "unknown")}</p>

          <h3>Certifications &amp; claims</h3>
          ${certs.length ? `<ul class="cert-list">${certs.map((c) => `<li><strong>${esc(c.name)}</strong> ${basisBadge(c.kind === "claim" ? "unknown" : "verified")}<span class="muted small">${esc(c.note || "")}</span></li>`).join("")}</ul>`
            : `<p class="muted">The retailer states no third-party environmental certification for this product.</p>`}
          ${(p.claims || []).length ? `<p class="small muted">Seller wording: ${(p.claims || []).map(esc).join(" · ")}</p>` : ""}

          <h3>Verification</h3>
          <p class="small">Facts checked on <strong>${esc(p.verified_on)}</strong> from ${p.sources.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.label)}</a>`).join(", ")}.
          ${p.verification === "page" ? "The product page itself was read." : "Details were read from the brand's product listing."}</p>
          <p class="tiny muted">Prices and availability change. Always confirm on the retailer's page before buying.</p>
        </section>

        <aside class="panel eco-panel">
          <h2>Eco Score breakdown</h2>
          <div class="eco-total-row">${ecoBadge(eco)}${ecoBar(eco)}</div>
          <table class="score-table">
            <tbody>
              ${eco.components.filter(c => c.basis !== "unknown").map((c) => `
                <tr class="${c.basis === "unknown" ? "unknown-row" : ""}">
                  <th>${esc(c.label)}</th>
                  <td class="score-cell"><b>${c.points}</b><span>/${c.max_points}</span></td>
                  <td class="why-cell">${esc(c.reason)} ${basisBadge(c.basis)}</td>
                </tr>`).join("")}
            </tbody>
          </table>
          ${eco.flags.length ? `<p class="tiny muted">Flags: ${eco.flags.map(esc).join(" · ")}</p>` : ""}
          <a class="text-link" href="#/method">How each point is awarded →</a>
        </aside>
      </div>

      <section class="section-inner" id="alternatives">
        <div class="section-head">
          <div><p class="eyebrow">Better alternatives</p><h2>Same job, higher Eco Score</h2></div>
        </div>
        <div id="alts">${skeletonGrid(3)}</div>
      </section>

      <section class="section-inner">
        <div class="swap-slot" id="swap-slot"></div>
      </section>
    </div>
  </article>`;

  const saveBtn = $(".save-btn", main);
  saveBtn.addEventListener("click", async () => {
    await toggleSave(p.id, saveBtn);
    saveBtn.textContent = cachedSaved().has(p.id) ? "Saved" : "Save for later";
  });

  renderAlternatives(p.alternatives || []);
  loadProductSwap(p.id);
}

function renderAlternatives(alts) {
  const holder = $("#alts");
  if (!holder) return;
  if (!alts.length) {
    holder.innerHTML = emptyHtml("No higher-scoring alternative in the catalogue yet for this product type.");
    return;
  }
  holder.innerHTML = `<div class="grid products">${alts.map((a) => productCard(a)).join("")}</div>`;
}

const emptyHtml = (text) => `<p class="notice soft">${esc(text)}</p>`;

async function loadProductSwap(id) {
  const slot = $("#swap-slot");
  if (!slot) return;
  try {
    const data = await api.productSwap(id);
    if (data.error) { slot.innerHTML = emptyHtml(data.error); return; }
    if (!data.before) {
      slot.innerHTML = `<div class="notice soft"><strong>No conventional baseline for this product type.</strong><p>${esc(data.message || "")}</p></div>`;
      return;
    }
    slot.innerHTML = comparisonHtml(data, { compact: true });
  } catch {
    slot.innerHTML = "";
  }
}

/* ---------------------------------------------------------------- ecoswap */
async function ecoswapView(baselineId, params) {
  if (!baselineId) {
    const query = params.get("q") || "";
    main.innerHTML = `
    <section class="section"><div class="wrap">
      <p class="eyebrow">EcoSwap</p><h1>What do you want to replace?</h1>
      <p class="lede">Describe the product you use and your budget for an alternative.</p>
      <form class="hero-search" id="swap-search">
        <label class="sr" for="swap-query">Product to replace</label>
        <input type="search" id="swap-query" name="q" placeholder="e.g. plastic pen or garbage bags" maxlength="300" required value="${esc(query)}">
        <button class="btn">Find my swap</button>
      </form><div id="swap-answer" aria-live="polite"></div>
    </div></section>`;
    $("#swap-search").onsubmit = e => {
      e.preventDefault();
      location.hash = "#/ecoswap?" + new URLSearchParams(new FormData(e.target));
    };
    if (query) {
      const output = $("#swap-answer");
      output.textContent = "Finding alternatives...";
      const data = await api.search(query, {max_price:params.get("max_price") || ""});
      const swap = data.swaps[0];
      if (swap) {
        output.innerHTML = comparisonHtml(swap.comparison);
      } else {
        const matches = data.results.filter(p => data.requirements.product_types.includes(p.swap_group));
        output.innerHTML = matches.length ? `<h2>Products for this use</h2><p>A conventional baseline is unavailable for this search.</p><div class="grid products">${matches.slice(0, 3).map(p => productCard(p, {why:true})).join("")}</div>` :
          emptyHtml("No comparable alternative meets this request. Try changing the product description or budget.");
      }
    }
    return;
  }

  const budget = params.get("budget") || "";
  const data = await api.compareBaseline(baselineId, budget);
  main.innerHTML = `
  <section class="section">
    <div class="wrap">
      <nav class="crumbs"><a href="#/ecoswap">EcoSwap</a><span>/</span><span>${esc(data.before.name)}</span></nav>
      <form class="inline-form" id="budget-form">
        <label for="swap-budget">Budget for the alternative (₹)</label>
        <input id="swap-budget" type="number" min="0" step="50" value="${esc(budget)}" placeholder="e.g. 800">
        <button class="btn" type="submit">Apply</button>
        ${budget ? `<a class="chip link" href="#/ecoswap/${esc(baselineId)}">Clear</a>` : ""}
      </form>
      <div id="comparison">${data.after ? comparisonHtml(data) : `
        <div class="notice soft"><strong>No recommendation to make</strong><p>${esc(data.message || "")}</p></div>
        <div class="before-only">${miniProduct(data.before)}</div>`}
      </div>
    </div>
  </section>`;

  $("#budget-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const v = $("#swap-budget").value.trim();
    location.hash = `#/ecoswap/${baselineId}` + (v ? `?budget=${encodeURIComponent(v)}` : "");
  });
}

function miniProduct(p) {
  return `<div class="mini-product">
    <div>${ecoBadge(p.eco)}<h3>${esc(p.name)}</h3>
      <p class="muted small">${esc(p.description || "")}</p>
      <p class="small">${esc((p.materials || []).map((m) => m[1]).join(", "))}</p>
    </div>
    <div class="small muted">${p.typical_price_inr ? `Typical price ${money(p.typical_price_inr)}` : ""}</div>
  </div>`;
}

function comparisonHtml(data, opts = {}) {
  const { before, after, rows, tradeoffs, verdict, delta } = data;
  return `
  <div class="compare-hero">
    <article class="compare-side before">
      <p class="eyebrow">Conventional</p>
      <h2>${esc(fullName(before))}</h2>
      <p class="muted small">${esc(before.description || "")}</p>
      <div class="compare-eco">${ecoBadge(before.eco)}</div>
      <p class="small">${before.typical_price_inr ? `Typical price ${money(before.typical_price_inr)}` : "No typical price recorded"}</p>
      <p class="tiny muted">Generic product type — no brand, no purchase link.</p>
    </article>

    <div class="compare-mid" aria-hidden="true">
      <span class="swap-arrow">→</span>
      <span class="delta ${delta.eco > 0 ? "up" : "down"}">${delta.eco > 0 ? "+" : ""}${delta.eco}</span>
      <span class="tiny muted">Eco points</span>
    </div>

    <article class="compare-side after">
      <p class="eyebrow">Verified alternative</p>
      ${productImage(after)}
      <h2>${esc(fullName(after))}</h2>
      <div class="compare-eco">${ecoBadge(after.eco)}</div>
      <p class="small">${money(after.price_inr)} ${after.availability === "sold_out" ? "· sold out" : ""}</p>
      <a class="btn" href="${esc(after.purchase_url)}" target="_blank" rel="noopener noreferrer">Buy at retailer ↗</a>
      <a class="text-link" href="#/product/${esc(after.id)}">Full product page →</a>
    </article>
  </div>

  <div class="panel">
    <h2>Side by side</h2>
    <table class="compare-table">
      <thead><tr><th scope="col">Attribute</th><th scope="col">Conventional</th><th scope="col">Alternative</th></tr></thead>
      <tbody>${rows.map((r) => `<tr class="${r.better === "after" ? "better-after" : r.better === "before" ? "better-before" : ""}">
        <th scope="row">${esc(r.label)}</th>
        <td>${esc(r.before)} ${r.before_note ? `<span class="muted tiny">(${esc(r.before_note)})</span>` : ""}</td>
        <td>${esc(r.after)} ${r.after_note ? `<span class="muted tiny">(${esc(r.after_note)})</span>` : ""}</td>
      </tr>`).join("")}</tbody>
    </table>
    <p class="small muted">These scores use criteria supported for both products, covering ${Math.round(after.eco.evidence_coverage * 100)}% of the full scoring weight. “Inferred” means the point follows from a documented material property rather than a seller statement.</p>
  </div>

  <div class="panel">
    <h2>Why this alternative</h2>
    <p>${esc(verdict)}</p>
    <h3>Trade-offs you should know</h3>
    <ul class="tradeoffs">${(tradeoffs || []).map((t) => `<li>${esc(t)}</li>`).join("") || "<li>No material trade-offs recorded for this type.</li>"}</ul>
  </div>

  ${!opts.compact && data.alternatives && data.alternatives.length ? `
  <div class="section-inner">
    <div class="section-head"><div><p class="eyebrow">Other options</p><h2>More verified alternatives</h2></div></div>
    <div class="grid products">${data.alternatives.map((p) => productCard(p)).join("")}</div>
  </div>` : ""}`;
}

/* ------------------------------------------------------------------ saved */
async function savedView() {
  const { products } = await api.saved();
  cacheSaved(products.map((p) => p.id));
  main.innerHTML = `
  <section class="section">
    <div class="wrap">
      <p class="eyebrow">Saved</p>
      <h1>Your shortlist</h1>
      <p class="lede narrow">Sign in to access your saved products across devices. Guest saves stay with this browser.</p>
      ${products.length
        ? `<div class="grid products">${products.map((p) => productCard(p)).join("")}</div>`
        : emptyBlock("Nothing saved yet", "Use the bookmark button on any product card to keep it here.",
            '<a class="btn" href="#/discover">Find something</a>')}
    </div>
  </section>`;
}

/* ------------------------------------------------------------------ learn */
async function learnView() {
  const data = await api.learn();
  if (document.body.dataset.route !== "learn") return;
  main.innerHTML = `
  <section class="section">
    <div class="wrap">
      <p class="eyebrow">Make greener choices</p>
      <h1>${esc(data.title)}</h1>
      <p class="lede narrow">${esc(data.intro)}</p>
      <div id="green-chat"></div>
      <div class="learn-grid">
        <nav class="learn-nav" aria-label="Sections">
          ${data.sections.map((s, i) => `<a href="#/learn" data-jump="${esc(s.id)}">${i + 1}. ${esc(s.title)}</a>`).join("")}
        </nav>
        <div class="learn-body">
          ${data.sections.map((s) => `
            <article class="learn-section" id="learn-${esc(s.id)}">
              <h2>${esc(s.title)}</h2>
              <p class="muted">${esc(s.summary)}</p>
              <dl class="learn-points">
                ${s.points.map((p) => `<div><dt>${esc(p.label)}</dt><dd>${esc(p.text)}</dd></div>`).join("")}
              </dl>
            </article>`).join("")}
        </div>
      </div>
    </div>
  </section>`;
  mountChat($("#green-chat"), "green");
  $$("[data-jump]", main).forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    document.getElementById("learn-" + a.dataset.jump)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
}

/* ----------------------------------------------------------------- method */
async function methodView() {
  const meta = state.meta || (state.meta = await api.meta());
  const w = meta.weights;
  const rules = meta.eco_rules;
  const fmt = (obj) => Object.entries(obj).map(([k, v]) => `<li><span>${esc(k.replace(/_/g, " "))}</span><b>${v.points != null ? v.points : v}</b><em>${esc(v.why || "")}</em></li>`).join("");
  main.innerHTML = `
  <section class="section">
    <div class="wrap method">
      <p class="eyebrow">Method</p>
      <h1>How EcoFind calculates what it shows</h1>
      <p class="lede narrow">Two independent calculations run behind every page: an Eco Score built from recorded product facts, and a recommendation score built from your query. Neither uses an external AI service.</p>

      <div class="panel">
        <h2>1. Eco Score formula</h2>
        <p>Eco Score = 100 &times; earned points &divide; assessable points. The weights are material (25), reuse (20), disposal (20), packaging (15), durability (10) and certifications (10). Coverage shows the share of those 100 possible points supported by evidence.</p>
        <p>Durability uses a documented service life or warranty where available. Otherwise, design features such as a replaceable refill support a labelled estimate. Unsupported criteria are excluded from the calculation.</p>
        <p class="small muted">This is a comparative indicator for this project. It is not a certified environmental impact assessment and it is not a life-cycle assessment.</p>
      </div>

      <div class="panel">
        <h2>2. Recommendation score</h2>
        <p>Final score = ${Object.entries(w).map(([k, v]) => `${Math.round(v * 100)}% ${k}`).join(" + ")}.</p>
        <ul class="plain-list">
          <li><strong>Relevance</strong> blends exact product-type match, category match and TF-IDF cosine similarity between your sentence and the product document.</li>
          <li><strong>Eco Score</strong> is normalised to 0–1.</li>
          <li><strong>Budget fit</strong> rewards products inside your stated budget; it is neutral when no budget is given.</li>
          <li><strong>Durability</strong> comes from the durability component of the Eco Score.</li>
          <li><strong>Preference match</strong> counts material, plastic-free, refill, compostable and use-case preferences that the record satisfies.</li>
        </ul>
        <p class="small muted">Budget, category, material, plastic-free and minimum-Eco-Score limits are hard filters applied <em>before</em> scoring. If they remove everything, EcoFind returns an empty list and explains why.</p>
      </div>

      <div class="panel">
        <h2>3. Eco Score lookup tables</h2>
        <details><summary>Material (max 25)</summary><ul class="rule-list">${fmt(rules.material)}</ul></details>
        <details><summary>Reusability (max 20)</summary><ul class="rule-list">${fmt(rules.reusability)}</ul></details>
        <details><summary>Recyclability &amp; disposal (max 20)</summary><ul class="rule-list">${fmt(rules.end_of_life)}</ul></details>
        <details><summary>Packaging (max 15)</summary><ul class="rule-list">${fmt(rules.packaging)}</ul></details>
        <details><summary>Certifications (max 10)</summary><ul class="rule-list">${fmt(rules.certifications)}</ul></details>
      </div>

      <div class="panel">
        <h2>4. How product data is collected</h2>
        <ul class="plain-list">
          <li>Each record was compiled by reading the retailer's own product page on the date shown on the product. Name, brand, listed price, variant and purchase URL come from that page.</li>
          <li>Environmental attributes are recorded per field as <em>verified</em> (the page states it), <em>inferred</em> (follows from the stated material and documented public recycling routes) or <em>unknown</em> (the page does not say).</li>
          <li>Certifications are recorded only when a named standard appears on the page. A claim without a standard is stored as a claim and scores zero.</li>
          <li>Prices, availability and images change. The catalogue stores the verification date so you can see how old a record is.</li>
          <li>To refresh: edit the JSON files in <code>backend/data/products/</code> and restart. Validation rejects records with a homepage instead of a product URL, a missing source, or a banned absolute claim.</li>
        </ul>
      </div>
    </div>
  </section>`;
}

/* -------------------------------------------------------------------- boot */
function setupShell() {
  const toggle = $(".nav-toggle");
  const nav = $("#nav");
  toggle.addEventListener("click", () => {
    const open = nav.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
  });
  $$("#nav a").forEach((a) => a.addEventListener("click", () => {
    nav.classList.remove("open");
    toggle.setAttribute("aria-expanded", "false");
  }));
  bindProductActions(document);
  updateNavCounts();
  window.addEventListener("saved-changed", updateNavCounts);
  window.addEventListener("compare-changed", updateNavCounts);
  document.addEventListener("saved-refresh", updateNavCounts);
  document.addEventListener("compare-refresh", updateNavCounts);
  window.addEventListener("hashchange", router);
}

(async function boot() {
  setupShell();
  try {
    const saved = await api.saved();
    cacheSaved(saved.ids);
  } catch { /* offline saved state falls back to localStorage */ }
  await router();
  $("#boot")?.remove();
})();

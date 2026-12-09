// Shared rendering helpers. Everything returns a DOM node or an HTML string that
// is escaped by default, so product text can never inject markup.
import { cachedSaved, cacheSaved, compareIds, setCompareIds, api } from "./api.js";

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

export function money(value, suffix = "") {
  if (value == null) return "Price not listed";
  return "₹" + Number(value).toLocaleString("en-IN", { maximumFractionDigits: 0 }) + suffix;
}

export function fullName(p) {
  const name = String(p.name || "");
  const brand = String(p.brand || "");
  if (!brand || name.toLowerCase().startsWith(brand.toLowerCase())) return name;
  return `${brand} ${name}`;
}

export function gradeClass(grade) {
  return "grade-" + String(grade || "E").replace("+", "p");
}

export function ecoBadge(eco, size = "") {
  return `<span class="eco-badge ${gradeClass(eco.grade)} ${size}">
    <b>${eco.total}</b><span>/100</span><em>${esc(eco.grade)}</em>
  </span>`;
}

export function ecoBar(eco) {
  return `<div class="eco-bar ${gradeClass(eco.grade)}" role="img" aria-label="Eco Score ${eco.total} out of 100, grade ${eco.grade}">
    <span style="width:${Math.max(2, eco.total)}%"></span>
  </div>`;
}

export function chips(items, cls = "") {
  return items.filter(Boolean).map((t) => `<span class="chip ${cls}">${esc(t)}</span>`).join("");
}

export function productImage(p, opts = {}) {
  const fallback = "/images/illustrations/" + encodeURIComponent(p.swap_group) + ".svg";
  const src = p.image ? "/" + p.image.replace(/^\/+/, "") : fallback;
  const illustration = src === fallback;
  return `<div class="card-media ${opts.zoom ? "zoom" : ""}">
    <img src="${esc(src)}" data-illustration="${esc(fallback)}" alt="${esc(illustration ? p.swap_group.replace(/_/g, " ") + " illustration" : p.name)}" loading="lazy" decoding="async">
    <span class="image-caption" ${illustration ? "" : "hidden"}>Product type illustration</span>
  </div>`;
}

document.addEventListener("error", event => {
  const img = event.target;
  if (!(img instanceof HTMLImageElement) || !img.dataset.illustration || img.getAttribute("src") === img.dataset.illustration) return;
  img.src = img.dataset.illustration;
  img.alt = "Product type illustration";
  img.nextElementSibling.hidden = false;
}, true);

export function productCard(p, opts = {}) {
  const saved = cachedSaved().has(p.id);
  const price = p.price_inr != null
    ? `<span class="price">${money(p.price_inr)}</span>${p.mrp_inr && p.mrp_inr > p.price_inr ? `<s class="mrp">${money(p.mrp_inr)}</s>` : ""}`
    : `<span class="price muted-price">Price not listed</span>`;
  return `<article class="product-card" data-id="${esc(p.id)}">
    <a class="card-link" href="#/product/${esc(p.id)}" aria-label="${esc(p.name)}">
      ${productImage(p)}
      <div class="card-body">
        <div class="card-top">
          <span class="brand-line">${esc(p.brand)}</span>
          ${p.availability === "sold_out" ? '<span class="tag tag-out">Sold out</span>' : ""}
        </div>
        <h3>${esc(p.name)}</h3>
        <p class="card-type">${esc(p.product_type || "")}</p>
        <div class="card-price">${price}</div>
        <div class="card-eco">
          ${ecoBadge(p.eco, "sm")}
          ${ecoBar(p.eco)}
        </div>
      </div>
    </a>
    <div class="card-actions">
      <button class="icon-btn save-btn ${saved ? "on" : ""}" data-save="${esc(p.id)}" aria-pressed="${saved}" title="${saved ? "Remove from saved" : "Save product"}">
        <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M6 3h12v18l-6-4.2L6 21z" fill="${saved ? "currentColor" : "none"}" stroke="currentColor" stroke-width="1.6"/></svg>
        <span class="sr">${saved ? "Saved" : "Save"}</span>
      </button>
      <a class="icon-btn compare-btn" href="#/compare?product=${encodeURIComponent(p.id)}" title="Compare with another product">
        <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M4 7h10M4 12h16M4 17h10" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>
        <span class="sr">Compare</span>
      </a>
    </div>
    ${opts.why && p.why && p.why.length ? `<ul class="card-why">${p.why.slice(0, 3).map((w) => `<li>${esc(w)}</li>`).join("")}</ul>` : ""}
  </article>`;
}

export function skeletonGrid(count = 6) {
  return `<div class="grid products">${Array.from({ length: count }, () => `
    <div class="product-card skeleton"><div class="card-media"></div>
    <div class="card-body"><div class="sk-line w40"></div><div class="sk-line"></div><div class="sk-line w60"></div></div></div>`).join("")}</div>`;
}

let toastTimer;
export function toast(message) {
  const node = $("#toast");
  if (!node) return;
  node.textContent = message;
  node.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove("show"), 2600);
}

export function errorBlock(message, retry) {
  return `<div class="notice error"><strong>Something went wrong</strong><p>${esc(message)}</p>
    ${retry ? `<button class="btn ghost" data-retry>Try again</button>` : ""}</div>`;
}

export function emptyBlock(title, body, cta) {
  return `<div class="notice empty"><strong>${esc(title)}</strong><p>${esc(body)}</p>${cta || ""}</div>`;
}

// ---------------------------------------------------------------- interactions
export async function toggleSave(id, button) {
  const saved = cachedSaved().has(id);
  const next = new Set(cachedSaved());
  try {
    if (saved) {
      const res = await api.unsave(id);
      cacheSaved(res.ids);
      toast("Removed from saved products");
    } else {
      const res = await api.save(id);
      cacheSaved(res.ids);
      toast("Saved for later");
    }
  } catch (err) {
    toast(err.message);
    return;
  }
  if (button) {
    button.classList.toggle("on", !saved);
    button.setAttribute("aria-pressed", String(!saved));
  }
  document.dispatchEvent(new CustomEvent("saved-refresh"));
}

export function toggleCompare(id, group, button) {
  let ids = compareIds();
  const has = ids.includes(id);
  if (has) {
    ids = ids.filter((x) => x !== id);
  } else {
    if (ids.length >= 4) {
      toast("You can compare up to 4 products");
      return;
    }
    const groups = JSON.parse(localStorage.getItem("ecofind.compare-categories") || "{}");
    const conflicts = ids.filter((x) => groups[x] && groups[x] !== group);
    if (conflicts.length) {
      toast("Comparison holds one category at a time. Clear it first.");
      return;
    }
    ids = [...ids, id];
    groups[id] = group;
    localStorage.setItem("ecofind.compare-categories", JSON.stringify(groups));
  }
  setCompareIds(ids);
  if (button) {
    button.classList.toggle("on", !has);
    button.setAttribute("aria-pressed", String(!has));
  }
  toast(has ? "Removed from comparison" : "Added to comparison");
  document.dispatchEvent(new CustomEvent("compare-refresh"));
}

export function bindProductActions(root = document) {
  root.addEventListener("click", (event) => {
    const save = event.target.closest("[data-save]");
    if (save) {
      event.preventDefault();
      toggleSave(save.dataset.save, save);
      return;
    }
    const cmp = event.target.closest("[data-compare]");
    if (cmp) {
      event.preventDefault();
      toggleCompare(cmp.dataset.compare, cmp.dataset.group, cmp);
    }
  });
}

export function updateNavCounts() {
  const saved = cachedSaved().size;
  const compare = compareIds().length;
  const savedPill = $("#saved-count");
  const comparePill = $("#compare-count");
  if (savedPill) { savedPill.textContent = saved; savedPill.hidden = !saved; }
  if (comparePill) { comparePill.textContent = compare; comparePill.hidden = !compare; }
}

export const MATERIAL_LABELS = {
  stainless_steel: "Stainless steel",
  borosilicate_glass: "Borosilicate glass",
  glass: "Glass",
  cast_iron: "Cast iron",
  terracotta: "Terracotta",
  neem_wood: "Neem wood",
  bamboo: "Bamboo",
  jute: "Jute",
  cotton: "Cotton",
  organic_cotton: "Organic cotton",
  recycled_paper: "Recycled paper",
  paper: "Paper",
  soapnut: "Soapnut",
  solid_bar: "Solid bar",
  powder_concentrate: "Powder concentrate",
  plant_based_liquid: "Plant-based liquid",
  medical_silicone: "Medical-grade silicone",
  beeswax: "Beeswax wrap",
  electronics: "Electronics",
  virgin_plastic: "Virgin plastic",
  recycled_plastic: "Recycled plastic",
  coated_aluminium: "Coated aluminium",
  unknown: "Not stated",
};

export function materialLabel(key) {
  return MATERIAL_LABELS[key] || String(key || "Not stated").replace(/_/g, " ");
}

export function basisBadge(basis) {
  const map = { verified: "Verified", inferred: "Inferred", unknown: "Not stated", typical: "Typical" };
  return `<span class="basis basis-${esc(basis)}">${esc(map[basis] || basis)}</span>`;
}

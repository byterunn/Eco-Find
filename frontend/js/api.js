// Thin fetch wrapper around the EcoFind JSON API.
const USER_KEY = "ecofind.user";
const SAVED_KEY = "ecofind.saved";

function userId() {
  let id = localStorage.getItem(USER_KEY);
  if (!id) {
    id = (crypto.randomUUID ? crypto.randomUUID() : "u-" + Math.random().toString(36).slice(2) + Date.now());
    localStorage.setItem(USER_KEY, id);
  }
  return id;
}

async function request(path, options = {}) {
  const res = await fetch("/api" + path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      "X-User-Id": userId(),
      ...(options.headers || {}),
    },
  });
  let body = null;
  try { body = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    const message = (body && body.error) || `Request failed (${res.status})`;
    const error = new Error(message);
    error.status = res.status;
    error.detailIndex = body?.detail_index;
    throw error;
  }
  return body;
}

export const api = {
  chat: (messages) => request("/eeko", {method: "POST", body: JSON.stringify({mode: "green", messages})}),
  account: () => request("/account"),
  authenticate: (action, fields = {}) => request("/account/" + action, {method:"POST", body:JSON.stringify(fields)}),
  meta: () => request("/meta"),
  featured: () => request("/featured"),
  products: (params = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null));
    return request("/products?" + qs.toString());
  },
  product: (id) => request(`/products/${encodeURIComponent(id)}`),
  productSwap: (id) => request(`/products/${encodeURIComponent(id)}/swap`),
  search: (query, filters = {}) => request("/search", { method: "POST", body: JSON.stringify({ query, filters }) }),
  scenarios: () => request("/ecoswap"),
  compareBaseline: (id, budget) => request(`/ecoswap/${encodeURIComponent(id)}${budget ? `?budget=${budget}` : ""}`),
  compare: (items) => request("/compare", { method: "POST", body: JSON.stringify({ items }) }),
  saved: () => request("/saved"),
  save: (id) => request("/saved", { method: "POST", body: JSON.stringify({ product_id: id }) }),
  unsave: (id) => request(`/saved/${encodeURIComponent(id)}`, { method: "DELETE" }),
  learn: () => request("/learn"),
  score: (id) => request(`/score/${encodeURIComponent(id)}`),
};

// Saved ids are mirrored locally so buttons render immediately; the server is the source of truth.
export function cachedSaved() {
  try { return new Set(JSON.parse(localStorage.getItem(SAVED_KEY) || "[]")); } catch { return new Set(); }
}

export function cacheSaved(ids) {
  localStorage.setItem(SAVED_KEY, JSON.stringify(ids));
  window.dispatchEvent(new CustomEvent("saved-changed", { detail: ids }));
}

export function compareIds() {
  try { return JSON.parse(localStorage.getItem("ecofind.compare") || "[]"); } catch { return []; }
}

export function setCompareIds(ids) {
  localStorage.setItem("ecofind.compare", JSON.stringify(ids.slice(0, 4)));
  window.dispatchEvent(new CustomEvent("compare-changed", { detail: ids.slice(0, 4) }));
}

export function externalProducts() {
  return JSON.parse(localStorage.getItem("ecofind.external") || "{}");
}

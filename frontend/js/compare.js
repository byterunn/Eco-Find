import {api} from "./api.js";
import {$, esc, fullName, money} from "./ui.js";

function comparison(products) {
  const shared = products[0].eco.components.filter(c =>
    products.every(p => p.eco.components.some(part => part.key === c.key && part.basis !== "unknown")));
  if (!shared.length) return "<p>No environmental criteria have enough evidence for both products to calculate a comparable score.</p>";
  const [first, second] = products;
  const difference = first.comparison_score - second.comparison_score;
  const summary = difference ? `${fullName(difference > 0 ? first : second)} leads by ${Math.abs(difference)} points.` :
    "The two products tie on the shared criteria.";
  const weight = shared.reduce((sum, c) => sum + c.max_points, 0);
  const rows = [
    ["Comparable Eco Score", p => p.comparison_score + "/100"],
    ...shared.map(({key,label}) => [label, p => {
      const c = p.eco.components.find(part => part.key === key);
      return `${c.points}/${c.max_points} · ${c.basis} · ${c.reason}`;
    }]),
    ...(products.every(p => p.price_inr != null) ? [["Listed price", p => money(p.price_inr)]] : []),
  ];
  return `<h2>${esc(summary)}</h2><p>Both scores use the same ${shared.length} criteria, covering ${weight}% of the full scoring weight. Each total is scaled to 100.</p>
    <div class="compare-scroll"><table class="compare-table"><thead><tr><th>Criterion</th>
    ${products.map(p => `<th><a href="${esc(p.purchase_url)}" target="_blank" rel="noopener noreferrer">${esc(fullName(p))}</a></th>`).join("")}</tr></thead>
    <tbody>${rows.map(([label, value]) => `<tr><th scope="row">${esc(label)}</th>${products.map(p => `<td>${esc(value(p))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

export async function compareView(id) {
  const product = id ? await api.product(id) : null;
  if (document.body.dataset.route !== "compare") return;
  const urlField = (name, label) => `<label class="field">${label}<input name="${name}" type="url" placeholder="https://..." required></label>`;
  $("#main").innerHTML = `<section class="section"><div class="wrap"><p class="eyebrow">Compare</p>
    <h1>Which product fits better?</h1>
    <form class="panel compare-links" id="compare-links">
      ${product ? `<p>Comparing with <strong>${esc(fullName(product))}</strong></p>` : urlField("first","First product link")}
      ${urlField("second",product ? "Paste the other product link" : "Second product link")}
      <button class="btn">Compare products</button>
    </form><section id="comparison-details" aria-live="polite"></section></div></section>`;
  $("#compare-links").onsubmit = async e => {
    e.preventDefault();
    const form = e.currentTarget;
    const fields = new FormData(form);
    const output = $("#comparison-details");
    form.querySelector("button").disabled = true;
    output.textContent = "Reading product details and comparing the evidence…";
    try {
      const {products} = await api.compare([id || {url:fields.get("first")}, {url:fields.get("second")}]);
      output.innerHTML = comparison(products);
    } catch (error) {
      output.textContent = error.message;
    } finally {
      form.querySelector("button").disabled = false;
    }
  };
}

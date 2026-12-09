import {api} from "./api.js";
import {$, esc, fullName, money} from "./ui.js";

export function comparison([first, second]) {
  const rows = [];
  let shared = 0;
  for (const a of first.eco.components) {
    const b = second.eco.components.find(c => c.key === a.key);
    if (!b || a.basis === "unknown" || b.basis === "unknown") continue;
    shared++;
    if (a.points === b.points) continue;
    const [winner, leading, trailing] = a.points > b.points ? [first, a, b] : [second, b, a];
    rows.push([a.label, fullName(winner), "+" + (leading.points - trailing.points),
      leading.reason + " (" + leading.basis + "). Compared with: " + trailing.reason + " (" + trailing.basis + ")."]);
  }
  const ecoDifferences = rows.length;
  if (first.price_inr != null && second.price_inr != null && first.price_inr !== second.price_inr) {
    rows.push(["Listed price", fullName(first.price_inr < second.price_inr ? first : second),
      money(Math.abs(first.price_inr - second.price_inr)) + " less", "Based on the two listed prices."]);
  }
  const names = [first, second].map(p => `<a href="${esc(p.purchase_url)}" target="_blank" rel="noopener noreferrer">${esc(fullName(p))}</a>`).join(" and ");
  return `<h2>Category advantages</h2><p>Comparing ${names}.</p><p>${!shared ? "The listings have no environmental criteria with evidence for both products." :
    !ecoDifferences ? "Neither product leads on the environmental criteria with shared evidence." :
    "Each point difference is the winning margin for that category."}</p>
    ${rows.length ? `<div class="compare-scroll"><table class="compare-table"><thead><tr><th>Category</th><th>Product ahead</th><th>Advantage</th><th>Why</th></tr></thead>
    <tbody>${rows.map(row => "<tr>" + row.map(cell => "<td>" + esc(cell) + "</td>").join("") + "</tr>").join("")}</tbody></table></div>` : ""}`;
}

export async function compareView(id) {
  const product = id ? await api.product(id) : null;
  if (document.body.dataset.route !== "compare") return;
  const urlField = label => `<label class="field">${label}<input name="url" type="text" inputmode="url" placeholder="https://..." required></label>`;
  $("#main").innerHTML = `<section class="section"><div class="wrap"><p class="eyebrow">Compare</p><h1>Which product fits better?</h1>
    <form class="panel compare-links" id="compare-links">
      <div data-slot>${product ? `<p>Comparing with <strong>${esc(fullName(product))}</strong></p>` : urlField("First product link")}</div>
      <div data-slot>${urlField(product ? "Paste the other product link" : "Second product link")}</div>
      <button class="btn">Compare products</button></form><section id="comparison-details" aria-live="polite"></section></div></section>`;
  const form = $("#compare-links");
  const slots = [...form.querySelectorAll("[data-slot]")];
  form.onsubmit = async e => {
    e.preventDefault();
    const output = $("#comparison-details");
    const button = $("button", form);
    if (button.disabled) return;
    button.disabled = true;
    output.textContent = "Reading product details and comparing the evidence…";
    const items = slots.map(slot => {
      const link = $('input[name=url]', slot);
      if (!link) return id;
      return {url: link.value.trim()};
    });
    try {
      const {products} = await api.compare(items);
      output.innerHTML = comparison(products);
    } catch (error) {
      output.textContent = error.message;
    } finally { button.disabled = false; }
  };
}

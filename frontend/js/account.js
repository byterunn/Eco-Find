import {api, cacheSaved} from "./api.js";
import {$, esc} from "./ui.js";

export async function accountView(mode) {
  const {email} = await api.account();
  if (document.body.dataset.route !== "account") return;
  const register = mode === "register";
  $("#main").innerHTML = `<section class="section"><div class="wrap account-panel panel">
    <p class="eyebrow">EcoFind account</p>
    <h1>${email ? "Your account" : register ? "Create an account" : "Sign in"}</h1>
    ${email ? `<p>Signed in as ${esc(email)}</p><a class="text-link" href="#/saved">View saved recommendations</a>` :
      "<p>Keep your saved recommendations across visits.</p>"}
    <form id="account-form">
      ${email ? "" : `<label class="field">Email<input name="email" type="email" autocomplete="email" maxlength="254" required></label>
      <label class="field">Password<input name="password" type="password" autocomplete="${register ? "new-password" : "current-password"}" minlength="${register ? 10 : 1}" maxlength="256" required></label>
      ${register ? "<p class='small muted'>Use at least 10 characters.</p>" : ""}`}
      <button class="btn">${email ? "Sign out" : register ? "Create account" : "Sign in"}</button>
      <p role="status"></p>
    </form>
    ${email ? "" : register ? '<a href="#/account">Already have an account? Sign in</a>' : '<a href="#/account/register">Create an account</a>'}
    </div></section>`;
  $("#account-form").onsubmit = async e => {
    e.preventDefault();
    const form = e.currentTarget;
    const button = form.querySelector("button");
    button.disabled = true;
    try {
      await api.authenticate(email ? "logout" : register ? "register" : "login", Object.fromEntries(new FormData(form)));
      cacheSaved((await api.saved()).ids);
      if (email) await accountView();
      else location.hash = "#/saved";
    } catch (error) {
      form.querySelector("[role=status]").textContent = error.message;
    } finally {
      button.disabled = false;
    }
  };
}

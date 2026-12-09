import { api } from "./api.js";
import { $, esc } from "./ui.js";

export function mountChat(root) {
  const messages = [];
  root.innerHTML = `<section class="panel eeko-chat"><h2>Ask eeko</h2>
    <p>Ask me about greener swaps, labels or how to dispose of an item.</p>
    <div class="chat-log" role="log" aria-label="Conversation with eeko"></div>
    <form class="chat-form"><label class="field">Your question
    <input name="question" maxlength="1500" required autocomplete="off"></label><button class="btn">Send</button></form>
    <p class="chat-status" role="status"></p></section>`;
  const status = $(".chat-status", root);
  const form = $(".chat-form", root);
  function append(speaker, content) {
    $(".chat-log", root).insertAdjacentHTML("beforeend", `<p class="chat-text"><strong>${speaker}</strong><br>${esc(content)}</p>`);
  }
  form.onsubmit = async event => {
    event.preventDefault();
    const question = form.question.value.trim();
    if (!question || form.querySelector("button").disabled) return;
    messages.push(question);
    append("You", question);
    form.question.value = "";
    $("button", form).disabled = true;
    status.textContent = "eeko is looking up your question…";
    try {
      const {reply} = await api.chat(messages.slice(-8));
      append("eeko", reply);
      status.textContent = "";
    } catch (error) { status.textContent = error.message; }
    finally {
      $("button", form).disabled = false;
    }
  };
}

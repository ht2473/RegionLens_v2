/* Вопросы идут тройками. Без сценариев открыта вся подборка. */
import { syncAtlasImages } from "../lib/theme.js";

class Stories extends HTMLElement {
  connectedCallback() {
    syncAtlasImages(this);
    const cards = Array.from(this.querySelectorAll(".question-grid > li"));
    const size = 3;
    if (cards.length <= size) return;
    const controls = this.querySelector(".journey__arrows");
    const toggle = controls.querySelector("[data-all]");
    const steps = controls.querySelectorAll("[data-step]");
    const pages = Math.ceil(cards.length / size);
    const requested = new URL(location.href).searchParams.get("questions");
    let current = Math.max(0, Math.min(pages - 1, Number.parseInt(requested, 10) || 0));
    let expanded = requested === "all";

    function show() {
      cards.forEach((card, i) => {
        card.hidden = !expanded && Math.floor(i / size) !== current;
      });
      steps.forEach((button) => { button.disabled = expanded; });
      toggle.setAttribute("aria-pressed", String(expanded));
      toggle.firstElementChild.hidden = expanded;
      toggle.lastElementChild.hidden = !expanded;
      const url = new URL(location.href);
      if (expanded || current) url.searchParams.set("questions", expanded ? "all" : String(current));
      else url.searchParams.delete("questions");
      if (url.href !== location.href) history.replaceState(history.state, "", url);
    }

    toggle.onclick = () => {
      expanded = !expanded;
      show();
    };
    steps.forEach((button) => {
      button.onclick = () => {
        current = (current + Number(button.dataset.step) + pages) % pages;
        show();
      };
    });
    controls.hidden = false;
    show();
  }
}

customElements.define("rl-stories", Stories);

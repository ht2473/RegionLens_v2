/* Вопросы идут тройками. Без сценариев открыта вся подборка. */
import { syncAtlasImages } from "../lib/theme.js";

class Stories extends HTMLElement {
  connectedCallback() {
    syncAtlasImages(this);
    const cards = Array.from(this.querySelectorAll(".question-grid > li"));
    this.events?.abort();
    this.events = new AbortController();
    const options = { signal: this.events.signal };
    let active = null;
    const preview = (next) => {
      if (next === active) return;
      active?.removeAttribute("data-preview");
      active?.querySelector(".story-preview").setAttribute("aria-pressed", "false");
      active = next;
      active?.setAttribute("data-preview", "");
      active?.querySelector(".story-preview").setAttribute("aria-pressed", "true");
    };
    document.addEventListener("pointerdown", (event) => {
      if (active && !active.contains(event.target)) preview(null);
    }, options);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") preview(null);
    }, options);
    window.addEventListener("blur", () => preview(null), options);
    window.addEventListener("pagehide", () => preview(null), options);
    cards.forEach((card) => {
      const button = card.querySelector(".story-preview");
      if (!button) return;
      button.hidden = false;
      button.onclick = () => preview(active === card ? null : card);
      card.onfocusout = (event) => {
        if (active === card && event.relatedTarget && !card.contains(event.relatedTarget)) preview(null);
      };
    });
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
      preview(null);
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

  disconnectedCallback() {
    this.events?.abort();
  }
}

customElements.define("rl-stories", Stories);

/* Справки загружаются по мере просмотра. К источнику переходим только по явной ссылке. */
import { setAtlasImage } from "../lib/theme.js";

class Sight extends HTMLElement {
  connectedCallback() {
    this.button = this.querySelector("[data-sight-open]");
    this.dialog = this.querySelector("dialog");
    if (!this.dialog?.showModal) return;
    this.records = JSON.parse(this.querySelector("script").textContent);
    this.cover = this.closest(".journey__cover");
    this.button.onclick = () => this.open();
    if (!this.cover) {
      this.button.hidden = false;
      return;
    }
    this.retry = this.querySelector("[data-retry]");
    this.retry.onclick = () => this.describe();
    this.dialog.onclose = () => {
      if (!this.dialog.open) this.request?.abort();
    };
    this.pin = this.cover.querySelector(".journey__pin");
    this.scene = this.cover.querySelector(".journey__scene");
    this.observer = new ResizeObserver(() => this.position());
    for (const element of [this.cover, this.pin, this.scene]) this.observer.observe(element);
    this.ready = () => this.position();
    this.scene.addEventListener("load", this.ready);
    this.scene.addEventListener("error", this.ready);
    this.position();
    this.stopHint = () => {
      clearTimeout(this.hintTimer);
      delete this.dataset.hint;
    };
    this.hint = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) {
        this.stopHint();
        return;
      }
      // Дождаться остановки при быстром перелистывании маршрута.
      this.hintTimer = setTimeout(() => {
        if (this.button.hidden || this.button.matches(":hover, :focus") || this.dialog.open) return;
        this.dataset.hint = "";
        this.hint.unobserve(this.button);
      }, 500);
    });
    this.hint.observe(this.button);
    for (const event of ["pointerenter", "focus", "animationend"]) {
      this.button.addEventListener(event, this.stopHint);
    }
  }

  disconnectedCallback() {
    this.request?.abort();
    if (this.hint) {
      this.stopHint();
      this.hint.disconnect();
      for (const event of ["pointerenter", "focus", "animationend"]) {
        this.button.removeEventListener(event, this.stopHint);
      }
    }
    this.observer?.disconnect();
    this.scene?.removeEventListener("load", this.ready);
    this.scene?.removeEventListener("error", this.ready);
  }

  static get observedAttributes() { return ["data-code"]; }

  attributeChangedCallback(name, previous, next) {
    if (!this.scene || previous === next) return;
    this.request?.abort();
    if (this.dialog.open) this.dialog.close();
    this.position();
    if (this.hint) {
      this.stopHint();
      this.hint.unobserve(this.button);
      this.hint.observe(this.button);
    }
  }

  position() {
    const record = this.records[this.dataset.code];
    this.button.hidden = !record || !this.scene.complete || !this.scene.naturalWidth;
    if (this.button.hidden) return;
    const frame = this.cover.getBoundingClientRect();
    const scene = this.scene.getBoundingClientRect();
    const pin = this.pin.getBoundingClientRect();
    // object-fit: contain; object-position: right bottom
    const scale = Math.min(scene.width / 1200, scene.height / 560);
    const [u, v] = record.anchor;
    let x = scene.right - (1200 - u) * scale;
    let y = scene.bottom - (560 - v) * scale;
    // На телефоне знак стоит рядом с объектом, не закрывая его целиком.
    if (scene.width < 600) x -= this.button.offsetWidth;
    const edge = this.button.offsetWidth / 2 + 6;
    if (x + edge > pin.left && y + edge > pin.top) {
      x = Math.max(frame.left + edge, pin.left - edge);
      y = pin.top + pin.height / 2;
    }
    this.style.left = (x - frame.left) + "px";
    this.style.top = (y - frame.top) + "px";
  }

  async describe() {
    const code = this.dataset.code;
    const record = this.records[code];
    const text = this.dialog.querySelector("p");
    const source = this.dialog.querySelector("[data-source]");
    this.request?.abort();
    if (this.retry) this.retry.hidden = true;
    if (!record.fact) {
      source.hidden = true;
      source.removeAttribute("href");
      text.textContent = this.dataset.loading;
      this.request = new AbortController();
      const { signal } = this.request;
      const url = new URL(this.dataset.endpoint, location.href);
      url.searchParams.set("place", code);
      try {
        const response = await fetch(url, { signal, redirect: "error" });
        if (!response.ok) throw new Error(response.statusText);
        const data = await response.json();
        if (signal.aborted || this.dataset.code !== code) return;
        record.fact = data.fact;
        record.url = data.url;
      } catch {
        if (signal.aborted) return;
        text.textContent = this.dataset.error;
        this.retry.hidden = false;
        return;
      }
    }
    text.textContent = record.fact;
    source.hidden = true;
    source.removeAttribute("href");
    let address;
    try {
      address = new URL(record.url);
    } catch {
      return;
    }
    if (address.protocol !== "https:" || address.username || address.password) return;
    source.href = address.href;
    source.querySelector("small").textContent = address.hostname.replace(/^www\./, "");
    source.hidden = false;
  }

  open() {
    const record = this.records[this.dataset.code];
    if (!record) return;
    this.dialog.querySelector("h2").textContent = record.title;
    this.describe();
    if (this.pin) this.dialog.querySelector("[data-region]").href = this.pin.href;
    setAtlasImage(this.dialog.querySelector("img"), this.scene?.src || this.dataset.image);
    this.button.focus({ preventScroll: true });
    this.dialog.showModal();
  }
}

customElements.define("rl-sight", Sight);

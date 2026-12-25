/* Значение поля остаётся календарным годом для адреса, таблицы и диаграммы.
   Перебор и стрелки идут только по годам с наблюдениями. */
const FRAME_DELAY = 1100;

class TimeSlider extends HTMLElement {
  connectedCallback() {
    if (this.range) return;
    this.range = this.querySelector(".time-slider__range");
    this.value = this.querySelector(".time-slider__value");
    this.button = this.querySelector("[data-time-play]");
    this.years = Array.from(this.querySelectorAll("option"), (option) => Number(option.value));
    if (!this.range || !this.years.length) return;

    this.range.addEventListener("pointerdown", () => this.stop());
    this.range.addEventListener("keydown", (event) => {
      const step = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[event.key];
      if (!step || event.altKey || event.metaKey || event.ctrlKey) return;
      event.preventDefault();
      this.stop();
      const index = this.years.indexOf(this.range.valueAsNumber);
      if (this.years[index + step]) this.choose(this.years[index + step]);
    });
    this.range.addEventListener("input", () => {
      if (!this.playingFrame) this.stop();
      const year = this.range.valueAsNumber;
      const nearest = this.years.reduce((a, b) => Math.abs(b - year) < Math.abs(a - year) ? b : a);
      this.range.value = String(nearest);
      this.value.textContent = this.range.value;
    });
    this.button.addEventListener("click", () => this.timer ? this.stop() : this.start());
    this.reflect(false);
  }

  disconnectedCallback() {
    this.stop();
  }

  reflect(playing) {
    const button = this.button;
    if (!button) return;
    button.classList.toggle("is-playing", playing);
    button.setAttribute("aria-pressed", String(playing));
    const label = playing ? button.dataset.labelStop : button.dataset.labelPlay;
    button.setAttribute("aria-label", label);
    button.title = label;
  }

  choose(year) {
    this.range.value = String(year);
    this.range.dispatchEvent(new Event("input", { bubbles: true }));
    this.range.dispatchEvent(new Event("change", { bubbles: true }));
  }

  start() {
    this.reflect(true);
    this.timer = window.setInterval(() => {
      // Не прерываем медленный ответ следующим кадром.
      if (document.querySelector("#surface[aria-busy], #surface-main[aria-busy], #surface-main.htmx-request")) return;
      const next = this.years.find((year) => year > this.range.valueAsNumber) ?? this.years[0];
      this.playingFrame = true;
      this.choose(next);
      this.playingFrame = false;
      if (next === this.years.at(-1)) this.stop();
    }, FRAME_DELAY);
  }

  stop() {
    if (!this.timer) return;
    window.clearInterval(this.timer);
    this.timer = null;
    this.reflect(false);
  }
}

function pause() {
  document.querySelectorAll("rl-time-slider").forEach((slider) => slider.stop());
}

window.addEventListener("pagehide", pause);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) pause();
});
document.addEventListener("htmx:beforeRequest", ({ detail }) => {
  if (detail.target?.id === "surface") pause();
});
document.addEventListener("htmx:afterRequest", ({ detail }) => {
  if (detail.target?.id === "surface-main" && detail.failed) pause();
});

if (!customElements.get("rl-time-slider")) {
  customElements.define("rl-time-slider", TimeSlider);
}

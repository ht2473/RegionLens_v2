/* Шкала мест в паспорте. Высоты, порядок, значения и места готовит сервер. */
class Portrait extends HTMLElement {
  connectedCallback() {
    const field = this.querySelector("select");
    if (!field) return;
    this.events = new AbortController();
    const options = { signal: this.events.signal };
    const slider = this.querySelector("input");
    const bars = this.querySelectorAll("i");
    const output = this.querySelector("output");
    const choices = new Map(Array.from(field.options, option => [option.dataset.at, option]));
    const mine = field.querySelector(`[value="${this.dataset.code}"]`);
    const remember = () => {
      const url = new URL(location.href);
      if (field.value) url.searchParams.set("peer", field.value);
      else url.searchParams.delete("peer");
      if (url.href !== location.href) history.replaceState(history.state, "", url);
    };
    const show = (choice, dragging = false) => {
      const own = choice === mine;
      const label = `${choice.text} · ${choice.dataset.result}`;
      this.querySelector(".is-peer")?.classList.remove("is-peer");
      if (!own) bars[choice.dataset.at].classList.add("is-peer");
      field.value = own ? "" : choice.value;
      slider.value = choice.dataset.at;
      slider.setAttribute("aria-valuetext", label);
      output.textContent = own ? "" : label;
      if (!dragging) remember();
    };
    // У системного ползунка отступы по краям зависят от браузера. Выбираем
    // столбец по координате внутри диаграммы, оставляя клавиатуру ползунку.
    const plot = slider.parentElement;
    const point = (event) => {
      const area = slider.getBoundingClientRect();
      const gap = Number.parseFloat(getComputedStyle(plot).columnGap);
      const ratio = (event.clientX - area.left + gap / 2) / (area.width + gap);
      const index = Math.max(0, Math.min(bars.length - 1, Math.floor(ratio * bars.length)));
      if (Number(slider.value) !== index) show(choices.get(String(index)), true);
    };
    plot.addEventListener("pointerdown", (event) => {
      if (!event.isPrimary || event.button !== 0) return;
      event.preventDefault();
      slider.focus({ preventScroll: true });
      plot.setPointerCapture(event.pointerId);
      point(event);
    }, options);
    plot.addEventListener("pointermove", (event) => {
      if (plot.hasPointerCapture(event.pointerId)) point(event);
    }, options);
    plot.addEventListener("lostpointercapture", remember, options);
    slider.addEventListener("input", () => show(choices.get(slider.value)), options);
    field.addEventListener("change", () => show(field.value ? field.selectedOptions[0] : mine), options);
    document.addEventListener("htmx:configRequest", (event) => {
      const { elt, parameters } = event.detail;
      const params = new URL(location.href).searchParams;
      if (elt.matches(".portrait-tabs a")) {
        params.set("portrait", new URL(elt.href).searchParams.get("portrait"));
        for (const [key, value] of params) parameters[key] = value;
      } else if (elt.matches(".passport-timeline__picker, .similar-block")) {
        for (const key of ["portrait", "peer"]) {
          if (params.has(key)) parameters[key] = params.get(key);
        }
      }
    }, options);
    show(choices.get(slider.defaultValue));
  }

  disconnectedCallback() {
    this.events?.abort();
  }
}

customElements.define("rl-portrait", Portrait);

/* Вторая заливка тех же контуров. У исходной карты остаются все события и ссылки. */
export class TimeLens {
  constructor(map) {
    this.map = map;
    this.button = map.querySelector("[data-lens-toggle]");
    this.panel = map.querySelector("[data-lens]");
    this.select = this.panel.querySelector("select");
    this.slider = this.panel.querySelector("input");
    this.svg = map.querySelector("[data-geo-map]");
    this.button.disabled = false;
    this.button.addEventListener("click", () => this.open(!this.active));
    this.select.addEventListener("change", () => {
      this.open(true, Number(this.select.value));
    });
    // На сенсорном экране WebKit может дать input без завершающего change.
    this.slider.addEventListener("input", () => {
      this.split();
      clearTimeout(this.pendingSplit);
      this.pendingSplit = setTimeout(() => {
        if (this.layer && this.map.isConnected) this.remember();
      }, 120);
    });
    this.slider.addEventListener("change", () => this.remember());
    const params = new URL(location.href).searchParams;
    if (params.get("lens")) {
      this.slider.value = params.get("split") || "50";
      this.open(true, Number(params.get("lens")));
    }
  }

  async open(active, year) {
    this.request?.abort();
    this.map.stop();
    this.active = active;
    this.panel.hidden = !active;
    this.button.setAttribute("aria-pressed", String(active));
    const mapLink = this.map.querySelector("#atlas-map");
    if (active) mapLink.removeAttribute("aria-current");
    else mapLink.setAttribute("aria-current", "true");
    this.reset();
    const error = this.map.querySelector("[data-lens-error]");
    error.hidden = true;
    if (!active) {
      this.remember();
      return;
    }
    const { years } = this.map.state;
    const i = years.indexOf(this.map.year);
    this.select.value = String(years.includes(year) ? year : years[i > 0 ? i - 1 : 1]);
    const url = new URL(this.map.state.framesUrl, location.href);
    url.searchParams.set("basis", this.select.value);
    this.request = new AbortController();
    const { signal } = this.request;
    this.select.disabled = true;
    this.panel.setAttribute("aria-busy", "true");
    try {
      const [response] = await Promise.all([fetch(url, { signal }), this.map.load()]);
      if (!response.ok || !this.map.frames[this.select.value]) throw new Error();
      const { scales } = await response.json();
      this.scales = scales;
      if (!scales[this.map.year]) throw new Error();
    } catch {
      if (!signal.aborted && this.map.isConnected) {
        this.open(false);
        error.hidden = false;
      }
      return;
    } finally {
      if (this.request.signal === signal) {
        this.select.disabled = false;
        this.panel.removeAttribute("aria-busy");
      }
    }
    if (signal.aborted || !this.map.isConnected) return;
    this.draw();
    this.paint();
    this.remember();
  }

  reset() {
    this.handle?.remove();
    if (!this.layer) return;
    this.layer.remove();
    this.layer = null;
    this.map.querySelector("[data-scale-year]").hidden = false;
    this.map.querySelector("[data-scale-pair]").hidden = true;
    const frame = this.map.frames[this.map.year];
    if (frame) this.map.paint(frame);
  }

  draw() {
    this.map.querySelector("[data-scale-year]").hidden = true;
    this.map.querySelector("[data-scale-pair]").hidden = false;
    this.layer = document.createElementNS(this.svg.namespaceURI, "g");
    this.layer.setAttribute("aria-hidden", "true");
    this.layer.setAttribute("class", "time-lens__layer");
    this.fills = [];
    for (const original of this.svg.querySelectorAll(":scope > g")) {
      const group = original.cloneNode(true);
      group.removeAttribute("data-map-inset-regions");
      for (const link of group.querySelectorAll("[data-region]")) {
        const shape = link.querySelector("use");
        this.fills.push([shape, this.map.index.get(link.dataset.region)]);
        shape.classList.add("time-lens__shape");
        link.replaceWith(shape);
      }
      this.layer.append(group);
    }
    this.svg.append(this.layer);
    this.handle = document.createElement("span");
    this.handle.className = "time-lens__handle";
    this.handle.textContent = "↔";
    this.handle.setAttribute("role", "slider");
    this.handle.setAttribute("aria-label", this.slider.getAttribute("aria-label"));
    this.handle.tabIndex = 0;
    this.handle.onkeydown = (event) => {
      const by = event.shiftKey ? 10 : 1;
      const value = Number(this.slider.value);
      const positions = { ArrowRight: value + by, ArrowLeft: value - by, Home: 0, End: 100 };
      if (!Object.hasOwn(positions, event.key)) return;
      event.stopPropagation();
      event.preventDefault();
      this.slider.value = positions[event.key];
      this.split();
      this.remember();
    };
    const parent = this.svg.parentElement;
    const dialog = parent.closest("dialog");
    const years = this.placeHandle(parent);
    if (dialog) dialog.querySelector("[data-viewer-period]").textContent = years;
    this.handle.onpointerdown = (event) => {
      event.stopPropagation();
      this.handle.setPointerCapture(event.pointerId);
      this.map.stop();
    };
    this.handle.onpointermove = (event) => {
      if (!this.handle.hasPointerCapture(event.pointerId)) return;
      const box = this.svg.getBoundingClientRect();
      this.slider.value = String(100 * (event.clientX - box.left) / box.width);
      this.split();
    };
    this.handle.onlostpointercapture = () => { if (this.map.isConnected && this.layer) this.remember(); };
  }

  placeHandle(parent) {
    if (!this.layer) return "";
    parent.append(this.handle);
    this.split();
    return this.select.value + " / " + this.map.year;
  }

  split() {
    if (!this.layer) return;
    this.layer.style.clipPath = `inset(0 ${100 - this.slider.value}% 0 0) view-box`;
    this.handle.setAttribute("aria-valuenow", this.slider.value);
    this.handle.style.left = this.handle.closest("dialog")
      ? `calc(50% + var(--viewer-map-width) * ${this.slider.value / 100 - 0.5})`
      : this.slider.value + "%";
  }

  paint() {
    if (!this.layer) return;
    const frame = this.map.frames[this.select.value];
    const scale = this.scales[this.map.year];
    if (!scale) {
      this.open(false);
      this.map.querySelector("[data-lens-error]").hidden = false;
      return;
    }
    const fill = (group) => group == null ? this.map.state.noData : `var(${scale.palette[group]})`;
    for (const [shape, position] of this.fills) {
      shape.setAttribute("fill", fill(scale.left[position]));
    }
    for (const [code, shapes] of this.map.shapes) {
      const group = scale.right[this.map.index.get(code)];
      for (const shape of shapes) {
        shape.querySelector("use")?.setAttribute("fill", fill(group));
        shape.dataset.class = group ?? "";
      }
    }
    this.map.paintLegend(scale.legend);
    this.panel.querySelector("[data-lens-year]").textContent = this.map.year;
    this.panel.querySelector("[data-lens-equal]").hidden = frame.year !== this.map.year;
    const [lo, hi] = [frame.year, this.map.year].sort((a, b) => a - b);
    this.panel.querySelector("[data-lens-break]").hidden = !Array.from(
      this.map.querySelectorAll(".live-map__break")
    ).some((mark) => Number(mark.dataset.year) > lo && Number(mark.dataset.year) <= hi);
    this.describe();
  }

  describe() {
    if (!this.layer) return;
    const index = this.map.index.get(this.map.hovered ?? this.map.state.home);
    const name = index === undefined ? this.map.card.dataset.countryName : this.map.state.names[index];
    const label = (year) => {
      const frame = this.map.frames[year];
      const value = index === undefined ? frame?.country : frame?.values[index];
      return year + " · " + (value ? value + " " + this.map.state.unit : "—");
    };
    this.panel.querySelector("[data-lens-values]").textContent =
      name + "   " + label(this.select.value) + "   /   " + label(this.map.year);
  }

  remember() {
    clearTimeout(this.pendingSplit);
    const url = new URL(location.href);
    if (this.active) {
      url.searchParams.set("lens", this.select.value);
      url.searchParams.set("split", this.slider.value);
    } else {
      url.searchParams.delete("lens");
      url.searchParams.delete("split");
    }
    if (url.href !== location.href) history.replaceState(history.state, "", url);
  }
}

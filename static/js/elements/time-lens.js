/* Вторая заливка тех же контуров. У исходной карты остаются все события и ссылки. */
export class TimeLens {
  constructor(map) {
    this.map = map;
    this.button = map.querySelector("[data-lens-toggle]");
    this.panel = map.querySelector("[data-lens]");
    this.exports = this.panel.querySelector("[data-lens-export]");
    this.select = this.panel.querySelector("select");
    this.slider = this.panel.querySelector("input");
    this.right = this.panel.querySelector("#lens-right");
    this.right.addEventListener("change", () => this.map.setYear(Number(this.right.value)));
    this.region = this.map.slots["region-select"];
    this.originalLabel = this.region.options[0].text;
    this.panel.querySelector("[data-lens-reset]").addEventListener("click", () => {
      this.pin("");
      this.region.focus({ preventScroll: true });
    });
    this.tip = map.querySelector("[data-lens-tip]");
    this.years = document.createElement("div");
    this.years.className = "lens-years numeric";
    this.years.hidden = true;
    map.querySelector("[data-map-overview]").before(this.years);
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
      const selected = params.get("lensRegion");
      if (map.index.has(selected)) this.selected = selected;
      this.slider.value = params.get("split") || "50";
      const left = Number(params.get("lens"));
      // У другого показателя последний год может совпасть с прежним годом слева.
      this.open(true, left === map.year ? undefined : left);
    }
  }

  async open(active, year) {
    this.request?.abort();
    this.map.stop();
    this.map.requestedYear = this.map.year;
    this.active = active;
    this.map.classList.toggle("is-lens", active);
    this.tip.hidden = !active;
    this.years.hidden = !active;
    this.right.value = this.map.year;
    this.region.options[0].text = active ? this.map.card.dataset.countryName : this.originalLabel;
    this.region.value = active ? this.selected || "" : "";
    if (!active) {
      this.selected = null;
      this.map.highlight(null);
    }
    this.panel.hidden = !active;
    if (this.exports) this.exports.hidden = true;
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
    this.right.disabled = true;
    this.panel.querySelector("[data-lens-left]").textContent = "…";
    this.panel.querySelector("[data-lens-right]").textContent = "…";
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
        this.right.disabled = false;
        this.panel.removeAttribute("aria-busy");
      }
    }
    if (signal.aborted || !this.map.isConnected) return;
    this.draw();
    this.map.highlight(this.selected || null);
    this.paint();
  }

  reset() {
    this.handle?.remove();
    if (!this.layer) return;
    this.layer.remove();
    this.years.replaceChildren();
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
    const icon = document.createElementNS(this.svg.namespaceURI, "svg");
    icon.setAttribute("aria-hidden", "true");
    const arrows = document.createElementNS(this.svg.namespaceURI, "use");
    arrows.setAttribute("href", "#icon-width");
    icon.append(arrows);
    this.handle.append(icon);
    this.handle.setAttribute("role", "slider");
    this.handle.setAttribute("aria-label", this.slider.getAttribute("aria-label"));
    this.handle.tabIndex = 0;
    this.handle.onkeydown = (event) => {
      const by = event.shiftKey ? 10 : 1;
      const value = Number(this.slider.value);
      const positions = {
        ArrowRight: value + by, ArrowUp: value + by,
        ArrowLeft: value - by, ArrowDown: value - by,
        Home: 0, End: 100,
      };
      if (!Object.hasOwn(positions, event.key)) return;
      event.stopPropagation();
      event.preventDefault();
      this.slider.value = positions[event.key];
      this.split();
      this.remember();
    };
    const parent = this.svg.parentElement;
    this.placeHandle(parent);
    this.handle.onpointerdown = (event) => {
      if (!event.isPrimary || event.button !== 0) return;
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
    return this.describe();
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
    this.right.value = this.map.year;
    this.updateExport();
    this.remember();
    this.years.replaceChildren(...[frame.year, this.map.year].map((year) => {
      const label = document.createElement("span");
      label.textContent = year;
      return label;
    }));
    this.panel.querySelector("[data-lens-equal]").hidden = frame.year !== this.map.year;
    const second = this.map.frames[this.map.year];
    this.map.reveal("missing", Boolean(frame.missing || second.missing));
    this.map.setSlotText("missing-count", [frame.missing, second.missing].join(" / "));
    this.map.shapes.forEach((shapes, code) => {
      const i = this.map.index.get(code);
      const text = this.map.state.names[i] + " · " + this.values(i);
      shapes.forEach((shape) => shape.setAttribute("aria-label", text));
    });
    this.describe();
  }

  values(index) {
    return [this.select.value, this.map.year].map((year) => {
      const frame = this.map.frames[year];
      const value = index === undefined ? frame.country : frame.values[index];
      return year + " · " + (value || "—");
    }).join(" / ") + " " + this.map.state.unit;
  }

  pin(code) {
    this.selected = code || null;
    this.updateExport();
    this.region.value = code || "";
    this.map.highlight(this.selected);
    this.map.showCard(null);
    this.remember();
  }

  updateExport() {
    if (!this.exports || !this.layer) return;
    // В выгрузку попадает закреплённый субъект, а не случайная подсветка при движении мыши.
    const years = [this.select.value, String(this.map.year)].sort();
    this.exports.hidden = years[0] === years[1];
    if (this.exports.hidden) return;
    const scope = this.selected
      ? this.map.state.names[this.map.index.get(this.selected)]
      : this.exports.dataset.all;
    this.exports.querySelector("[data-export-scope]").textContent = [scope, ...years].join(" · ");
    for (const link of this.exports.querySelectorAll("a[data-document]")) {
      const url = new URL(link.href);
      url.searchParams.set("periods", years.join(","));
      if (this.selected) url.searchParams.set("regions", this.selected);
      else url.searchParams.delete("regions");
      link.href = url.href;
    }
  }

  describe() {
    if (!this.layer) return;
    const code = this.selected || this.map.hovered;
    const index = this.map.index.get(code);
    const scale = this.scales[this.map.year];
    if (!scale) return;
    const name = index === undefined ? this.map.card.dataset.countryName : this.map.state.names[index];
    const value = (year) => {
      const frame = this.map.frames[year];
      return index === undefined ? frame.country : frame.values[index];
    };
    const left = value(this.select.value);
    const right = value(this.map.year);
    this.panel.querySelector("[data-lens-name]").textContent = name;
    this.panel.querySelector("[data-lens-left]").textContent = left || "—";
    this.panel.querySelector("[data-lens-right]").textContent = right || "—";
    this.panel.querySelector("[data-lens-break]").hidden = !scale.breakAll && !scale.breakRegions.includes(code);
    this.panel.querySelector("[data-lens-missing]").hidden = Boolean(left && right);
    this.panel.querySelector("[data-lens-reset]").hidden = !this.selected;
    const link = this.panel.querySelector("[data-lens-region]");
    link.hidden = !this.selected;
    if (this.selected) link.href = this.map.state.links[this.map.index.get(this.selected)];
    for (const [shape, position] of this.fills) {
      shape.classList.toggle("is-highlighted", position === index);
    }
    const dialog = this.svg.closest("dialog");
    if (dialog) {
      const title = this.map.slots["series-select"].selectedOptions[0].text;
      const text = title + " · " + name + "\n" + this.values(index);
      dialog.querySelector("[data-viewer-period]").textContent = text;
      return text;
    }
  }

  remember() {
    clearTimeout(this.pendingSplit);
    const url = new URL(location.href);
    if (this.active && this.selected) url.searchParams.set("lensRegion", this.selected);
    else url.searchParams.delete("lensRegion");
    if (this.active) {
      url.searchParams.set("year", this.map.year);
      url.searchParams.set("lens", this.select.value);
      url.searchParams.set("split", this.slider.value);
    } else {
      url.searchParams.delete("lens");
      url.searchParams.delete("split");
    }
    if (url.href !== location.href) history.replaceState(history.state, "", url);
  }
}

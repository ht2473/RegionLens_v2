/* Маршруты по атласу. В адресе сохраняются только явно выбранные остановки. */
import { setAtlasImage } from "../lib/theme.js";

class Journey extends HTMLElement {
  connectedCallback() {
    this.events = new AbortController();
    this.addressWrites = [];
    const options = { signal: this.events.signal };
    this.list = this.querySelector(".journey__pick select");
    this.route = this.querySelector(".journey__count select");
    this.routes = JSON.parse(this.querySelector("#itineraries").textContent);
    this.places = new Map(Array.from(this.list.options, (option) => [option.value, option]));
    this.sight = this.querySelector("rl-sight");
    this.sights = JSON.parse(this.querySelector("#sight-data")?.textContent || "{}");
    const scene = this.querySelector(".journey__scene");
    this.querySelector(".journey-next").addEventListener("click", () => {
      if (this.path.stops) this.go(this.index + 1);
    }, options);
    scene.addEventListener("load", () => {
      if (!this.pendingScene || !matchMedia("(prefers-reduced-motion: no-preference)").matches) return;
      this.pendingScene = false;
      scene.animate([{ opacity: 0.45 }, { opacity: 1 }], { duration: 200, easing: "ease-out" });
    }, options);
    this.stops = Array.from(this.querySelectorAll(".journey__stop"));
    this.route.addEventListener("change", () => this.follow(this.list.value), options);
    this.list.addEventListener("change", () => {
      if (!this.path.stops.includes(this.list.value)) this.route.value = "journey";
      this.go(this.path.stops.indexOf(this.list.value));
    }, options);
    for (const arrow of this.querySelectorAll("[data-step]")) {
      arrow.addEventListener("click", () => this.go(this.index + Number(arrow.dataset.step)), options);
    }
    this.stops.forEach((stop, i) => {
      stop.addEventListener("click", (event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        const index = this.at(this.start + i);
        if (index === this.index && !event.target.closest(".journey__medallion")) return;
        event.preventDefault();
        this.go(index === this.index ? index + 1 : index);
      }, options);
    });
    this.bindChooser(options);
    this.restore();
    window.addEventListener("pageshow", (event) => { if (event.persisted) this.restore(); }, options);
    document.addEventListener("htmx:configRequest", (event) => {
      const source = event.detail.elt;
      if (source.matches(".atlas-views a")) {
        const target = new URL(source.href).searchParams;
        for (const [key, value] of this.currentAddress().searchParams) {
          if (!["display", "lens", "split", "lensRegion"].includes(key)) event.detail.parameters[key] = value;
        }
        for (const key of ["series", "display", "lens", "year"]) {
          if (key === "year" && !source.matches("#atlas-lens")) continue;
          if (target.has(key)) event.detail.parameters[key] = target.get(key);
        }
        return;
      }
      if (!["home-picker", "pair-form"].includes(source.id)) return;
      const params = this.currentAddress().searchParams;
      const pair = event.detail.elt.id === "pair-form";
      const keys = ["route", "place", "lens", "split", "lensRegion", "questions"];
      for (const key of keys) {
        if (params.has(key)) event.detail.parameters[key] = params.get(key);
      }
      if (pair) {
        const metric = this.ownerDocument.getElementById("pair-metric");
        const year = this.ownerDocument.getElementById("pair-period");
        const latest = year.value === year.dataset.latest;
        if (metric.value !== metric.dataset.current) {
          if (latest) delete event.detail.parameters.period;
          // При смене показателя новые связанные вопросы идут в первой тройке.
          if (params.get("questions") !== "all") delete event.detail.parameters.questions;
        }
      }
    }, options);
  }

  bindChooser(options) {
    const dialog = this.querySelector(".place-dialog");
    if (!dialog?.showModal) return;
    const input = dialog.querySelector("input");
    const list = dialog.querySelector("#place-list");
    const empty = dialog.querySelector("[role=status]");
    const heading = dialog.querySelector("h2");
    const placeHeading = heading.textContent;
    const placeSearch = input.placeholder;
    const normal = (text) => text.toLocaleLowerCase().replaceAll("ё", "е")
      .replace(/[\s\p{Pd}]+/gu, " ").trim();
    let source;
    const groups = dialog.querySelector("[data-groups]");
    const catalog = dialog.querySelector("[data-catalog]");
    let section;
    const filter = () => {
      const phrase = normal(input.value);
      const terms = phrase.split(" ");
      let hits = 0;
      for (const row of list.querySelectorAll("button")) {
        row.hidden = phrase
          ? !terms.every((term) => row.dataset.search.includes(term))
          : row.dataset.group !== section;
        if (!row.hidden) hits++;
      }
      for (const label of list.querySelectorAll("h3")) {
        label.hidden = !phrase || groups.hidden || !label.nextElementSibling.querySelector("button:not([hidden])");
      }
      for (const button of groups.querySelectorAll("button")) {
        button.setAttribute("aria-pressed", String(!phrase && section === button.value));
      }
      empty.hidden = hits > 0;
      list.scrollTop = 0;
    };
    groups.addEventListener("click", (event) => {
      const tab = event.target.closest("button");
      if (!tab) return;
      section = tab.value;
      input.value = "";
      filter();
    }, options);
    const open = (field) => {
      if (field.disabled || dialog.open) return;
      source = field;
      source.focus({ preventScroll: true });
      const browsing = field === this.route || field === this.list;
      const metrics = field.id === "pair-metric";
      section = field === this.route ? "trip" : "place";
      groups.hidden = !browsing;
      catalog.hidden = !metrics;
      heading.textContent = browsing ? dialog.dataset.routeHeading : metrics ? field.getAttribute("aria-label") : placeHeading;
      input.placeholder = browsing ? dialog.dataset.routeSearch : metrics ? dialog.dataset.metricSearch : placeSearch;
      input.setAttribute("aria-label", input.placeholder);
      list.replaceChildren();
      for (const tab of groups.querySelectorAll("button")) {
        const route = tab.value !== "place";
        if (!browsing && route) continue;
        const entries = Array.from((route ? this.route : field === this.route ? this.list : field).options)
          .filter((o) => !o.disabled && (route
            ? this.routes[o.value] && !this.routes[o.value].url
            : metrics || this.places.has(o.value)));
        if (!route && !metrics) entries.sort((a, b) => a.text.localeCompare(b.text, document.documentElement.lang));
        const label = document.createElement("h3");
        label.className = "kicker";
        label.textContent = tab.textContent;
        const group = document.createElement("div");
        list.append(label, group);
        for (const option of entries) {
          const row = document.createElement("button");
          row.type = "button";
          row.value = option.value;
          row.dataset.group = tab.value;
          row.setAttribute("aria-pressed", String(option.selected));
          const name = document.createElement("span");
          name.textContent = option.text;
          row.append(name);
          let description;
          if (route) {
            const path = this.routes[option.value];
            description = [dialog.dataset.count, path.stops.length];
          } else if (metrics) {
            description = [option.dataset.unit];
          } else {
            const { caption, capital, landmark } = this.places.get(option.value).dataset;
            description = [caption, landmark, capital, this.sights?.[option.value]?.title.split(" · ").at(-1)];
          }
          const parts = [...new Set(description)].filter((s) => s && s !== option.text);
          row.dataset.search = normal([option.text, ...parts].join(" "));
          if (parts.length) {
            const note = document.createElement("small");
            note.textContent = parts.join(" · ");
            row.append(note);
          }
          group.append(row);
        }
      }
      input.value = "";
      filter();
      dialog.showModal();
      list.querySelector('button[aria-pressed="true"]:not([hidden])')?.scrollIntoView({ block: "center" });
    };
    const target = ".journey__count select, .journey__pick select, #pair-left, #pair-right, #pair-metric, .home .live-map__region-pick";
    const trigger = (event) => {
      if (!event.target.matches?.(target) || event.target.disabled) return;
      if (event.type === "keydown") {
        if (!["Enter", " ", "F4"].includes(event.key) && !(event.altKey && event.key === "ArrowDown")) return;
      } else if (event.button !== 0) return;
      event.preventDefault();
      open(event.target);
    };
    document.addEventListener("mousedown", trigger, options);
    document.addEventListener("click", (event) => {
      if (event.detail === 0) trigger(event);
    }, options);
    document.addEventListener("keydown", trigger, options);
    input.addEventListener("input", filter, options);
    list.addEventListener("click", (event) => {
      const row = event.target.closest("button");
      if (!row || row.hidden) return;
      dialog.close();
      if (!groups.hidden) source = row.dataset.group === "place" ? this.list : this.route;
      if (!source.isConnected || source.value === row.value) return;
      source.value = row.value;
      source.dispatchEvent(new Event("input", { bubbles: true }));
      source.dispatchEvent(new Event("change", { bubbles: true }));
    }, options);
    dialog.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        dialog.close();
        return;
      }
      const rows = [...list.querySelectorAll("button:not([hidden])")];
      if (list.contains(event.target) && ["Home", "End"].includes(event.key)) {
        event.preventDefault();
        rows.at(event.key === "Home" ? 0 : -1)?.focus();
        return;
      }
      if (event.target === input && event.key === "Enter") {
        event.preventDefault();
        if (!event.isComposing && normal(input.value)) rows[0]?.click();
      }
      if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
      event.preventDefault();
      const current = rows.indexOf(event.target);
      const next = event.key === "ArrowDown" ? current + 1 : current < 0 ? rows.length - 1 : current - 1;
      (rows[next] || input).focus();
    }, options);
  }

  disconnectedCallback() {
    this.events.abort();
    clearTimeout(this.addressTimer);
  }

  restore() {
    clearTimeout(this.addressTimer);
    this.addressTimer = null;
    const params = new URL(location.href).searchParams;
    const route = params.get("route");
    this.route.value = Object.hasOwn(this.routes, route) ? route : "journey";
    this.follow(params.get("place"), false);
  }

  async follow(code = null, remember = true) {
    this.querySelector("[data-route-error]").hidden = true;
    const path = this.path;
    if (!path.stops) {
      this.route.disabled = this.list.disabled = true;
      this.querySelector(".journey__strip").inert = true;
      try {
        const response = await fetch(path.url, { signal: this.events.signal });
        if (!response.ok) throw new Error();
        const data = await response.json();
        const stops = data.stops.filter((key) => this.places.has(key));
        if (!stops.length) throw new Error();
        Object.assign(path, data, { stops });
      } catch {
        if (!this.isConnected) return;
        this.route.value = this.activeRoute || "journey";
        code = this.list.value;
        this.querySelector("[data-route-error]").hidden = false;
      } finally {
        this.querySelector(".journey__strip").inert = false;
        this.route.disabled = this.list.disabled = false;
      }
    }
    this.go(Math.max(0, this.path.stops.indexOf(code)), remember);
  }

  get path() {
    return this.routes[this.route.value];
  }

  at(index) {
    return (index + this.path.stops.length) % this.path.stops.length;
  }

  go(index, remember = true) {
    this.index = this.at(index);
    const code = this.path.stops[this.index];
    this.activeRoute = this.route.value;
    this.list.value = code;
    this.querySelector(".journey__count .atlas-choice span").textContent = this.path.title;
    this.querySelector(".journey__place-name").textContent = this.places.get(code).text;
    this.querySelector("[data-route-year]").textContent = this.path.year ? " · " + this.path.year : "";
    const scene = this.places.get(code).dataset;
    const pin = this.querySelector(".journey__pin");
    pin.href = scene.href;
    const lensLink = document.querySelector("a.lens-button");
    if (lensLink) {
      const link = new URL(lensLink.href);
      link.searchParams.set("place", code);
      link.searchParams.set("route", this.route.value);
      lensLink.href = link.href;
    }
    const label = this.path.values?.[code] || scene.landmark || scene.caption;
    const name = this.places.get(code).text;
    pin.querySelector("span").textContent = label;
    pin.setAttribute("aria-label", name === label ? name : `${name} · ${label}`);
    const image = this.querySelector(".journey__scene");
    this.pendingScene = image.getAttribute("src").split("#")[0] !== scene.image;
    setAtlasImage(image, scene.image);
    if (this.sight) this.sight.dataset.code = code;
    const first = this.index === 0 && this.route.value === "journey";
    this.querySelector("[data-start]").hidden = !first;
    this.querySelector("[data-browse]").hidden = first;
    this.querySelector(".journey__count b").textContent = String(this.index + 1).padStart(2, "0");
    this.querySelector("[data-total]").textContent = this.path.stops.length;
    this.start = Math.min(this.index - this.index % this.stops.length,
      Math.max(0, this.path.stops.length - this.stops.length));
    this.stops.forEach((stop, i) => {
      stop.hidden = i >= this.path.stops.length;
      const current = this.start + i;
      const id = this.path.stops[current];
      if (!id) return;
      const option = this.places.get(id);
      stop.dataset.place = id;
      stop.href = option.dataset.href;
      // Рейтинг относится ко всему субъекту, даже если на панораме отдельный город.
      stop.querySelector("strong").textContent = this.path.values ? option.text : option.dataset.caption;
      stop.querySelector("small").textContent = this.path.values?.[id] || (option.text === option.dataset.caption ? "" : option.text);
      setAtlasImage(stop.querySelector("img"), option.dataset.image);
      stop.setAttribute("aria-current", String(current === this.index));
    });
    if (remember) this.saveAddress();
  }

  currentAddress(includeStop = Boolean(this.addressTimer)) {
    const url = new URL(location.href);
    if (includeStop) {
      url.searchParams.set("place", this.list.value);
      url.searchParams.set("route", this.activeRoute);
    }
    return url;
  }

  saveAddress() {
    // У WebKit есть лимит на частые replaceState. В быстрой серии объединяем
    // записи, но выбор, подписи и параметры запросов меняются сразу.
    if (this.addressTimer) return;
    const now = performance.now();
    this.addressWrites = this.addressWrites.filter((time) => now - time < 1000);
    const write = () => {
      this.addressTimer = null;
      const url = this.currentAddress(true);
      if (url.href === location.href) return;
      history.replaceState(history.state, "", url);
      this.addressWrites.push(performance.now());
    };
    if (this.addressWrites.length < 7) write();
    else this.addressTimer = setTimeout(write, 160);
  }
}

customElements.define("rl-journey", Journey);

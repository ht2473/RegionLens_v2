/* Масштаб области и точные координаты территории без попадания по маленькой метке. */

import { exact } from "./format.js";
import { token } from "./tokens.js";

let inspectorCount = 0;

export function scatterInspector(chart, options) {
  if (!Object.hasOwn(options, "scatterWindow")) {
    return null;
  }
  const grouped = options.series.filter((series) => series.type === "scatter").length > 1;
  const entries = options.series.flatMap((series, seriesIndex) => series.type === "scatter"
    ? series.data.map((point, dataIndex) => ({
      ...point, seriesIndex, dataIndex, group: grouped ? series.name : null,
    }))
    : []);
  if (!entries.length) {
    return null;
  }
  const labels = document.body.dataset;
  const panel = document.createElement("div");
  panel.className = "scatter-inspect";
  const zoom = document.createElement("button");
  zoom.type = "button";
  zoom.className = "button button--secondary";
  const status = document.createElement("p");
  status.className = "scatter-inspect__status";
  status.setAttribute("role", "status");
  const picker = document.createElement("div");
  picker.className = "field scatter-inspect__picker";
  const title = document.createElement("label");
  title.className = "field__label";
  title.textContent = labels.chartFind;
  const search = document.createElement("input");
  search.className = "input";
  search.type = "search";
  search.autocomplete = "off";
  search.placeholder = labels.chartPoint;
  search.id = `scatter-region-${++inspectorCount}`;
  title.htmlFor = search.id;
  const list = document.createElement("ul");
  list.id = `${search.id}-list`;
  list.className = "scatter-inspect__options";
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", labels.chartFind);
  search.setAttribute("role", "combobox");
  search.setAttribute("aria-autocomplete", "list");
  search.setAttribute("aria-controls", list.id);
  const empty = document.createElement("p");
  empty.className = "field__hint";
  empty.setAttribute("role", "status");
  const collator = new Intl.Collator(document.documentElement.lang);
  entries.sort((one, two) => collator.compare(one.name, two.name));
  const nameKey = (name) => name.toLocaleLowerCase().replaceAll("ё", "е").trim();
  const keys = entries.map((point) => nameKey(point.name));
  const readout = document.createElement("p");
  readout.className = "scatter-inspect__values";
  readout.setAttribute("role", "status");
  readout.hidden = true;
  picker.append(search, list, empty);
  panel.append(title, picker, zoom, status, readout);
  chart.before(panel);

  const bounds = options.scatterWindow;
  let zoomed = false;
  let selected = null;
  let active = -1;
  let matches = [];
  let resetForSelection = false;

  function close() {
    list.hidden = true;
    empty.hidden = true;
    search.setAttribute("aria-expanded", "false");
    search.removeAttribute("aria-activedescendant");
  }

  function filter() {
    const words = nameKey(search.value).split(/\s+/);
    matches = entries.filter((_, index) => words.every((word) => keys[index].includes(word)));
    active = -1;
    search.removeAttribute("aria-activedescendant");
    list.replaceChildren(...matches.map((point, index) => {
      const option = document.createElement("li");
      option.id = `${list.id}-${index}`;
      option.dataset.index = index;
      option.setAttribute("role", "option");
      option.setAttribute("aria-selected", String(point === selected));
      option.textContent = point.name;
      return option;
    }));
    list.hidden = !matches.length;
    empty.hidden = Boolean(matches.length);
    empty.textContent = matches.length ? "" : labels.chartNoPoints;
    search.setAttribute("aria-expanded", String(!list.hidden));
  }

  close();
  search.addEventListener("focus", filter);
  search.addEventListener("click", () => {
    if (list.hidden && empty.hidden) filter();
  });
  search.addEventListener("input", () => {
    if (selected) {
      selected = null;
      resetForSelection = false;
      readout.hidden = true;
      highlight();
    }
    filter();
  });
  search.addEventListener("change", (event) => event.stopPropagation());
  search.addEventListener("blur", close);
  list.addEventListener("mousedown", (event) => event.preventDefault());
  list.addEventListener("click", (event) => {
    const item = event.target.closest("[data-index]");
    if (item) choose(matches[Number(item.dataset.index)]);
  });
  search.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && (!list.hidden || !empty.hidden)) {
      event.preventDefault();
      close();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (list.hidden) filter();
      if (!matches.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      active = active < 0 && step < 0
        ? matches.length - 1
        : Math.min(Math.max(active + step, 0), matches.length - 1);
      [...list.children].forEach((item, index) => {
        item.classList.toggle("is-active", index === active);
      });
      const item = list.children[active];
      search.setAttribute("aria-activedescendant", item.id);
      const box = item.getBoundingClientRect();
      const frame = list.getBoundingClientRect();
      if (box.top < frame.top) list.scrollTop += box.top - frame.top;
      if (box.bottom > frame.bottom) list.scrollTop += box.bottom - frame.bottom;
    } else if (event.key === "Enter" && !list.hidden) {
      event.preventDefault();
      if (active >= 0 || matches.length === 1) choose(matches[Math.max(0, active)]);
    }
  });

  function sync(prepared) {
    zoom.hidden = !bounds || bounds.count === bounds.total;
    zoom.textContent = zoomed ? labels.chartReset : labels.chartZoom;
    zoom.setAttribute("aria-pressed", String(zoomed));
    status.hidden = !zoomed;
    status.textContent = zoomed
      ? labels.chartWindow.replace("{count}", exact(bounds.count)).replace("{total}", exact(bounds.total))
      : "";
    updateReadout();
    if (zoomed && prepared) {
      Object.assign(prepared.xAxis, bounds.x);
      Object.assign(prepared.yAxis, bounds.y);
    }
    prepared?.series.forEach((series) => {
      if (series.type !== "scatter") return;
      series.emphasis = {
        ...series.emphasis,
        scale: 1.65,
        itemStyle: {
          ...series.emphasis?.itemStyle,
          borderColor: token("--text-primary"),
          borderWidth: 2,
        },
      };
    });
  }

  zoom.addEventListener("click", () => {
    resetForSelection = false;
    zoomed = !zoomed;
    if (chart.instance) {
      chart.redraw();
    } else {
      sync();
      chart.mount();
    }
  });
  function highlight() {
    chart.instance?.dispatchAction({ type: "downplay" });
    if (selected) {
      const { seriesIndex, dataIndex } = selected;
      chart.instance?.dispatchAction({ type: "highlight", seriesIndex, dataIndex });
    }
  }

  function outsideWindow([x, y]) {
    return x < bounds.x.min || x > bounds.x.max || y < bounds.y.min || y > bounds.y.max;
  }

  function updateReadout() {
    if (!selected) return;
    const [x, y] = selected.value;
    const coordinates = [
      selected.name,
      selected.group,
      `${options.xAxis.name || "X"}: ${exact(x)}`,
      `${options.yAxis.name || "Y"}: ${exact(y)}`,
    ].filter(Boolean);
    if (resetForSelection) coordinates.push(labels.chartPointReset);
    if (zoomed && outsideWindow(selected.value)) coordinates.push(labels.chartPointOutside);
    const content = coordinates.join(" · ");
    readout.hidden = false;
    if (readout.textContent !== content) readout.textContent = content;
  }

  function choose(point) {
    selected = point;
    search.value = point.name;
    close();
    resetForSelection = zoomed && outsideWindow(point.value);
    if (resetForSelection) {
      zoomed = false;
      chart.redraw();
    }
    highlight();
    updateReadout();
  }
  return { sync, highlight, remove: () => panel.remove(), get active() { return zoomed; } };
}

/* Выбор периода и выделение линий динамики кнопками и касанием по графику. */

import { joinSegments } from "./chart-options.js";
import { auto, number } from "./format.js";
import { printMedia, token } from "./tokens.js";

let sharedInteraction = null;

const MARKERS = {
  circle: "M6 2a4 4 0 1 0 0 8a4 4 0 1 0 0-8",
  rect: "M2.5 2.5h7v7h-7Z",
  diamond: "M6 1.5 10.5 6 6 10.5 1.5 6Z",
  triangle: "M6 1.5 10.5 10h-9Z",
};

/** Повторить маркер или пунктир линии в списке значений. */
function lineSwatch(line) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  const symbol = line.symbol.replace(/^empty/, "").toLowerCase();
  const dashed = line.lineStyle.type === "dashed";
  const marker = line.showSymbol && !dashed && MARKERS[symbol];
  svg.setAttribute("class", "timeline-swatch");
  svg.setAttribute("viewBox", "0 0 12 12");
  svg.setAttribute("aria-hidden", "true");
  svg.style.color = line.lineStyle.color;
  path.setAttribute("d", marker || (dashed ? "M0 6h5m2 0h5" : "M0 6h12"));
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", marker ? "1.5" : "2.5");
  path.setAttribute("fill", line.symbol.startsWith("empty") ? "none" : "currentColor");
  svg.append(path);
  return svg;
}

export function timelineInspector(chart, options) {
  const panel = chart.parentElement.querySelector("[data-timeline-controls]");
  const controls = chart.parentElement.querySelector("[data-timeline-period-controls]");
  const periods = options.xAxis.data;
  const series = joinSegments(options.series.filter((line) => line.triggerLineEvent));
  const select = controls.querySelector("select");
  const rows = panel.querySelector("[data-timeline-rows]");
  const before = controls.querySelector("[data-period-before]");
  const after = controls.querySelector("[data-period-after]");
  const all = panel.querySelector("[data-timeline-all]");
  const range = chart.hasAttribute("data-shared-year") && document.getElementById("surface-year");
  // Пропуски остаются на оси графика, но не становятся выбранным годом всей страницы.
  const available = range?.list ? new Set(Array.from(range.list.options, (item) => item.value)) : null;
  const selectable = (i) => Boolean(periods[i]) && (!available || available.has(String(periods[i])));
  function adjacent(step) {
    let i = index + step;
    while (i >= 0 && i < periods.length && !selectable(i)) i += step;
    return i;
  }
  const loading = controls.querySelector("[data-shared-year-loading]");
  const previous = range && sharedInteraction?.year === panel.dataset.year ? sharedInteraction : null;
  const marked = new Set(previous?.marked);
  if (previous) sharedInteraction = null;
  const digits = panel.dataset.precision === "" ? null : Number(panel.dataset.precision);
  let index = periods.indexOf(panel.dataset.year);
  if (index < 0 && !range) {
    index = periods.length - 1;
  }

  if (index < 0) select.add(new Option(controls.dataset.outsidePeriod, "-1", true, true));
  periods.forEach((period, position) => {
    const option = new Option(period, position);
    option.disabled = !selectable(position);
    select.add(option);
  });
  const lines = series.map((line) => {
    const row = document.createElement("li");
    const button = document.createElement("button");
    const output = document.createElement("span");
    button.type = "button";
    button.setAttribute("aria-pressed", "false");
    button.append(lineSwatch(line), line.name);
    row.append(button, output);
    output.className = "numeric";
    rows.append(row);
    button.addEventListener("click", () => {
      if (marked.has(line.name)) {
        marked.delete(line.name);
      } else {
        marked.add(line.name);
      }
      updateLines();
    });
    return { line, button, output };
  });

  function updateLines() {
    panel.hidden = false;
    controls.hidden = false;
    lines.forEach(({ line, button }) => {
      button.setAttribute("aria-pressed", String(marked.has(line.name)));
    });
    all.hidden = marked.size === 0;
    if (printMedia.matches) return;
    chart.instance?.setOption({
      series: options.series.map((line) => {
        if (!line.triggerLineEvent) return {};
        const dim = marked.size && !marked.has(line.name);
        const opacity = dim ? 0.15 : marked.has(line.name) ? 1 : (line.lineStyle.opacity ?? 1);
        return {
          lineStyle: { opacity },
          itemStyle: { opacity },
          endLabel: { opacity: dim ? 0.3 : (line.endLabel?.opacity ?? 1) },
        };
      }),
    });
  }

  function focusLine(name) {
    const active = marked.size === 1 && marked.has(name);
    marked.clear();
    if (!active) marked.add(name);
    updateLines();
  }

  function clearLines() {
    if (!marked.size) return;
    marked.clear();
    updateLines();
  }

  function showPeriod(position) {
    index = position;
    select.value = String(index);
    before.disabled = adjacent(-1) < 0;
    after.disabled = adjacent(1) >= periods.length;
    lines.forEach(({ line, output }) => {
      const value = line.data[index];
      output.textContent = digits === null ? auto(value) : number(value, digits);
    });
  }

  function choosePeriod(position) {
    if (position === index || !selectable(position)) return;
    if (!range || !window.htmx) {
      showYear(periods[position]);
      if (chart.dataset.options === "indicator-timeline-option") {
        const map = chart.closest("#indicator-page")?.querySelector("rl-live-map");
        const year = Number(periods[position]);
        if (map?.state?.years.includes(year)) {
          map.stop();
          map.setYear(year);
        }
      }
      return;
    }
    if (controls.hasAttribute("aria-busy")) {
      select.value = String(index);
      return;
    }
    const form = range.form;
    const year = periods[position];
    sharedInteraction = {
      year,
      marked,
      focus: document.activeElement === before ? "[data-period-before]"
        : document.activeElement === after ? "[data-period-after]"
        : document.activeElement === select ? "select" : null,
      multiplesOpen: Boolean(panel.parentElement.querySelector(".timeline-multiples[open]")),
    };
    controls.setAttribute("aria-busy", "true");
    loading.hidden = false;
    select.value = String(index);
    let request;
    const events = new AbortController();
    form.addEventListener("htmx:beforeRequest", (event) => {
      request = event.detail.xhr;
    }, { once: true, signal: events.signal });
    form.addEventListener("htmx:afterRequest", (event) => {
      if (event.detail.xhr !== request) return;
      events.abort();
      controls.removeAttribute("aria-busy");
      loading.hidden = true;
      if (!event.detail.successful && sharedInteraction?.year === year) {
        sharedInteraction = null;
        if (range.value === year && panel.dataset.year) {
          range.value = panel.dataset.year;
          range.dispatchEvent(new Event("input", { bubbles: true }));
        }
      }
    }, { signal: events.signal });
    range.value = year;
    range.dispatchEvent(new Event("input", { bubbles: true }));
    range.dispatchEvent(new Event("change", { bubbles: true }));
  }

  before.addEventListener("click", () => choosePeriod(adjacent(-1)));
  after.addEventListener("click", () => choosePeriod(adjacent(1)));
  select.addEventListener("change", (event) => {
    event.stopPropagation();
    choosePeriod(Number(select.value));
  });
  all.addEventListener("click", () => {
    clearLines();
    lines[0]?.button.focus();
  });
  function selectFromPlot(event) {
    if (!panel.getClientRects().length) {
      return;
    }
    const point = [event.offsetX, event.offsetY];
    if (!chart.instance.containPixel({ gridIndex: 0 }, point)) {
      return;
    }
    const [column] = chart.instance.convertFromPixel({ gridIndex: 0 }, point);
    if (Number.isInteger(column) && column >= 0 && column < periods.length) {
      choosePeriod(column);
    }
  }

  showPeriod(index);
  updateLines();
  if (previous?.multiplesOpen) {
    panel.parentElement.querySelector(".timeline-multiples")?.setAttribute("open", "");
  }
  if (previous?.focus && document.activeElement === document.body) {
    const control = controls.querySelector(previous.focus);
    (control.disabled ? select : control).focus({ preventScroll: true });
  }

  function sync(prepared) {
    if (range || index < 0) return;
    const line = prepared.series.find((item) => item.triggerLineEvent);
    if (!line) return;
    const marks = (line.markLine?.data || []).filter((mark) => mark.lineStyle?.type !== "dotted");
    line.markLine = {
      ...line.markLine,
      symbol: "none",
      data: [...marks, {
        xAxis: periods[index],
        label: { show: false },
        lineStyle: { color: token("--text-muted"), type: "dotted", width: 1 },
      }],
    };
  }

  function showYear(year) {
    const position = periods.indexOf(String(year));
    if (position < 0 || position === index) return;
    showPeriod(position);
    if (chart.instance) chart.redraw();
  }
  return { sync, updateLines, focusLine, clearLines, selectFromPlot, showYear };
}

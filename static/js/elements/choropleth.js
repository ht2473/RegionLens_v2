/* Картограмма рабочей поверхности <rl-choropleth>: разбор карты по классам легенды
   и сохранение картинкой PNG или SVG с легендой, заголовком и источником; карта приходит
   с сервера (apps/maps/cartogram.py). */

import {
  captionOf,
  composeSvg,
  download,
  downloadSvg,
  fileName,
  saveControls,
  saveLabels,
  svgToPng,
} from "../lib/image-export.js";
import { token } from "../lib/tokens.js";

/* --- Живая легенда: наведение приглушает остальные классы, щелчок оставляет выбранный -- */

// На рабочей поверхности класс сохраняется при замене карты фрагментом.
let surfaceClass = null;
const REGION = "[data-geo-map] [data-region], .tile-map__cell[data-class]";

/* --- Сохранение чертежа: цвета из переменных оформления проставляются в копию ------- */

// Свойства, переносимые в копию; всё оформление раздуло бы файл в сотни раз.
const PAINT = [
  "fill",
  "fill-opacity",
  "fill-rule",
  "stroke",
  "stroke-width",
  "stroke-opacity",
  "stroke-linejoin",
  "stroke-linecap",
  "stroke-dasharray",
  "opacity",
  "font-family",
  "font-size",
  "font-weight",
  "letter-spacing",
  "text-anchor",
  "dominant-baseline",
  "paint-order",
];

/**
 * Перенести на копию вычисленное оформление, отличающееся от родительского.
 *
 * @param {Element} origin элемент на странице
 * @param {Element} target его копия
 */
function inherit(origin, target) {
  const own = window.getComputedStyle(origin);
  const parent = origin.parentElement ? window.getComputedStyle(origin.parentElement) : null;

  PAINT.forEach((name) => {
    const value = own.getPropertyValue(name);
    // «none» переносится: рамка врезки задана fill: none.
    if (!value || value === "normal") {
      return;
    }
    // Явную заливку var(...) нужно раскрыть даже при совпадении с цветом родителя.
    if (!origin.hasAttribute(name) && parent && parent.getPropertyValue(name) === value) {
      return;
    }
    // В некоторых браузерах вычисленный адрес штриховки содержит адрес страницы.
    const local = /^url\(["']?[^#]*#([\w-]+)["']?\)$/.exec(value);
    target.setAttribute(name, local ? `url(#${local[1]})` : value);
  });
}

/**
 * Собрать самостоятельный чертёж из карты на странице.
 *
 * @param {SVGElement} source карта в документе
 * @returns {string} разметка SVG, годная для отдельного файла
 */
function serialize(source) {
  const copy = source.cloneNode(true);
  copy.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  copy.setAttribute("xmlns:xlink", "http://www.w3.org/1999/xlink");

  const origin = source.querySelectorAll("*");
  const target = copy.querySelectorAll("*");
  // Обход парами: порядок в копии повторяет исходный.
  for (let at = 0; at < origin.length; at += 1) {
    inherit(origin[at], target[at]);
    // Класс в отдельном файле не к чему приложить, а место занимает.
    target[at].removeAttribute("class");

    // Ссылка на паспорт — полным адресом.
    const href = target[at].getAttribute("href");
    if (target[at].tagName === "a" && href && href.charAt(0) === "/") {
      target[at].setAttribute("href", new URL(href, window.location.href).href);
      if (target[at].getAttribute("role") === "button") {
        target[at].removeAttribute("role");
        target[at].removeAttribute("aria-pressed");
      }
    }
  }

  inherit(source, copy);
  copy.removeAttribute("class");

  // Правилами XML: outerHTML оставил бы &nbsp;, неизвестный XML.
  return '<?xml version="1.0" encoding="UTF-8"?>\n' + new XMLSerializer().serializeToString(copy);
}

// Ширина карты на картинке, точки; высота — по пропорциям чертежа.
const IMAGE_WIDTH = 960;
// Легенда под картой: образец цвета, отступы, кегль подписи.
const SWATCH = 14;
const LEGEND_GAP = 18;
const LEGEND_SIZE = 12;
const LEGEND_ROW = 24;
const HATCH = "url(#legend-no-data)";

/** Как на карте, отсутствие значения отличается от самого светлого класса. */
function legendPattern() {
  return `<defs><pattern id="legend-no-data" width="5" height="5" ` +
    `patternUnits="userSpaceOnUse" patternTransform="rotate(45)">` +
    `<rect width="5" height="5" fill="${token("--no-data-fill", "#ddd")}"/>` +
    `<path d="M2 0V5" stroke="${token("--no-data-stroke", "#aaa")}" stroke-width="1.6"/>` +
    `</pattern></defs>`;
}

/**
 * Легенда картинки: классы шкалы и «нет данных» строками под картой.
 *
 * @param {Element} root элемент карты с легендой
 * @param {number} width ширина картинки
 * @returns {{markup: string, height: number}}
 */
function legendMarkup(root, width, scale) {
  if (root.querySelector(".symbol-key__item")) {
    return symbolMarkup(root, width, scale);
  }
  const items = [...root.querySelectorAll(".map-legend__class")].map((item) => {
    const swatch = item.querySelector(".map-legend__swatch");
    const range = item.querySelector(".map-legend__range");
    const style = swatch ? window.getComputedStyle(swatch) : null;
    return {
      colour: style ? style.backgroundColor : "transparent",
      border: style ? style.borderTopColor : "transparent",
      hatched: Boolean(swatch && swatch.classList.contains("map-legend__swatch--no-data")),
      label: range ? range.textContent.replace(/\s+/g, " ").trim() : "",
    };
  });
  if (!items.length) {
    return { markup: "", height: 0 };
  }
  const colour = token("--text-secondary", "#4a4239");
  const font = window.getComputedStyle(document.body).fontFamily || "sans-serif";
  const parts = [];
  let x = 0;
  let y = LEGEND_GAP;
  items.forEach((item) => {
    const itemWidth = SWATCH + 6 + item.label.length * LEGEND_SIZE * 0.56 + LEGEND_GAP;
    if (x > 0 && x + itemWidth > width) {
      x = 0;
      y += LEGEND_ROW;
    }
    const fill = item.hatched ? HATCH : item.colour;
    parts.push(
      `<rect x="${x}" y="${y}" width="${SWATCH}" height="${SWATCH}" rx="3" fill="${fill}"` +
        ` stroke="${item.border}"/>`,
      `<text x="${x + SWATCH + 6}" y="${y + SWATCH - 2}" font-size="${LEGEND_SIZE}"` +
        ` font-family="${font.replace(/"/g, "'")}" fill="${colour}">` +
        `${item.label.replace(/&/g, "&amp;").replace(/</g, "&lt;")}</text>`,
    );
    x += itemWidth;
  });
  return { markup: parts.join(""), height: y + SWATCH + LEGEND_GAP / 2 };
}

/**
 * Легенда карты значками: образцовые круги в масштабе картинки (``--d`` — диаметр в единицах
 * чертежа), подписи значений справа от кругов, «нет данных» — образцом штриховки.
 *
 * @param {Element} root элемент карты с легендой
 * @param {number} width ширина картинки
 * @param {number} scale единиц картинки в единице чертежа
 * @returns {{markup: string, height: number}}
 */
function symbolMarkup(root, width, scale) {
  const colour = token("--text-secondary", "#4a4239");
  const font = (window.getComputedStyle(document.body).fontFamily || "sans-serif").replace(/"/g, "'");
  const text = (x, y, label) =>
    `<text x="${x}" y="${y}" font-size="${LEGEND_SIZE}" font-family="${font}" fill="${colour}">` +
    `${label.replace(/&/g, "&amp;").replace(/</g, "&lt;")}</text>`;
  const items = [...root.querySelectorAll(".symbol-key__item")];
  const circles = items
    .map((item) => item.querySelector(".symbol-key__circle"))
    .filter(Boolean)
    .map((circle) => Number.parseFloat(window.getComputedStyle(circle).getPropertyValue("--d")) || 0);
  const tallest = Math.max(SWATCH, ...circles.map((diameter) => diameter * scale));
  const base = LEGEND_GAP + tallest;
  const parts = [];
  let x = 0;
  items.forEach((item) => {
    const label = (item.querySelector(".symbol-key__value") || item).textContent.replace(/\s+/g, " ").trim();
    const circle = item.querySelector(".symbol-key__circle");
    const swatch = item.querySelector(".map-legend__swatch");
    if (circle) {
      const style = window.getComputedStyle(circle);
      const radius = ((Number.parseFloat(style.getPropertyValue("--d")) || 0) * scale) / 2;
      parts.push(
        `<circle cx="${x + radius}" cy="${base - radius}" r="${radius}" fill="${style.backgroundColor}"` +
          ` stroke="${style.borderTopColor}"/>`,
        text(x + 2 * radius + 6, base, label),
      );
      x += 2 * radius + 6 + label.length * LEGEND_SIZE * 0.56 + LEGEND_GAP;
    } else if (swatch && x + SWATCH < width) {
      parts.push(
        `<rect x="${x}" y="${base - SWATCH}" width="${SWATCH}" height="${SWATCH}" rx="3"` +
          ` fill="${HATCH}" stroke="${window.getComputedStyle(swatch).borderTopColor}"/>`,
        text(x + SWATCH + 6, base - 2, label),
      );
      x += SWATCH + 6 + label.length * LEGEND_SIZE * 0.56 + LEGEND_GAP;
    }
  });
  return { markup: parts.join(""), height: base + LEGEND_GAP / 2 };
}

/**
 * Чертёж картинки: карта во всю ширину и легенда под ней.
 *
 * @param {Element} root элемент карты
 * @param {SVGElement} map карта в документе
 * @returns {{svg: string, width: number, height: number}}
 */
function drawing(root, map) {
  const box = map.viewBox && map.viewBox.baseVal;
  const ratio = box && box.width ? box.height / box.width : 0.6;
  const width = IMAGE_WIDTH;
  const mapHeight = Math.round(width * ratio);
  const legend = legendMarkup(root, width, box && box.width ? width / box.width : 1);
  const parsed = new DOMParser().parseFromString(serialize(map), "image/svg+xml").documentElement;
  parsed.setAttribute("width", String(width));
  parsed.setAttribute("height", String(mapHeight));
  const height = mapHeight + legend.height;
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"` +
    ` width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">` +
    (legend.markup.includes(HATCH) ? legendPattern() : "") +
    new XMLSerializer().serializeToString(parsed) +
    `<g transform="translate(0 ${mapHeight})">${legend.markup}</g></svg>`;
  return { svg, width, height };
}

/** Снять полную шкалу без переходов и без изменения выбранного класса легенды. */
function snapshot(root, map) {
  root.classList.add("is-exporting");
  try {
    return drawing(root, map);
  } finally {
    root.classList.remove("is-exporting");
  }
}

/**
 * Картинка карты с легендой без подписи — для отчёта Word (ui/report.js): название и источник
 * там — текстом. Чертёж снимается сразу, в цветах текущей темы; PNG дорисовывается позже.
 *
 * @param {Element} root элемент карты
 * @returns {Promise<string>|null} адрес данных PNG или null, если карты нет
 */
export function picture(root) {
  const map = root.querySelector("[data-geo-map], svg.tile-map");
  if (!map) {
    return null;
  }
  const plan = snapshot(root, map);
  return svgToPng(plan.svg, plan.width, plan.height);
}

/** Сохранить карту картинкой с подписью: «png» или «svg». */
function save(root, map, kind) {
  const caption = captionOf(root);
  const plan = snapshot(root, map);
  const composed = composeSvg(plan.svg, plan.width, plan.height, caption);
  if (kind === "svg") {
    downloadSvg(composed.svg, fileName(caption, "svg"));
    return;
  }
  svgToPng(composed.svg, composed.width, composed.height)
    .then((url) => download(url, fileName(caption, "png")))
    .catch(() => downloadSvg(composed.svg, fileName(caption, "svg")));
}

class Choropleth extends HTMLElement {
  selectionClass = null;

  get lockedClass() {
    return this.hasAttribute("data-map-keep-class") ? surfaceClass : this.selectionClass;
  }

  set lockedClass(value) {
    if (this.hasAttribute("data-map-keep-class")) surfaceClass = value;
    else this.selectionClass = value;
  }

  connectedCallback() {
    if (!this.bound) {
      this.bound = true;
      this.bind();
    }
    this.onKeydown = (event) => {
      if (event.key === "Escape" && this.lockedClass !== null) {
        this.lockedClass = null;
        this.apply(null);
      }
    };
    document.addEventListener("keydown", this.onKeydown);
    this.addSaveControl();

    // Закреплённого класса может не быть в новой шкале.
    if (this.lockedClass !== null && !this.regions().some((region) => region.dataset.class === this.lockedClass)) {
      this.lockedClass = null;
    }
    this.apply(this.lockedClass);
  }

  disconnectedCallback() {
    document.removeEventListener("keydown", this.onKeydown);
  }

  /** Фигуры субъектов общей карты и врезок. */
  regions() {
    return [...this.querySelectorAll(REGION)];
  }

  /**
   * Приглушить все классы, кроме указанного.
   *
   * @param {string|null} value номер класса или null, чтобы снять приглушение
   */
  apply(value) {
    this.regions().forEach((region) => {
      region.classList.toggle("is-muted", value !== null && region.dataset.class !== value);
    });
    this.querySelectorAll("[data-legend-class]").forEach((control) => {
      const active = value !== null && control.dataset.legendClass === value;
      control.classList.toggle("is-active", active);
      control.setAttribute("aria-pressed", String(control.dataset.legendClass === this.lockedClass));
    });
  }

  bind() {
    const zoom = this.querySelector("[data-tile-zoom]");
    if (zoom) {
      zoom.hidden = false;
      zoom.addEventListener("click", () => {
        const enlarged = zoom.getAttribute("aria-pressed") !== "true";
        zoom.setAttribute("aria-pressed", String(enlarged));
        if (enlarged) {
          this.querySelector(".tile-map .is-inspected, .tile-map .is-selected")
            ?.scrollIntoView({ block: "nearest", inline: "center" });
        }
      });
    }
    const index = this.querySelector("[data-map-index]");
    if (index) {
      const buttons = [...index.querySelectorAll("[data-map-pick]")];
      const list = index.querySelector(".map-regions__scroll");
      const search = index.querySelector("[data-map-search]");
      const details = index.querySelector("details");
      const summary = details.querySelector("summary");
      const result = index.querySelector("[role=status]");
      const passport = index.querySelector("[data-map-passport]");
      const clear = index.querySelector("[data-map-clear]");
      const empty = index.querySelector("[data-map-empty]");
      const linkSelector = "[data-geo-map] a[data-region], .tile-map a[data-territory]";
      let selectedCode = null;
      const normalize = (name) => name.toLocaleLowerCase().replaceAll("ё", "е").trim();
      const names = buttons.map((button) => normalize(button.firstElementChild.textContent));
      search.addEventListener("input", () => {
        const query = normalize(search.value);
        buttons.forEach((button, position) => {
          button.parentElement.hidden = !names[position].includes(query);
        });
        list.hidden = !buttons.some((button) => !button.parentElement.hidden);
        empty.hidden = !list.hidden;
      });
      const applySelection = (code) => {
        selectedCode = code;
        this.querySelectorAll("[data-territory]").forEach((shape) => {
          const chosen = shape.dataset.territory === code;
          shape.classList.toggle("is-inspected", chosen);
          if (shape.matches('a[role="button"]')) {
            shape.setAttribute("aria-pressed", String(chosen));
          }
        });
      };
      const clearSelection = () => {
        applySelection(null);
        result.textContent = "";
        passport.hidden = true;
        clear.hidden = true;
      };
      clear.addEventListener("click", () => {
        summary.focus({ preventScroll: true });
        clearSelection();
      });
      const pick = (button, centre, link) => {
        const code = button.dataset.mapPick;
        if (code === selectedCode) {
          clearSelection();
          return false;
        }
        applySelection(code);
        const [name, value] = [...button.children].map((span) => span.textContent.trim());
        result.textContent = [name, index.dataset.mapPeriod, value].filter(Boolean).join(" · ");
        if (link) passport.href = link.getAttribute("href");
        passport.hidden = !link;
        clear.hidden = false;
        this.dispatchEvent(new CustomEvent("map-region:pick", { detail: { code, centre } }));
        return true;
      };
      for (const link of this.querySelectorAll(linkSelector)) {
        link.setAttribute("role", "button");
        link.setAttribute("aria-pressed", "false");
        const nativeTitle = link.querySelector("title");
        if (nativeTitle) {
          link.setAttribute("aria-label", nativeTitle.textContent.trim());
          nativeTitle.remove();
        }
      }
      const selectShape = (event) => {
        const shape = event.target.closest(`${linkSelector}, .geo-map__symbol`);
        const code = shape?.dataset.territory;
        const button = buttons.find((item) => item.dataset.mapPick === code);
        if (button) {
          const link = shape.matches("a") ? shape : this.querySelector(
            `a[data-region][data-territory="${CSS.escape(code)}"]`
          );
          event.preventDefault();
          pick(button, false, link);
        }
      };
      this.addEventListener("click", (event) => {
        if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        selectShape(event);
      });
      this.addEventListener("keydown", (event) => {
        if (event.key === " ") selectShape(event);
      });
      index.addEventListener("click", (event) => {
        const button = event.target.closest("[data-map-pick]");
        if (!button) return;
        const selector = `[data-territory="${CSS.escape(button.dataset.mapPick)}"]`;
        details.open = false;
        summary.focus({ preventScroll: true });
        if (pick(button, true, this.querySelector(`a${selector}`))) {
          this.querySelector(`.tile-map ${selector}`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
        }
      });
    }
    this.addEventListener("mouseover", (event) => {
      if (this.lockedClass !== null) {
        return;
      }
      const control = event.target.closest("[data-legend-class]");
      if (control) {
        this.apply(control.dataset.legendClass);
        return;
      }
      const region = event.target.closest(REGION);
      if (region && region.dataset.class) {
        this.apply(region.dataset.class);
      }
    });

    this.addEventListener("mouseout", (event) => {
      const inside =
        event.target.closest("[data-legend-class]") ||
        event.target.closest(REGION);
      if (inside && this.lockedClass === null) {
        this.apply(null);
      }
    });

    this.addEventListener("click", (event) => {
      const control = event.target.closest("[data-legend-class]");
      if (!control) {
        return;
      }
      const value = control.dataset.legendClass;
      this.lockedClass = this.lockedClass === value ? null : value;
      this.apply(this.lockedClass);
    });
  }

  /** Поставить кнопки сохранения картинки вне карты. */
  addSaveControl() {
    const map = this.querySelector("[data-geo-map], svg.tile-map");
    if (!map || !document.body.dataset.imageSave || this.querySelector(".chart-save")) {
      return;
    }
    const row = this.querySelector(":scope > [data-map-download], :scope > .chart-frame__header");
    const controls = saveControls(saveLabels(), (kind) => save(this, map, kind), true);
    if (row) {
      row.hidden = false;
      row.append(controls);
    } else {
      controls.classList.add("chart-save-group--below");
      (map.closest("rl-map-viewer") || map.parentElement).after(controls);
    }
  }
}

if (!customElements.get("rl-choropleth")) {
  customElements.define("rl-choropleth", Choropleth);
}

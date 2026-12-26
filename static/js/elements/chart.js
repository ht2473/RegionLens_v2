/* График <rl-chart data-options="<id>"> по настройкам из {{ option|json_script:"<id>" }}.
   Строится, когда подходит к окну (и во фрагменте HTMX): библиотека не грузится ради графиков
   ниже первого экрана. Освобождается, когда уносят; перед печатью строятся все. */

import {
  breakCaption,
  separateBreakLabels,
  describe,
  describeWords,
  draw,
  fixTextMeasure,
  isNarrow,
  prepare,
} from "../lib/chart-options.js";
import { follow } from "../lib/highlight.js";
import {
  captionOf,
  composeSvg,
  download,
  downloadSvg,
  fileName,
  framePng,
  saveControls,
  saveLabels,
} from "../lib/image-export.js";
import { onThemeChange } from "../lib/theme.js";
import { printMedia, token } from "../lib/tokens.js";

// Прозрачность линии и её подписи, когда выделена другая линия.
const DIMMED_LINE = 0.15;
const DIMMED_LABEL = 0.3;

/** Графики, стоящие сейчас в документе: их перерисовывают смена темы и размера окна. */
const mounted = new Set();
let touchChart = null;

/** Ждущие подхода к окну; без IntersectionObserver график строится сразу. */
const waiting = new Map();
const watch = (rootMargin) =>
  "IntersectionObserver" in window
    ? new IntersectionObserver(
        (entries, observer) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              observer.unobserve(entry.target);
              waiting.delete(entry.target);
              entry.target.mount();
            }
          });
        },
        { rootMargin },
      )
    : null;
// Обычно строим с запасом в полэкрана. Когда сначала даём текстовый ответ, ждём холст.
const watcher = watch("50% 0px");
const viewportWatcher = watch("0px");

/* --- Библиотека: подключена тегом или догружается по адресу из body ----------------- */

let library = null;

/** Дождаться библиотеки графиков; при необходимости — запросить её. */
function loadLibrary() {
  if (window.echarts) {
    return Promise.resolve(window.echarts);
  }
  if (!library) {
    library = new Promise((resolve, reject) => {
      let script = document.querySelector('script[data-chart-library], script[src*="echarts"]');
      if (!script) {
        const source = document.body.dataset.chartLibrary;
        if (!source) {
          reject(new Error("Адрес библиотеки графиков не объявлен"));
          return;
        }
        script = document.createElement("script");
        script.src = source;
        script.dataset.chartLibrary = "lazy";
        document.head.appendChild(script);
      }
      // Тег страницы выполняется после входного модуля: библиотеки может ещё не быть.
      const failed = () => {
        script.remove();
        library = null;
        reject(new Error("Не удалось загрузить библиотеку графиков"));
      };
      script.addEventListener("load", () => window.echarts ? resolve(window.echarts) : failed(), { once: true });
      script.addEventListener("error", failed, { once: true });
    });
  }
  return library;
}

/* --- Узкое начертание: библиотека измеряет подписи в canvas один раз, поэтому
   начертание загружается до построения. -------------------------------------------- */

let fontRequested = false;

function ensureFont() {
  if (fontRequested || !document.fonts || !document.fonts.load) {
    return;
  }
  fontRequested = true;
  const family = token("--font-narrow", "");
  if (!family) {
    return;
  }
  // Образец с кириллицей: поднаборы загружаются порознь.
  const font = `400 12px ${family}`;
  if (document.fonts.check(font, "Аа Aa 0")) return;
  document.fonts
    .load(font, "Аа Aa 0")
    .then(() => mounted.forEach((chart) => chart.redraw()))
    .catch(() => {});
}

/* --------------------------------------------------------------------------------- */

/**
 * Настройки с названиями шрифтов в одинарных кавычках: строковый вывод SVG библиотеки
 * вписывает семейство в атрибут как есть, и «"Segoe UI"» ломает разметку файла.
 *
 * @param {*} value настройки или их часть
 * @returns {*} копия с исправленными fontFamily
 */
function singleQuotedFonts(value) {
  if (Array.isArray(value)) {
    return value.map(singleQuotedFonts);
  }
  if (!value || typeof value !== "object") {
    return value;
  }
  const copy = {};
  Object.entries(value).forEach(([key, item]) => {
    copy[key] =
      key === "fontFamily" && typeof item === "string"
        ? item.replace(/"/g, "'")
        : singleQuotedFonts(item);
  });
  return copy;
}

/** Настройки графика из {{ option|json_script }}; нет или не разобрать — null. */
function readOptions(element) {
  const source = document.getElementById(element.dataset.options);
  if (!source) {
    return null;
  }
  try {
    return JSON.parse(source.textContent);
  } catch (error) {
    window.console.error("Не удалось разобрать настройки графика", element.dataset.options);
    return null;
  }
}

class RegionChart extends HTMLElement {
  connectedCallback() {
    // Настройки после элемента могут быть ещё не вставлены — построение откладывается.
    queueMicrotask(() => {
      // Текстовая замена — сразу, а не при подходе к окну: программа чтения идёт по тексту.
      const options = this.isConnected ? readOptions(this) : null;
      if (options) {
        this.describe(options);
        this.narrow = isNarrow(this);
        this.showBreakYears(options);
        this.inspectors ??= this.loadInspectors(options).catch((error) => {
          window.console.error("Не удалось подключить управление графиком", error);
        });
      }
      const observer = this.hasAttribute("data-chart-in-view") ? viewportWatcher : watcher;
      if (observer && this.isConnected && !this.instance) {
        waiting.set(this, observer);
        observer.observe(this);
      } else {
        this.mount();
      }
    });
  }

  disconnectedCallback() {
    mounted.delete(this);
    this.inspectors = null;
    this.clearSelection = null;
    this.applySelection = null;
    this.scatter?.remove();
    this.scatter = null;
    this.breakNote?.remove();
    this.breakNote = null;
    if (touchChart === this) {
      touchChart = null;
    }
    // Унесли один график, а не фрагмент целиком, — его описание уносится вместе с ним.
    if (this.description && !this.isConnected) {
      this.description.remove();
      this.description = null;
    }
    waiting.get(this)?.unobserve(this);
    waiting.delete(this);
    this.saveControl?.remove();
    this.saveControl = null;
    if (this.unfollow) {
      this.unfollow();
      this.unfollow = null;
    }
    if (this.instance) {
      this.instance.dispose();
      this.instance = null;
    }
  }

  async loadInspectors(options) {
    if (Object.hasOwn(options, "scatterWindow")) {
      const { scatterInspector } = await import("../lib/scatter.js");
      if (this.isConnected && !this.scatter) {
        this.scatter = scatterInspector(this, options);
        this.scatter?.sync();
      }
    }
    if (this.hasAttribute("data-inspect-timeline")) {
      const { timelineInspector } = await import("../lib/timeline.js");
      if (this.isConnected && !this.timeline) {
        this.timeline = timelineInspector(this, options);
      }
    }
  }

  /**
   * Поставить перед графиком скрытый абзац с подписью и описанием по данным (один раз).
   * Не роль «img» на самом элементе: без строки заголовка рамки кнопки сохранения
   * встают внутрь него и стали бы недоступны программе чтения.
   */
  describe(options) {
    if (this.description && this.description.isConnected) {
      return;
    }
    const caption = captionOf(this);
    const head = [caption.title, caption.subtitle].filter(Boolean).join(", ");
    const body = describe(options);
    const paragraph = document.createElement("p");
    paragraph.className = "visually-hidden";
    paragraph.textContent = [
      `${describeWords().chart}: ${head}.`,
      body.length ? `${body.join("; ")}.` : "",
    ]
      .filter(Boolean)
      .join(" ");
    this.before(paragraph);
    this.description = paragraph;
  }

  /** Построить график, если он ещё не построен и стоит в документе. */
  async mount() {
    if (this.mounting) return this.mounting;
    if (this.instance || !this.isConnected) {
      return;
    }
    const options = readOptions(this);
    if (!options) {
      return;
    }

    // Выгрузка и отложенная отрисовка могут одновременно запросить один график.
    this.mounting = this.buildChart(options).finally(() => { this.mounting = null; });
    return this.mounting;
  }

  async buildChart(options) {
    const labels = document.body.dataset;
    const notice = document.createElement("div");
    notice.className = "field__hint";
    notice.setAttribute("role", "status");
    notice.textContent = labels.chartLoading;
    this.replaceChildren(notice);
    ensureFont();
    const [echarts] = await Promise.all([loadLibrary().catch(() => null), this.inspectors]);
    // Пока шла библиотека, график могли унести новым фрагментом.
    if (!this.isConnected || this.instance) return;
    if (!echarts) {
      notice.className = "filter-error callout callout--warning";
      notice.textContent = labels.chartError;
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "button button--sm button--secondary";
      retry.textContent = labels.chartRetry;
      retry.addEventListener("click", async () => {
        this.tabIndex = -1;
        this.focus({ preventScroll: true });
        await this.mount();
        if (document.activeElement === this) this.querySelector("button")?.focus({ preventScroll: true });
      });
      notice.append(retry);
      return;
    }
    notice.remove();
    fixTextMeasure(echarts);

    this.options = options;
    this.narrow = isNarrow(this);
    // Настройки — до создания: полоса точек задаёт холсту высоту по своей раскладке.
    const prepared = prepare(options, this);
    this.scatter?.sync(prepared);
    this.timeline?.sync(prepared);
    const coarse = matchMedia("(pointer: coarse)").matches;
    // Выбор ячейки меняет расчёт, поэтому срабатывает только на самой ячейке.
    this.instance = echarts.init(this, null, {
      renderer: "canvas",
      useCoarsePointer: coarse && !options.pick,
    });
    draw(this.instance, prepared);
    this.scatter?.highlight();
    this.showBreakYears();
    if (coarse) {
      this.instance.getZr().on("click", () => { touchChart = this; });
    }
    this.enableFocus(prepared);
    this.enablePick();
    if (this.timeline) {
      this.timeline.updateLines();
      this.instance.getZr().on("click", this.timeline.selectFromPlot);
    }
    this.addSaveControl();
    // Соответствие «название линии — код территории»; у мер неравенства пусто.
    this.unfollow = follow(this.instance, options.territories || null);
    mounted.add(this);
  }

  /** Перестроить график, сохранив выбор линии при смене темы, размера и после печати. */
  redraw() {
    if (!this.instance) {
      return;
    }
    this.narrow = isNarrow(this);
    const prepared = prepare(this.options, this);
    this.scatter?.sync(prepared);
    this.timeline?.sync(prepared);
    // При смене темы или размеров данные уже видны, повторно рисовать их с нуля не нужно.
    prepared.animationDuration = 0;
    draw(this.instance, prepared, true);
    if (!printMedia.matches && this.pinned != null) this.applySelection?.();
    this.scatter?.highlight();
    this.showBreakYears();
    this.timeline?.updateLines();
    this.placeSaveControl();
    // Полоса точек могла сменить высоту холста.
    this.instance.resize();
  }

  /**
   * Подогнать размер под контейнер; при смене раскладки подписей — собрать заново.
   * Полоса точек раскладывается по ширине — собирается заново всегда.
   */
  fit() {
    if (!this.instance) {
      return;
    }
    if (isNarrow(this) !== this.narrow ||
        separateBreakLabels(this.options, this) !== Boolean(this.breakNote) || this.options.swarm ||
        ["contributions", "waterfall"].includes(this.dataset.chartLayout) ||
        (this.narrow && this.dataset.chartLayout)) {
      this.redraw();
    }
    this.instance.resize();
  }

  /** Вынести годы разрывов под график, когда на оси им тесно. */
  showBreakYears(options = this.options) {
    if (!separateBreakLabels(options, this)) {
      this.breakNote?.remove();
      this.breakNote = null;
      return;
    }
    if (!this.breakNote) {
      this.breakNote = document.createElement("p");
      this.breakNote.className = "chart-break-years";
      this.after(this.breakNote);
    }
    this.breakNote.textContent = breakCaption(options);
  }

  /**
   * Выбор щелчком по элементу графика: pick содержит поля формы и значения для них.
   */
  enablePick() {
    const pick = this.options.pick;
    if (!pick) {
      return;
    }
    this.instance.on("click", (params) => {
      const values = params.data && params.data.pick;
      if (!values) {
        return;
      }
      const fields = [pick.x, pick.y].map((selector) => document.querySelector(selector));
      if (fields.some((field) => !field)) {
        return;
      }
      fields.forEach((field, index) => {
        field.value = values[index];
      });
      const detail = {
        chart: this.id,
        top: this.getBoundingClientRect().top,
        scroll: window.scrollY,
      };
      fields[0].dispatchEvent(new CustomEvent("change", { bubbles: true, detail }));
    });
  }

  /**
   * Разрешить выделение одной линии щелчком до следующего щелчка.
   *
   * Приглушение — прозрачностью: «размытие» библиотеки не отзывается на выделение из кода.
   */
  enableFocus(prepared) {
    // Исходная прозрачность — чтобы вернуть окружение приглушённым; ряды — уже разложенные.
    const initial = (prepared.series || []).map((entry) => ({
      name: entry.name,
      focusable: Boolean(entry.triggerLineEvent),
      line: entry.lineStyle && entry.lineStyle.opacity !== undefined ? entry.lineStyle.opacity : 1,
      label: entry.endLabel && entry.endLabel.opacity !== undefined ? entry.endLabel.opacity : 1,
    }));

    if (initial.filter((entry) => entry.focusable).length < 2) {
      return;
    }

    this.pinned = null;
    // У шкалы времени уже есть выбор по именам в легенде. Используем его и для
    // нажатий по линии, чтобы смена периода не расходилась с состоянием кнопок.
    if (this.timeline) {
      this.clearSelection = this.timeline.clearLines;
      this.instance.on("click", (params) => {
        if (!this.narrow && params.componentType === "series" && initial[params.seriesIndex]?.focusable) {
          this.timeline.focusLine(params.seriesName);
        }
      });
      this.instance.getZr().on("click", (event) => {
        if (!this.narrow && !event.target) this.clearSelection();
      });
      return;
    }
    const apply = () => {
      this.instance.setOption({
        series: initial.map((entry) => {
          if (!entry.focusable) {
            return {};
          }
          if (this.pinned === null) {
            return { lineStyle: { opacity: entry.line }, endLabel: { opacity: entry.label } };
          }
          const chosen = entry.name === this.pinned;
          return {
            lineStyle: { opacity: chosen ? 1 : DIMMED_LINE },
            endLabel: { opacity: chosen ? 1 : DIMMED_LABEL },
          };
        }),
      });
    };

    this.applySelection = apply;
    this.instance.on("click", (params) => {
      if (params.componentType !== "series") {
        return;
      }
      this.pinned = this.pinned === params.seriesName ? null : params.seriesName;
      apply();
    });

    this.clearSelection = () => {
      if (this.pinned == null) return;
      this.pinned = null;
      apply();
    };
    // Щелчок мимо линий снимает выделение.
    this.instance.getZr().on("click", (event) => {
      if (!event.target) this.clearSelection();
    });
  }

  /**
   * Поставить кнопки сохранения картинкой: PNG (двойное разрешение) и SVG, обе — с
   * заголовком, годом и единицей сверху и строкой источника снизу.
   *
   * Кнопки — в заголовке рамки или после графика.
   */
  addSaveControl() {
    if (!document.body.dataset.imageSave || this.saveControl) {
      return;
    }
    const frame = this.closest(".chart-frame, .card, .indicator-chart, .study-card");
    const row = frame
      ? frame.querySelector(".chart-frame__header, .card__header, .indicator-chart__caption")
      : null;
    this.saveRow = row;
    this.saveControl = saveControls(saveLabels(), (kind) => this.saveImage(kind), true);
    this.placeSaveControl();
  }

  placeSaveControl() {
    if (!this.saveControl) {
      return;
    }
    const controls = this.timeline && this.narrow
      ? this.parentElement.querySelector("[data-timeline-controls]")
      : null;
    const parent = controls || this.saveRow;
    if (!parent) {
      this.saveControl.classList.add("chart-save-group--below");
      if (this.saveControl.previousElementSibling !== this) this.after(this.saveControl);
    } else if (this.saveControl.parentElement !== parent) {
      this.saveControl.classList.remove("chart-save-group--below");
      parent.appendChild(this.saveControl);
    }
  }

  /** Сохранить график картинкой с подписью: «png» или «svg». */
  saveImage(kind) {
    if (!this.instance) {
      return;
    }
    const caption = captionOf(this);
    const contributions = this.dataset.chartLayout === "contributions";
    const waterfall = this.dataset.chartLayout === "waterfall";
    const wideImage = Boolean(this.breakNote) ||
      contributions || this.hasAttribute("data-chart-compact") || this.scatter?.active;
    const width = wideImage ? 960 : this.instance.getWidth();
    const height = contributions ? this.instance.getHeight() + 120
      : wideImage && !waterfall ? 520 : this.instance.getHeight();
    let chart;
    if (kind === "svg" || wideImage || this.timeline || this.pinned != null) {
      // Выгрузка с легендой внутри рисунка, даже если экранная легенда — кнопки.
      const holder = document.createElement("div");
      if (waterfall) holder.dataset.chartLayout = "waterfall";
      holder.style.cssText = `position:absolute;left:-10000px;top:0;width:${width}px;height:${height}px`;
      document.body.appendChild(holder);
      const image = window.echarts.init(holder, null, { renderer: kind === "svg" ? "svg" : "canvas", width, height });
      try {
        const prepared = prepare(this.options, holder);
        this.timeline?.sync(prepared);
        if (contributions) prepared.grid.top = 120;
        draw(image, { ...singleQuotedFonts(prepared), animation: false });
        if (kind === "svg") {
          const drawing = image.renderToSVGString();
          if (drawing) {
            downloadSvg(composeSvg(drawing, width, height, caption).svg, fileName(caption, "svg"));
          }
          return;
        }
        chart = image.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: token("--surface-raised", "#ffffff") });
      } finally {
        image.dispose();
        holder.remove();
      }
    } else {
      chart = this.instance.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: token("--surface-raised", "#ffffff") });
    }
    framePng(chart, width, height, caption)
      .then((url) => download(url, fileName(caption, "png")))
      .catch(() => download(chart, fileName(caption, "png")));
  }
}

// Печать: строятся и те, до которых не докрутили.
window.addEventListener("beforeprint", () => {
  waiting.forEach((observer, chart) => {
    observer.unobserve(chart);
    waiting.delete(chart);
    chart.mount();
  });
});

// В момент beforeprint ещё могут действовать экранные размеры и цвета.
printMedia.addEventListener("change", () => {
  mounted.forEach((chart) => {
    if (!chart.clientWidth) return;
    if (printMedia.matches) chart.instance.resize();
    chart.redraw();
    // При печати следующего кадра может уже не быть.
    if (printMedia.matches) chart.instance.getZr().flush();
  });
});

matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change", () => {
  mounted.forEach((chart) => chart.redraw());
});

// Перерисовка после смены темы — с задержкой до пересчёта стилей.
onThemeChange(() => window.setTimeout(() => mounted.forEach((chart) => chart.redraw()), 0));

// Подсказка поверх графика закрывается клавишей Esc, не сдвигая указатель (WCAG 1.4.13).
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    mounted.forEach((chart) => {
      chart.instance?.dispatchAction({ type: "hideTip" });
      const legend = chart.timeline && chart.parentElement.querySelector("[data-timeline-controls]");
      if (chart.matches(":hover, :focus-within") || chart === touchChart ||
          legend?.matches(":hover, :focus-within")) {
        chart.clearSelection?.();
      }
    });
    touchChart = null;
  }
});

document.addEventListener("pointerdown", (event) => {
  if (touchChart && !touchChart.contains(event.target)) {
    touchChart.instance?.dispatchAction({ type: "hideTip" });
    touchChart = null;
  }
}, { capture: true, passive: true });

let resizeTimer = null;
window.addEventListener("resize", () => {
  window.clearTimeout(resizeTimer);
  resizeTimer = window.setTimeout(() => mounted.forEach((chart) => chart.fit()), 150);
});

if (!customElements.get("rl-chart")) {
  customElements.define("rl-chart", RegionChart);
}

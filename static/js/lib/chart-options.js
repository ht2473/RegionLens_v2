/* Настройки графиков в браузере: цвета темы, запись чисел языка и раскладка под ширину холста. */

import * as format from "./format.js";
import { printMedia, resolveTokens, token } from "./tokens.js";

// Ширина холста, ниже которой подписи у концов линий заменяет легенда.
const NARROW_CHART = 520;

// Высота одной строки легенды под полем графика и поле над ней.
const LEGEND_ROW = 20;
const LEGEND_PAD = 8;

/** Собрать базовые настройки оформления графика. */
function baseOptions() {
  const motion = !printMedia.matches && !matchMedia("(prefers-reduced-motion: reduce)").matches;
  const duration = (speed) => motion ? parseFloat(token(`--duration-${speed}`, "0ms")) : 0;
  return {
    // Подписи — узким начертанием, подсказка — основным.
    textStyle: {
      fontFamily: token("--font-narrow", "Onest, sans-serif"),
      fontSize: 12,
      color: token("--text-secondary", "#4a5a70"),
    },
    grid: { left: 8, right: 16, top: 24, bottom: 8, containLabel: true },
    color: [1, 2, 3, 4, 5, 6, 7, 8].map((index) => token(`--series-${index}`)),
    tooltip: {
      className: "chart-tooltip",
      transitionDuration: duration("fast") / 1000,
      backgroundColor: token("--surface-overlay", "#ffffff"),
      borderColor: token("--border-subtle", "#e1e7f0"),
      borderWidth: 1,
      padding: [8, 12],
      // Подсказка удерживается внутри поля графика.
      confine: true,
      // На подсказку можно навести указатель — она не исчезает (WCAG 1.4.13); закрывается
      // клавишей Esc (elements/chart.js).
      enterable: true,
      // Длинные названия рядов переносятся.
      extraCssText: "white-space: normal; overflow-wrap: anywhere;",
      textStyle: {
        fontFamily: token("--font-sans", "Onest, sans-serif"),
        color: token("--text-primary", "#0e1726"),
        fontSize: 12,
      },
    },
    animation: motion,
    animationDuration: duration("slow"),
    animationDurationUpdate: duration("normal"),
    animationEasingUpdate: "cubicOut",
    animationEasing: "cubicOut",
  };
}

/** Настройки оси значений с сеткой слабого контраста. */
function valueAxis() {
  return {
    type: "value",
    axisLine: { show: false },
    axisTick: { show: false },
    splitLine: {
      lineStyle: { color: token("--border-subtle", "#e1e7f0"), type: "dashed" },
    },
    axisLabel: { color: token("--text-muted", "#7a8aa0") },
  };
}

/** Настройки оси категорий. */
function categoryAxis(data) {
  return {
    type: "category",
    data: data,
    axisLine: { lineStyle: { color: token("--border-strong", "#c7d2e1") } },
    axisTick: { show: false },
    axisLabel: { color: token("--text-muted", "#7a8aa0") },
  };
}

/**
 * Соединить базовые настройки с серверными: словари — вглубь, списки — целиком.
 *
 * @param {object} base базовые настройки оформления
 * @param {object} extra настройки, пришедшие с сервера
 * @returns {object} соединённые настройки
 */
function merge(base, extra) {
  const isPlain = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

  if (!isPlain(base) || !isPlain(extra)) {
    return extra === undefined ? base : extra;
  }

  const result = Object.assign({}, base);
  Object.keys(extra).forEach((key) => {
    result[key] =
      isPlain(base[key]) && isPlain(extra[key]) ? merge(base[key], extra[key]) : extra[key];
  });
  return result;
}

/**
 * Прикинуть по длине названий, во сколько строк уложится легенда: место под неё
 * библиотека не резервирует.
 *
 * @param {string[]} names названия рядов
 * @param {number} width ширина холста
 * @param {number} [cap] наибольшая ширина подписи одного ряда
 * @returns {number} число строк
 */
function legendRows(names, width, cap = 150) {
  // Значок с отступом до подписи, промежуток между рядами и средняя ширина
  // знака подписи кеглем 12.
  const ICON = 22;
  const GAP = 14;
  const GLYPH = 6.6;

  let rows = 1;
  let line = 0;
  names.forEach((name) => {
    const item = ICON + Math.min(name.length * GLYPH, cap) + GAP;
    if (line > 0 && line + item > width) {
      rows += 1;
      line = item;
    } else {
      line += item;
    }
  });
  return rows;
}

/**
 * Переложить график под узкий холст: подписи у концов линий — в легенду снизу.
 *
 * @param {object} prepared настройки, уже приведённые к теме
 * @param {HTMLElement} element холст
 * @returns {object} те же настройки, переложенные под узкий холст
 */
function reflow(prepared, element) {
  const series = prepared.series || [];
  // В легенде — только ряды, подписанные у конца: без служебных рядов коридора.
  const named = series
    .filter((entry) => entry && entry.endLabel && entry.endLabel.show)
    .map((entry) => {
      entry.endLabel = Object.assign({}, entry.endLabel, { show: false });
      return entry.name;
    });

  if (!named.length) {
    return prepared;
  }
  if (element?.hasAttribute?.("data-inspect-timeline")) {
    prepared.grid = { ...prepared.grid, right: 16 };
    return prepared;
  }

  const rows = legendRows(named, element.clientWidth);

  prepared.legend = merge(prepared.legend || {}, {
    show: true,
    data: named,
    // Легенда переносится по строкам, а не листается.
    type: "plain",
    top: "auto",
    bottom: 0,
    // Легенда — ключ к цветам, не переключатель рядов.
    selectedMode: false,
    textStyle: { width: 150, overflow: "truncate" },
  });

  const grid = prepared.grid || {};
  prepared.grid = Object.assign({}, grid, {
    right: 16,
    bottom: (typeof grid.bottom === "number" ? grid.bottom : 8) + LEGEND_PAD + rows * LEGEND_ROW,
  });

  return prepared;
}

// Наибольшая ширина подписи ряда в легенде над графиком (как textStyle.width у сервера).
const LEGEND_LABEL = 240;

/**
 * Развернуть листаемую легенду в строки и опустить поле графика на их высоту.
 *
 * @param {object} prepared настройки, уже приведённые к теме
 * @param {HTMLElement} element холст
 * @returns {object} те же настройки с легендой в строки
 */
function unscroll(prepared, element) {
  const legend = prepared.legend;
  if (!legend || legend.show === false || legend.type !== "scroll" || !element || !element.clientWidth) {
    return prepared;
  }
  const names = (legend.data || (prepared.series || []).map((entry) => entry && entry.name))
    .map((entry) => (entry && typeof entry === "object" ? entry.name : entry))
    .filter(Boolean);
  const rows = legendRows(names, element.clientWidth, LEGEND_LABEL);
  prepared.legend = Object.assign({}, legend, { type: "plain" });
  const grid = prepared.grid;
  if (rows > 1 && grid && !Array.isArray(grid) && typeof grid.top === "number") {
    prepared.grid = Object.assign({}, grid, { top: grid.top + (rows - 1) * LEGEND_ROW });
  }
  return prepared;
}

/**
 * Разложить точки в пикселях. Ширина оси отличается от ширины холста, а границы
 * шкалы библиотека округляет, поэтому берём координаты уже построенной оси.
 * Горизонталь не трогаем. По вертикали выбираем ближайший свободный сдвиг.
 */
function swarm(chart, series) {
  const placed = [];
  const points = series.data.map((item) => ({
    item,
    x: chart.convertToPixel({ xAxisIndex: 0 }, item.value[0]),
    radius: ((item.symbolSize ?? series.symbolSize) +
      (item.itemStyle.borderWidth ?? series.itemStyle.borderWidth)) / 2,
    // Сокращение территории должно помещаться целиком, в том числе у края оси.
    labelWidth: item.label ? item.label.fontSize * item.label.formatter.length : 0,
  }));
  // Отмеченные регионы размещаем у края группы, подпись направляем наружу.
  points.sort((a, b) => Number(!!a.labelWidth) - Number(!!b.labelWidth) || a.x - b.x);
  let reach = 0;
  for (const { item, x, radius, labelWidth } of points) {
    if (labelWidth) {
      const nearby = placed.filter((p) => Math.abs(x - p.x) < labelWidth / 2 + p.halfWidth + 2);
      const above = Math.max(0, ...nearby.map((p) => p.top + radius + 1));
      const below = Math.min(0, ...nearby.map((p) => p.bottom - radius - 1));
      const y = above <= -below ? above : below;
      const space = item.label.fontSize + item.label.distance + 3;
      item.label.position = y < 0 ? "bottom" : "top";
      item.value[1] = y;
      placed.push({
        x, halfWidth: labelWidth / 2,
        top: y + radius + (y < 0 ? 0 : space),
        bottom: y - radius - (y < 0 ? space : 0),
      });
      reach = Math.max(reach, Math.abs(y) + radius + space);
      continue;
    }
    const blocked = [];
    for (const point of placed) {
      const distance = radius + point.radius + 1;
      const dx = x - point.x;
      if (dx >= distance) continue;
      const rise = Math.sqrt(distance ** 2 - dx ** 2);
      blocked.push([point.y - rise, point.y + rise]);
    }
    const candidates = [0, ...blocked.flat()].sort((a, b) => Math.abs(a) - Math.abs(b));
    const y = candidates.find((c) => blocked.every(([bottom, top]) => c <= bottom || c >= top));
    placed.push({ x, y, radius, top: y + radius, bottom: y - radius, halfWidth: radius });
    item.value[1] = y;
    reach = Math.max(reach, Math.abs(y) + radius);
  }
  return reach + 4;
}

/** У полосы точек окончательная высота зависит от плотности регионов на оси. */
export function draw(chart, prepared, replace = false) {
  const spec = prepared.swarm;
  delete prepared.swarm;
  const series = spec && prepared.series?.[spec.series];
  if (!series?.data?.length) {
    chart.setOption(prepared, replace);
    return;
  }
  const element = chart.getDom();
  if (chart.getWidth() !== element.clientWidth) chart.resize();
  chart.setOption({ ...prepared, animation: false }, replace);
  const reach = swarm(chart, series);
  const grid = prepared.grid;
  // Запас под деления и единицу измерения.
  const height = Math.ceil(2 * reach + grid.top + grid.bottom + 44);
  element.style.height = `${Math.max(height, 140)}px`;
  chart.resize({ height: "auto" });
  chart.setOption({ yAxis: { min: -reach, max: reach }, series: prepared.series });
}

/**
 * Покрасить текст компонентов маркерами темы: легенду, названия осей и подписи шкалы
 * ECharts рисует своим серым, в тёмной теме он почти сливается с карточкой.
 *
 * @param {object} prepared настройки, уже приведённые к теме
 * @returns {object} те же настройки с цветами текста
 */
function paintText(prepared) {
  const text = token("--text-secondary", "#534d46");
  const muted = token("--text-muted", "#635b52");
  const faint = token("--border-strong", "#d5c9b6");
  const each = (value, paint) => (Array.isArray(value) ? value.map(paint) : paint(value));

  if (prepared.legend) {
    prepared.legend = each(prepared.legend, (legend) =>
      merge(
        {
          textStyle: { color: text },
          inactiveColor: faint,
          pageTextStyle: { color: muted },
          pageIconColor: text,
          pageIconInactiveColor: faint,
        },
        legend,
      ),
    );
  }
  ["xAxis", "yAxis"].forEach((name) => {
    if (prepared[name]) {
      prepared[name] = each(prepared[name], (axis) =>
        axis ? merge({ nameTextStyle: { color: muted }, axisLabel: { color: muted } }, axis) : axis,
      );
    }
  });
  if (prepared.visualMap) {
    prepared.visualMap = each(prepared.visualMap, (scale) => merge({ textStyle: { color: text } }, scale));
  }
  return prepared;
}

/** Выбрать контрастную подпись для промежуточного оттенка непрерывной шкалы. */
function paintMatrixLabels({ visualMap, series }) {
  const { min, max, inRange, seriesIndex } = visualMap;
  const dark = token("--plot-dark");
  const light = token("--plot-light");
  const linear = (channel) => {
    const value = channel / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  for (const cell of series[seriesIndex].data) {
    const position = (cell.value[2] - min) / (max - min);
    const fill = window.echarts.color.lerp(position, inRange.color);
    const [red, green, blue] = window.echarts.color.parse(fill).map(linear);
    const luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue;
    // При яркости 0,179 белый и чёрный дают одинаковый контраст.
    cell.label.color = luminance > 0.179 ? dark : light;
  }
}

/** Тесно ли холсту для подписей у концов линий. */
export function isNarrow(element) {
  return Boolean(element) && element.clientWidth > 0 && element.clientWidth < NARROW_CHART;
}

/** Разместить длинные подписи аналитических графиков на узком экране. */
function compactAnalytics(prepared, element) {
  const layout = element?.dataset.chartLayout;
  if (!layout) {
    return;
  }
  const narrow = isNarrow(element);
  element.toggleAttribute("data-chart-compact", narrow);
  if (layout === "waterfall") {
    const width = element.clientWidth;
    const labelWidth = Math.min(290, Math.floor(width * 0.34));
    const longestValue = Math.max(0, ...prepared.series[1].data.map((bar) => bar.label.formatter.length));
    Object.assign(prepared.grid, {
      left: labelWidth + 12,
      right: Math.min(Math.floor(width * 0.36), Math.max(72, longestValue * 7 + 12)),
      containLabel: false,
    });
    Object.assign(prepared.yAxis.axisLabel, { width: labelWidth, overflow: "truncate", interval: 0 });
    prepared.tooltip.formatter = ({ name, data }) => {
      const readout = document.createElement("span");
      readout.className = "chart-tooltip__readout";
      readout.append(name, document.createElement("br"), data.label.formatter);
      return readout;
    };
    return;
  }
  if (layout === "contributions") {
    prepared.yAxis.axisLabel.width = Math.min(290, Math.floor(element.clientWidth * 0.42));
    prepared.grid = { top: 8, left: 0, right: 12, bottom: 8, containLabel: true };
    prepared.legend.show = false;
    return;
  }
  if (!narrow) {
    return;
  }
  if (layout === "districts") {
    prepared.yAxis.inverse = true;
    prepared.yAxis.axisLabel = {
      fontSize: 12, lineHeight: 16, interval: 0, overflow: "break",
      width: Math.floor(element.clientWidth * 0.43),
    };
    prepared.xAxis.splitNumber = 3;
  } else if (layout === "matrix") {
    [prepared.xAxis, prepared.yAxis].forEach((axis, offset) => {
      axis.axisLabel = { fontSize: 12, interval: 0, formatter: (_value, index) => String(index + 1 + offset) };
    });
    const cellWidth = (element.clientWidth - 48) / prepared.xAxis.data.length;
    prepared.series[0].label = { ...prepared.series[0].label, fontSize: 12, show: cellWidth >= 30 };
  } else if (layout === "pair") {
    prepared.xAxis.name = "X";
    prepared.yAxis.name = "Y";
    prepared.xAxis.axisLabel = { ...prepared.xAxis.axisLabel, hideOverlap: true };
  }
}

function timeBreaks(options) {
  if (options.xAxis?.type !== "category") {
    return [];
  }
  return (options.series || []).flatMap((series) => (series?.markLine?.data || []).filter(
    (mark) => /^\d{4}$/.test(mark?.xAxis) && mark.label?.show !== false,
  ));
}

/** Годы подписанных разрывов, без метки выбранного года. */
export function chartBreakYears(options) {
  return [...new Set(timeBreaks(options).map((mark) => String(mark.xAxis)))].sort();
}

/** Подписи соседних границ могут пересечься и на широкой, но длинной шкале. */
export function separateBreakLabels(options, element) {
  const years = chartBreakYears(options);
  if (!element || !years.length) return false;
  if (isNarrow(element)) return true;
  if (years.length < 2) return false;
  const periods = options.xAxis.data.map(String);
  // Внутренние поля, подписи вертикальной оси, четыре цифры и пробел.
  const width = element.clientWidth - (Number(options.grid?.left) || 0)
    - (Number(options.grid?.right) || 0) - 48;
  const step = width / Math.max(1, periods.length - 1);
  const positions = years.map((year) => periods.indexOf(year)).filter((i) => i >= 0);
  return positions.some((x, i) => i > 0 && Math.abs(x - positions[i - 1]) * step < 36);
}

export function breakCaption(options) {
  return `${document.body.dataset.chartBreakLabel} ${chartBreakYears(options).join(", ")}.`;
}

/** В файлах нет подписи из HTML, поэтому оставляем годы внутри самого рисунка. */
function placeBreakLabels(prepared, options, element) {
  if (!separateBreakLabels(options, element)) return;
  timeBreaks(prepared).forEach((mark) => { mark.label = { ...mark.label, show: false }; });
  if (element.matches("rl-chart")) return;
  prepared.grid.bottom = (Number(prepared.grid.bottom) || 0) + 24;
  Object.assign(prepared.xAxis, {
    name: [prepared.xAxis.name, breakCaption(options)].filter(Boolean).join(" · "),
    nameLocation: "middle",
    nameGap: 32,
    nameTextStyle: { color: token("--text-secondary"), fontSize: 12 },
  });
}

/**
 * Подготовить настройки к отрисовке: цвета темы и запись чисел по языку страницы.
 *
 * @param {object} options настройки, пришедшие с сервера
 * @param {HTMLElement} [element] контейнер: по его ширине выбирается раскладка
 * @returns {object} настройки, готовые к передаче библиотеке
 */
export function prepare(options, element) {
  const prepared = merge(baseOptions(), resolveTokens(options));
  if (element?.dataset.chartLayout === "matrix") paintMatrixLabels(prepared);

  // Общее оформление рядов, помеченных seriesTemplate, — одним образцом с сервера.
  if (prepared.seriesTemplate) {
    const template = prepared.seriesTemplate;
    prepared.series = (prepared.series || []).map((entry) => {
      if (!entry || !entry.seriesTemplate) {
        return entry;
      }
      const own = Object.assign({}, entry);
      delete own.seriesTemplate;
      return merge(template, own);
    });
    delete prepared.seriesTemplate;
  }
  for (const series of prepared.series || []) {
    if (series && Object.hasOwn(series, "valueLabelDigits")) {
      const digits = series.valueLabelDigits;
      series.label.formatter = ({ value }) => value == null ? "" : format.number(value, digits);
      delete series.valueLabelDigits;
    }
  }
  if (prepared.tooltip?.trigger !== "item" && prepared.series?.some((part) => part.segmentGroup != null)) {
    const precision = element?.parentElement?.querySelector("[data-timeline-controls]")?.dataset.precision;
    // В подсказке одна строка на показатель независимо от числа разрывов.
    prepared.tooltip.formatter = (points) => {
      const shown = new Map();
      for (const point of points) {
        const part = prepared.series[point.seriesIndex];
        if (!part.triggerLineEvent) continue;
        const key = part.segmentGroup ?? point.seriesIndex;
        if (!shown.has(key) || point.data != null) shown.set(key, point);
      }
      const node = document.createElement("div");
      node.textContent = points[0]?.axisValueLabel || "";
      for (const point of shown.values()) {
        const row = document.createElement("div");
        const value = precision ? format.number(point.data, Number(precision)) : format.auto(point.data);
        row.textContent = point.seriesName + " · " + value;
        node.append(row);
      }
      return node;
    };
  }
  if (prepared.lagReadout) {
    const { years, targetYear, label, missing } = prepared.lagReadout;
    prepared.tooltip.formatter = (points) => {
      const point = points[0];
      if (!point) return "";
      const period = label.replace("{x}", years[point.dataIndex]).replace("{y}", targetYear);
      return `${period}\n${point.value == null ? missing : format.number(point.value, 3)}`;
    };
    delete prepared.lagReadout;
  }

  // Оси — здесь: цвета из переменных темы, разряды — по языку страницы.
  ["xAxis", "yAxis"].forEach((name) => {
    const single = !Array.isArray(prepared[name]);
    const axes = single ? [prepared[name]] : prepared[name];
    const styled = axes.map((axis) => {
      if (!axis) {
        return axis;
      }
      if (axis.type === "value") {
        const labelled = merge(axis, { axisLabel: { formatter: (value) => format.axis(value) } });
        return merge(valueAxis(), labelled);
      }
      if (axis.type === "category") {
        return merge(categoryAxis(axis.data), axis);
      }
      return axis;
    });
    prepared[name] = single ? styled[0] : styled;
  });

  if (prepared.tooltip && prepared.tooltip.valueFormatter === null) {
    prepared.tooltip.valueFormatter = (value) => format.auto(value);
  } else if (prepared.tooltip && prepared.tooltip.valueFormatter === undefined) {
    prepared.tooltip.valueFormatter = format.exact;
  }
  if (
    prepared.tooltip && element?.matches?.("rl-chart") &&
    matchMedia("(hover: none) and (pointer: coarse)").matches
  ) {
    prepared.tooltip.triggerOn ??= "click";
    for (const series of prepared.series || []) {
      if (series?.type === "scatter" && series.emphasis?.focus === "series") {
        series.emphasis.focus = "none";
      }
    }
  }

  // Соответствие линий территориям и поля выбора щелчком библиотеке не передаются.
  delete prepared.territories;
  delete prepared.pick;
  delete prepared.scatterWindow;

  unscroll(prepared, element);
  compactAnalytics(prepared, element);
  placeBreakLabels(prepared, options, element);
  if (isNarrow(element)) {
    reflow(prepared, element);
    const axis = prepared.xAxis;
    if (axis?.type === "value" || axis?.type === "log") {
      axis.splitNumber ??= 4;
      axis.axisLabel = { ...axis.axisLabel, hideOverlap: true };
    }
    if (axis?.type === "category" && prepared.yAxis?.type === "value") {
      axis.axisLabel = { ...axis.axisLabel, hideOverlap: true };
      if (axis.data?.some((period) => String(period).length > 13)) {
        prepared.grid.right = Math.max(prepared.grid.right || 0, 54);
      }
    }
  }
  return paintText(prepared);
}

let measureFixed = false;

/**
 * Поправить оценку ширины букв при переносе подписей.
 *
 * ECharts 6 оценивает любую нелатинскую букву шириной «国»; образцом берётся русская «н».
 *
 * @param {object} echarts библиотека графиков
 */
export function fixTextMeasure(echarts) {
  if (measureFixed || typeof echarts.setPlatformAPI !== "function") {
    return;
  }
  measureFixed = true;
  const context = document.createElement("canvas").getContext("2d");
  let currentFont = "";
  echarts.setPlatformAPI({
    measureText(text, font) {
      const wanted = font || "12px sans-serif";
      if (wanted !== currentFont) {
        context.font = wanted;
        currentFont = wanted;
      }
      return context.measureText(text === "国" ? "н" : text);
    },
  });
}

/* --- Текстовая замена: описание графика по настройкам -------------------------------
   Холст программы чтения с экрана не читают. Короткая подпись — заголовок графика,
   длинное описание — по данным (W3C WAI, «Complex images»): у линий и столбцов — первое
   и последнее значение, у полосы точек — крайние, у облака точек — их число и оси. */

// Линий, о которых говорится поимённо; об остальных — только их число.
const NAMED_LINES = 6;
// Столбцов одного ряда без названия (вклад округов), перечисляемых поимённо.
const NAMED_BARS = 12;

/** Слова описания — из разметки страницы, на её языке. */
export function describeWords() {
  const data = document.body.dataset;
  return {
    chart: data.chartLabel || "График",
    lines: data.chartLines || "Линий всего",
    points: data.chartPoints || "Точек",
    total: data.chartTotal || "Всего значений",
    lowest: data.chartLowest || "наименьшее",
    highest: data.chartHighest || "наибольшее",
    across: data.chartAcross || "по горизонтали",
    up: data.chartUp || "по вертикали",
  };
}

/** Число описания: малые доли («вклад 0,0012») — с четырьмя знаками, иначе «0,00». */
function figure(value) {
  if (value === 0) {
    return format.number(0, 0);
  }
  return Math.abs(value) < 0.1 ? format.number(value, 4) : format.auto(value);
}

/** Значение точки: число, {value}, [x, y] или {value: [x, y]}; ``index`` — координата пары. */
function valueOf(item, index = 0) {
  const raw = item !== null && typeof item === "object" && !Array.isArray(item) ? item.value : item;
  const value = Array.isArray(raw) ? raw[index] : raw;
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function asList(value) {
  if (Array.isArray(value)) {
    return value;
  }
  return value ? [value] : [];
}

/** Ось категорий (годы, названия) — та, у которой есть подписи делений. */
function categories(options) {
  const axes = [...asList(options.xAxis), ...asList(options.yAxis)];
  const found = axes.find((axis) => axis && axis.type === "category" && Array.isArray(axis.data));
  return found ? found.data.map((item) => (item && typeof item === "object" ? item.value : item)) : null;
}

/** Ряды, которые видит человек: служебные (коридор, подложка) — без названия или «тихие». */
function visibleSeries(options) {
  return asList(options.series).filter(
    (series) => series && series.name && !series.silent && Array.isArray(series.data),
  );
}

/** Отрезки одного ряда остаются одной строкой в описании и в выборе периода. */
export function joinSegments(series) {
  const joined = new Map();
  for (const part of series) {
    if (part.segmentGroup == null) {
      joined.set(part, part);
      continue;
    }
    const id = part.segmentGroup;
    if (!joined.has(id)) joined.set(id, { ...part, data: part.data.slice() });
    else part.data.forEach((value, i) => {
      if (value != null) joined.get(id).data[i] = value;
    });
  }
  return [...joined.values()];
}

function describeLines(series, labels, text) {
  const parts = [];
  series.slice(0, NAMED_LINES).forEach((line) => {
    const filled = line.data
      .map((item, index) => [index, valueOf(item)])
      .filter(([, value]) => value !== null);
    if (!filled.length) {
      return;
    }
    const [firstIndex, first] = filled[0];
    const [lastIndex, last] = filled[filled.length - 1];
    const start = `${labels[firstIndex] ?? ""} — ${figure(first)}`.trim();
    parts.push(
      firstIndex === lastIndex
        ? `${line.name}: ${start}`
        : `${line.name}: ${start}, ${labels[lastIndex] ?? ""} — ${figure(last)}`,
    );
  });
  if (series.length > NAMED_LINES) {
    parts.push(`${text.lines}: ${series.length}`);
  }
  return parts;
}

function describePoints(options, series, text) {
  const points = series.data.filter((item) => valueOf(item, 0) !== null);
  if (!points.length) {
    return [];
  }
  const parts = [`${text.points}: ${points.length}`];
  const vertical = asList(options.yAxis)[0] || {};
  if (vertical.show === false) {
    // Полоса точек: значение — по горизонтали; крайние — поимённо.
    const sorted = [...points].sort((a, b) => valueOf(a, 0) - valueOf(b, 0));
    const name = (item) => (item && item.name ? ` (${item.name})` : "");
    const low = sorted[0];
    const high = sorted[sorted.length - 1];
    parts.push(`${text.lowest} — ${figure(valueOf(low, 0))}${name(low)}`);
    parts.push(`${text.highest} — ${figure(valueOf(high, 0))}${name(high)}`);
    return parts;
  }
  const across = (asList(options.xAxis)[0] || {}).name;
  if (across) {
    parts.push(`${text.across} — ${across}`);
  }
  if (vertical.name) {
    parts.push(`${text.up} — ${vertical.name}`);
  }
  return parts;
}

function describeBars(bars, labels, text) {
  const parts = bars.data
    .map((item, index) => [labels[index], valueOf(item)])
    .filter(([label, value]) => label !== undefined && value !== null)
    .map(([label, value]) => `${label} — ${figure(value)}`);
  if (parts.length > NAMED_BARS) {
    return [...parts.slice(0, NAMED_BARS), `${text.total}: ${parts.length}`];
  }
  return parts;
}

/** Описание графика по его настройкам; без понятных данных — только подпись. */
export function describe(options) {
  const text = describeWords();
  const series = visibleSeries(options);
  const labels = categories(options);
  // Полоса и облако точек бывают и без названия ряда.
  const scatter = asList(options.series).find(
    (item) => item && item.type === "scatter" && !item.silent && Array.isArray(item.data),
  );
  if (scatter) {
    return describePoints(options, scatter, text);
  }
  if (!labels) {
    return [];
  }
  const lines = series.filter((item) => item.type === "line" || item.type === "bar");
  if (lines.length) {
    return describeLines(joinSegments(lines), labels, text);
  }
  // Один ряд столбцов без названия: каждая категория — со своим значением.
  const bars = asList(options.series).filter(
    (item) => item && item.type === "bar" && Array.isArray(item.data),
  );
  return bars.length === 1 ? describeBars(bars[0], labels, text) : [];
}

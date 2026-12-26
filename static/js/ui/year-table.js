/* Годовая таблица: поиск, отмеченные регионы и история отдельной строки. */

const selector = "[data-year-table]";
const narrow = window.matchMedia("(max-width: 767px)");
const nameKey = (name) => name.toLowerCase().replaceAll("ё", "е").trim();
const bound = new WeakSet();
let prior = null;

// Ширина меняется и после первой отрисовки, когда загрузились шрифты или появился
// вертикальный скроллбар. Держим правый край, пока пользователь сам не ушёл влево.
function yearNavigation(section, wrapper, table) {
  const pager = section.querySelector("[data-year-pager]");
  const range = pager.querySelector("[data-year-range]");
  const back = pager.querySelector('[data-year-step="-1"]');
  const next = pager.querySelector('[data-year-step="1"]');
  const jump = pager.querySelector("[data-year-jump]");
  const [frozen, ...years] = table.tHead.rows[0].cells;
  let follow = true;

  // Заполняем окно целым числом столбцов. Иначе под закреплённым названием
  // региона может скрыться первая цифра, а остаток выглядит как полное число.
  function sizeColumns() {
    table.style.removeProperty("--year-width");
    if (!section.hasAttribute("data-all-years") || wrapper.scrollWidth <= wrapper.clientWidth + 1) return;
    const available = wrapper.clientWidth - frozen.getBoundingClientRect().width;
    const widest = Math.max(...years.map(cell => cell.getBoundingClientRect().width));
    if (available <= 0 || !widest) return;
    const count = Math.max(1, Math.floor(available / widest));
    table.style.setProperty("--year-width", Math.max(widest, available / count) + "px");
  }

  function visible() {
    const left = frozen.getBoundingClientRect().right;
    const right = wrapper.getBoundingClientRect().left + wrapper.clientLeft + wrapper.clientWidth;
    return years.filter((cell) => {
      const rect = cell.getBoundingClientRect();
      return rect.width && rect.left >= left - 1 && rect.right <= right + 1;
    });
  }

  function update() {
    const end = wrapper.scrollWidth - wrapper.clientWidth;
    const wide = section.hasAttribute("data-all-years") && end > 1;
    wrapper.toggleAttribute("data-year-wide", wide);
    pager.hidden = !wide;
    if (!wide) return;
    if (follow) wrapper.scrollLeft = end;
    const shown = visible();
    range.textContent = [...new Set([shown[0], shown.at(-1)])]
      .filter(Boolean).map(cell => cell.dataset.columnYear).join("–");
    back.disabled = wrapper.scrollLeft < 1;
    next.disabled = jump.disabled = wrapper.scrollLeft >= end - 1;
  }

  // Двигаемся к соседней целой колонке, даже если крайняя видна лишь частично.
  function step(direction) {
    const left = frozen.getBoundingClientRect().right;
    const right = wrapper.getBoundingClientRect().left + wrapper.clientLeft + wrapper.clientWidth;
    const earlier = direction < 0;
    const cell = earlier
      ? years.findLast(item => item.getBoundingClientRect().left < left - 1)
      : years.find(item => item.getBoundingClientRect().right > right + 1);
    if (!cell) return;
    const box = cell.getBoundingClientRect();
    follow = false;
    wrapper.scrollLeft += earlier ? Math.floor(box.left - left) : Math.ceil(box.right - right);
    update();
  }

  function latest() {
    follow = true;
    sizeColumns();
    update();
  }
  back.addEventListener("click", () => step(-1));
  next.addEventListener("click", () => step(1));
  jump.addEventListener("click", latest);
  let previous = 0;
  wrapper.addEventListener("scroll", () => {
    if (wrapper.scrollLeft === previous) return;
    previous = wrapper.scrollLeft;
    follow = previous >= wrapper.scrollWidth - wrapper.clientWidth - 1;
    update();
  });
  let width = 0;
  function fit() {
    if (!wrapper.isConnected) return;
    width = wrapper.clientWidth;
    sizeColumns();
    update();
  }
  // Изменение ширины столбцов внутри наблюдателя запускает повторный замер в WebKit.
  let frame = null;
  const observer = new ResizeObserver(() => {
    if (frame !== null) return;
    frame = requestAnimationFrame(() => {
      frame = null;
      if (!wrapper.isConnected) return;
      if (wrapper.clientWidth !== width) fit();
      else update();
    });
  });
  document.fonts.ready.then(fit);
  observer.observe(wrapper);
  observer.observe(table);
  return latest;
}

function bindDialog(section, wrapper, latest, restore) {
  const frame = section.querySelector(".year-table-frame");
  const opener = section.querySelector("[data-year-open]");
  const dialog = section.querySelector(".year-dialog");
  opener.hidden = false;
  function expand() {
    const top = wrapper.scrollTop;
    section.dataset.returnTop = restore?.returnTop ?? String(section.getBoundingClientRect().top);
    section.style.minHeight = section.offsetHeight + "px";
    delete dialog.dataset.closing;
    dialog.append(frame);
    dialog.showModal();
    wrapper.scrollTop = top;
    latest();
  }
  opener.addEventListener("click", expand);
  // В поле поиска Chromium перехватывает Esc для очистки. Отбор при выходе сохраняем.
  dialog.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && event.target.matches("[data-year-search]")) {
      event.preventDefault();
      // До следующего кадра может прийти ответ на смену года.
      dialog.dataset.closing = "";
      event.target.blur();
      // Даём WebKit отрисовать отфильтрованные строки до переноса таблицы из окна.
      requestAnimationFrame(() => requestAnimationFrame(() => {
        if (dialog.isConnected && dialog.open) dialog.close();
      }));
    }
  });
  dialog.addEventListener("close", () => {
    if (!section.isConnected) return;
    const top = wrapper.scrollTop;
    dialog.after(frame);
    section.style.removeProperty("min-height");
    wrapper.scrollTop = top;
    latest();
    opener.focus({ preventScroll: true });
    const offset = Number(section.dataset.returnTop);
    delete section.dataset.returnTop;
    window.scrollBy({ top: section.getBoundingClientRect().top - offset, behavior: "instant" });
  });
  if (restore) {
    requestAnimationFrame(() => {
      if (!section.isConnected) return;
      expand();
      wrapper.scrollTop = restore.top;
      section.querySelector("[data-year-period]")?.focus({ preventScroll: true });
      restore = null;
    });
  }
}

function addHistory(table, row, details) {
  if (!details.open || details.querySelector("dl")) {
    return;
  }
  const periods = table.tHead.rows[0].cells;
  const values = document.createElement("dl");
  [...row.cells].slice(1).forEach((cell, position) => {
    const period = document.createElement("dt");
    const value = document.createElement("dd");
    period.textContent = periods[position + 1].textContent;
    value.append(...[...cell.childNodes].map((node) => node.cloneNode(true)));
    values.append(period, value);
  });
  details.append(values);
}

function bind(section) {
  if (bound.has(section)) {
    return;
  }
  bound.add(section);
  section.setAttribute("data-year-ready", "");
  const wrapper = section.querySelector(".year-table-wrapper");
  const table = wrapper.querySelector("table");
  // У длинной строки отмечаем год в закреплённой шапке. При прокрутке
  // снимаем отметку, чтобы она не указывала на соседнее значение.
  let reading;
  function markYear(event) {
    const cell = event?.target.closest("td");
    const header = cell ? table.tHead.rows[0].cells[cell.cellIndex] : null;
    if (header === reading) return;
    reading?.classList.remove("is-reading");
    header?.classList.add("is-reading");
    reading = header;
  }
  table.addEventListener("pointerover", markYear);
  table.addEventListener("focusin", markYear);
  for (const type of ["pointerleave", "focusout"]) {
    table.addEventListener(type, () => markYear());
  }
  wrapper.addEventListener("scroll", () => markYear());
  const latest = yearNavigation(section, wrapper, table);
  const rows = [...table.tBodies[0].rows];
  const search = section.querySelector("[data-year-search]");
  const chosen = section.querySelector("[data-year-selected]");
  const period = section.querySelector("[data-year-period]");
  const comparison = section.querySelector("[data-year-comparison]");
  const more = section.querySelector("[data-year-mode]");
  const empty = section.querySelector("[data-year-empty]");
  const preferred = section.dataset.yearDefault;
  const defaultMode = preferred === "auto" || !preferred ? null : preferred === "all";
  let explicitMode = prior?.series === section.dataset.series ? prior.full : defaultMode;
  chosen.closest("label").hidden = !rows.some((row) => row.classList.contains("is-selected"));

  function updateTitle() {
    const heading = section.querySelector("#year-table-title");
    const count = rows.filter(row => !row.hidden).length;
    const label = heading.dataset.rowsLabel + " · " + count + " · ";
    const years = [...table.querySelectorAll("thead [data-column-year]")];
    const current = years.filter(cell => cell.matches(".is-current, .is-comparison"));
    heading.querySelector(".year-table-period").textContent =
      label + [years[0], years.at(-1)].map(cell => cell.dataset.columnYear).join("–");
    heading.querySelector(".year-table-current").textContent =
      label + current.map(cell => cell.dataset.columnYear).join(", ");
  }

  function filter() {
    const name = nameKey(search.value);
    let shown = false;
    rows.forEach((row) => {
      row.hidden = (chosen.checked && !row.classList.contains("is-selected")) ||
        !nameKey(row.querySelector("[data-year-name]").textContent).includes(name);
      shown ||= !row.hidden;
    });
    empty.hidden = shown;
    updateTitle();
  }

  function showMode(expanded) {
    section.toggleAttribute("data-all-years", expanded);
    more.setAttribute("aria-expanded", String(expanded));
    more.textContent = expanded ? more.dataset.current : more.dataset.all;
    latest();
  }

  let compared = -1;
  function showComparison() {
    const column = [...table.tHead.rows[0].cells].findIndex(
      (cell) => cell.dataset.columnYear === comparison?.value
    );
    [...table.rows].forEach((row) => {
      row.cells[compared]?.classList.remove("is-comparison");
      if (column > 0) {
        row.cells[column]?.classList.add("is-comparison");
      }
    });
    compared = column;
    updateTitle();
  }

  const query = new URLSearchParams(location.search);
  if (!prior && query.has("table_mode")) {
    explicitMode = query.get("table_mode") === "all";
    search.value = query.get("table_search") || "";
    chosen.checked = query.has("table_selected") && !chosen.closest("label").hidden;
    if (comparison) comparison.value = query.get("table_compare") || "";
  }
  if (prior?.series === section.dataset.series) {
    search.value = prior.search;
    chosen.checked = prior.chosen && !chosen.closest("label").hidden;
    if (comparison && [...comparison.options].some((option) => option.value === prior.comparison)) {
      comparison.value = prior.comparison;
    }
  }
  // Ссылка воспроизводит фильтр, в файл попадают только видимые строки и годы.
  const surface = section.closest("#surface-main");
  const share = surface?.querySelector("#share-view-url");
  const menu = surface?.querySelector("#export-menu");
  const scope = menu?.querySelector("[data-export-scope]");
  // Локальные отборы не создают новую запись истории на каждую букву.
  function tableUrl(href) {
    const url = new URL(href);
    const params = url.searchParams;
    params.set("table_mode", section.hasAttribute("data-all-years") ? "all" : "period");
    for (const [key, value] of Object.entries({
      table_search: search.value.trim(),
      table_compare: comparison?.value,
      table_selected: chosen.checked ? "1" : "",
    })) {
      if (value) params.set(key, value);
      else params.delete(key);
    }
    return url.href;
  }
  function remember() {
    if (section.isConnected) history.replaceState(history.state, "", tableUrl(location.href));
  }
  const updateLinks = () => {
    if (share) share.value = tableUrl(share.value);
    if (!scope) return;
    const codes = rows.filter(row => !row.hidden).map(row => row.dataset.territory);
    const periods = [...table.querySelectorAll("thead [data-column-year]")]
      .filter(cell => section.hasAttribute("data-all-years") || cell.matches(".is-current, .is-comparison"))
      .map(cell => cell.dataset.columnYear);
    const years = periods.length > 2 ? [periods[0], periods.at(-1)].join("–") : periods.join(", ");
    scope.textContent = [scope.dataset.rows + " · " + codes.length, scope.dataset.years + " · " + years].join(" / ");
    menu.querySelector(".export-menu__list").hidden = !codes.length;
    menu.querySelectorAll("a[data-document]").forEach(link => {
      const url = new URL(link.href);
      url.searchParams.set("regions", codes.join(","));
      url.searchParams.set("periods", periods.join(","));
      const year = table.querySelector("thead .is-current")?.dataset.columnYear;
      if (year) url.searchParams.set("year", year);
      link.href = url.href;
    });
  };
  share?.closest("[popover]")?.addEventListener("beforetoggle", updateLinks);
  menu?.addEventListener("beforetoggle", updateLinks);
  showMode(explicitMode ?? !narrow.matches);
  filter();
  showComparison();
  if (prior?.series === section.dataset.series) remember();
  bindDialog(section, wrapper, latest, prior?.series === section.dataset.series && prior.dialog);
  if (prior?.series === section.dataset.series && prior.focusOpener) {
    section.querySelector("[data-year-open]").focus({ preventScroll: true });
  }

  function chooseMode(full) {
    explicitMode = full;
    section.dataset.selectedMode = full ? "all" : "period";
    showMode(full);
    remember();
  }
  if (explicitMode != null) section.dataset.selectedMode = explicitMode ? "all" : "period";
  more.addEventListener("click", () => chooseMode(!section.hasAttribute("data-all-years")));
  comparison?.addEventListener("change", () => {
    showComparison();
    if (comparison.value) chooseMode(false);
    else remember();
  });
  period?.addEventListener("change", () => {
    const rail = document.getElementById("surface-rail");
    const slider = rail?.querySelector("#surface-year");
    if (slider) {
      rail.querySelector('[data-time-play][aria-pressed="true"]')?.click();
      slider.value = period.value;
      slider.dispatchEvent(new Event("input", { bubbles: true }));
      slider.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });
  section.querySelector("[data-year-clear]").addEventListener("click", () => {
    search.value = "";
    chosen.checked = false;
    filter();
    remember();
    search.focus();
  });
  search.addEventListener("input", () => {
    filter();
    remember();
  });
  search.addEventListener("search", filter);
  chosen.addEventListener("change", () => {
    filter();
    remember();
  });
  rows.forEach((row) => {
    const history = row.querySelector("[data-year-history]");
    history.addEventListener("toggle", () => addHistory(table, row, history));
  });
  section.addEventListener("year-table:resize", () => {
    if (explicitMode == null) showMode(!narrow.matches);
  });
}

export function enhance(root = document) {
  root.querySelectorAll(selector).forEach(bind);
  prior = null;
}

export function init() {
  enhance();
  document.body.addEventListener("htmx:beforeSwap", (event) => {
    const target = event.detail.target;
    const table = target?.id === "surface-main" ? target.querySelector(selector) : null;
    const dialog = table?.querySelector(".year-dialog");
    const closing = dialog?.hasAttribute("data-closing");
    prior = table && {
      series: table.dataset.series,
      focusOpener: document.activeElement === table.querySelector("[data-year-open]")
        || (table.hasAttribute("data-return-top") && (closing || !dialog.open)),
      dialog: dialog?.open && !closing
        ? { top: table.querySelector(".year-table-wrapper").scrollTop, returnTop: table.dataset.returnTop }
        : null,
      search: table.querySelector("[data-year-search]").value,
      chosen: table.querySelector("[data-year-selected]").checked,
      comparison: table.querySelector("[data-year-comparison]")?.value,
      full: table.dataset.selectedMode ? table.dataset.selectedMode === "all" : null,
    };
    // Перед заменой холста снимаем модальность со старого окна, пока оно ещё в DOM.
    if (dialog?.open && event.detail.shouldSwap) {
      dialog.close();
    }
  });
  // При смене года окно переносится в новый фрагмент. Снимок промежуточного
  // состояния показывает страницу под ним, а в WebKit мешает быстрому выходу по Esc.
  document.body.addEventListener("htmx:beforeTransition", (event) => {
    if (event.detail.target?.id === "surface-main" && prior?.dialog) {
      event.preventDefault();
    }
  });
  narrow.addEventListener("change", () => {
    document.querySelectorAll(selector).forEach((section) => {
      section.dispatchEvent(new Event("year-table:resize"));
    });
  });
}

/* Годовая таблица: поиск, отмеченные регионы и история отдельной строки. */

const selector = "[data-year-table]";
const narrow = window.matchMedia("(max-width: 767px)");
const nameKey = (name) => name.toLowerCase().replaceAll("ё", "е").trim();
const bound = new WeakSet();
let prior = null;

function showYear(wrapper) {
  const year = wrapper.querySelector("thead .is-current");
  const frozen = wrapper.querySelector("thead th");
  if (year && frozen) {
    wrapper.scrollLeft = year.offsetLeft - frozen.offsetWidth;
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
    if (expanded) {
      showYear(wrapper);
    }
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
    prior = table && {
      series: table.dataset.series,
      search: table.querySelector("[data-year-search]").value,
      chosen: table.querySelector("[data-year-selected]").checked,
      comparison: table.querySelector("[data-year-comparison]")?.value,
      full: table.dataset.selectedMode ? table.dataset.selectedMode === "all" : null,
    };
  });
  narrow.addEventListener("change", () => {
    document.querySelectorAll(selector).forEach((section) => {
      section.dispatchEvent(new Event("year-table:resize"));
    });
  });
}

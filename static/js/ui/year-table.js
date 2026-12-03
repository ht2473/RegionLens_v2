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
  let explicitMode = prior?.series === section.dataset.series ? prior.full : null;
  chosen.closest("label").hidden = !rows.some((row) => row.classList.contains("is-selected"));

  function filter() {
    const name = nameKey(search.value);
    let shown = false;
    rows.forEach((row) => {
      row.hidden = (chosen.checked && !row.classList.contains("is-selected")) ||
        !nameKey(row.querySelector("[data-year-name]").textContent).includes(name);
      shown ||= !row.hidden;
    });
    empty.hidden = shown;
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
  }

  if (prior?.series === section.dataset.series) {
    search.value = prior.search;
    chosen.checked = prior.chosen && !chosen.closest("label").hidden;
    if (comparison && [...comparison.options].some((option) => option.value === prior.comparison)) {
      comparison.value = prior.comparison;
    }
  }
  showMode(explicitMode ?? !narrow.matches);
  filter();
  showComparison();

  function chooseMode(full) {
    explicitMode = full;
    section.dataset.yearMode = full ? "all" : "period";
    showMode(full);
  }
  if (explicitMode != null) section.dataset.yearMode = explicitMode ? "all" : "period";
  more.addEventListener("click", () => chooseMode(!section.hasAttribute("data-all-years")));
  comparison?.addEventListener("change", () => {
    showComparison();
    if (comparison.value) chooseMode(false);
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
  search.addEventListener("input", filter);
  search.addEventListener("search", filter);
  chosen.addEventListener("change", filter);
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
      full: table.dataset.yearMode ? table.dataset.yearMode === "all" : null,
    };
  });
  narrow.addEventListener("change", () => {
    document.querySelectorAll(selector).forEach((section) => {
      section.dispatchEvent(new Event("year-table:resize"));
    });
  });
}

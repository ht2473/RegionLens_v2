/* Автономный просмотр отчёта. Подписи и значения попадают только в текстовые узлы. */
(() => {
  const sections = JSON.parse(document.getElementById("data").textContent);
  const labels = document.getElementById("labels").dataset;
  const main = document.getElementById("report");
  const navigation = document.createElement("select");
  navigation.setAttribute("aria-label", labels.table);
  navigation.add(new Option(labels.short, ""));
  const block = (parent, tag, text, cls) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    parent.append(node);
    return node;
  };
  const norm = text => String(text).toLowerCase().replaceAll("ё", "е").trim();
  const limit = 10;
  const regionFilters = [];
  const unfiltered = document.getElementById("unfiltered");
  const metadata = document.querySelector("header details");
  let printAll = false;
  let previousMeta;
  window.addEventListener("beforeprint", () => {
    if (!metadata || previousMeta != null) return;
    previousMeta = metadata.open;
    metadata.open = true;
  });
  window.addEventListener("afterprint", () => {
    if (previousMeta != null) metadata.open = previousMeta;
    previousMeta = undefined;
    printAll = false;
  });
  unfiltered.addEventListener("click", () => {
    printAll = true;
    window.print();
  });

  // При печати широкой таблицы повторяем подписи по блокам. Пару рядов
  // разворачиваем по вертикали, чтобы годы шли подряд на одном листе.
  function paperTables(root, table, rows) {
    if (table.transpose && rows.length && rows.length <= 3) {
      const result = block(root, "table");
      const head = result.createTHead().insertRow();
      block(head, "th", labels.year);
      rows.forEach(row => block(head, "th", row.label));
      const body = result.createTBody();
      table.periods.forEach((name, i) => {
        const tr = body.insertRow();
        block(tr, "td", name);
        rows.forEach(row => block(tr, "td", row.cells[table.measureIndexes[i]], "number"));
      });
      return;
    }
    const last = table.columns.length - 1;
    const groups = Math.max(1, Math.ceil(last / 6));
    const size = Math.ceil(last / groups);
    for (let group = 0; group < groups; group++) {
      const from = group * size;
      const to = Math.min(last, from + size);
      const result = block(root, "table");
      const addRow = (node, tag, cells) => {
        const tr = node.insertRow();
        block(tr, tag, cells[0]);
        for (let i = from + 1; i <= to; i++) {
          block(tr, tag, cells[i], table.numeric[i] ? "number" : "text");
        }
      };
      addRow(result.createTHead(), "th", table.columns);
      const body = result.createTBody();
      rows.forEach(row => addRow(body, "td", row.cells));
    }
  }

  function track(parent, value, low, high) {
    const axis = block(parent, "span", null, "track");
    axis.setAttribute("aria-hidden", "true");
    if (!Number.isFinite(value)) {
      axis.classList.add("missing");
      return;
    }
    const span = high - low || 1;
    const origin = -low / span * 100;
    block(axis, "b").style.left = origin + "%";
    const mark = block(axis, "i");
    if (value === 0) mark.className = "zero";
    else if (value < 0) mark.className = "negative";
    mark.style.left = (Math.min(0, value) - low) / span * 100 + "%";
    if (value) mark.style.width = Math.abs(value) / span * 100 + "%";
  }

  function visual(table, title, section, container) {
    const article = document.getElementById("visual").content.firstElementChild.cloneNode(true);
    const find = selector => article.querySelector(selector);
    const id = "part-" + navigation.length;
    article.id = id;
    article.tabIndex = -1;
    const caption = section.tables.length > 1 && section.heading && section.heading !== title
      ? section.heading + " · " + title : section.heading || title;
    navigation.add(new Option(navigation.length + ". " + caption, id));
    const heading = find("h3");
    heading.textContent = title;
    heading.hidden = title === document.querySelector("h1").textContent ||
      title === section.heading || document.querySelector("h1").textContent.includes(title);
    article.setAttribute("aria-label", caption);
    find(".note").textContent = table.note;
    const period = find("select");
    const sort = find(".sort");
    const search = find("input");
    const more = find(".more");
    const bars = find(".bars");
    const full = find("table");
    const head = full.createTHead().insertRow();
    const columnStyle = (index) => table.numeric[index] ? "number" : "text";
    table.columns.forEach((name, i) => { block(head, "th", name, columnStyle(i)).scope = "col"; });
    const body = full.createTBody();
    // Шкала не меняется вместе с периодом и поиском.
    let minimum = 0;
    let maximum = 0;
    for (const [id, row] of table.data.entries()) {
      row.id = String(id);
      for (const value of row.values) {
        if (!Number.isFinite(value)) continue;
        minimum = Math.min(minimum, value);
        maximum = Math.max(maximum, value);
      }
    }
    table.periods.forEach((name, i) => period.add(new Option(name, String(i))));
    period.closest("label").hidden = period.length < 2;
    const plain = period.length === 0;
    sort.closest("label").hidden = plain;
    find(".numbers").open = plain;
    const requested = table.periods.indexOf(table.initialPeriod);
    const initial = requested < 0 ? period.length - 1 : requested;
    period.selectedIndex = initial;
    let expanded = false;
    let filtered = [];

    function renderTable() {
      body.replaceChildren();
      if (!find(".numbers").open) return;
      for (const row of filtered) {
        const tr = body.insertRow();
        row.cells.forEach((text, i) => block(tr, "td", text, columnStyle(i)));
      }
    }

    function draw() {
      const open = new Set([...bars.querySelectorAll("details[open]")].map(node => node.dataset.row));
      const index = period.selectedIndex;
      const query = norm(search.value);
      filtered = table.data.filter(row => norm(plain ? row.cells.join(" ") : row.label).includes(query));
      if (sort.value) {
        const direction = sort.value === "asc" ? 1 : -1;
        filtered.sort((a, b) => {
          const left = a.values[index], right = b.values[index];
          if (!Number.isFinite(left)) return Number.isFinite(right) ? 1 : 0;
          if (!Number.isFinite(right)) return -1;
          return direction * (left - right);
        });
      }
      find(".context").textContent = [
        table.unit, period.length > 1 ? table.periods[index] : "",
        filtered.length ? labels.count + " · " + filtered.length : labels.empty,
        table.profile ? labels.rank : "",
        table.breaks.length ? labels.breaks + " · " + table.breaks.join(", ") : "",
      ].filter(Boolean).join("  /  ");
      unfiltered.hidden = ![...main.querySelectorAll("input, .sort")].some(field => field.value);
      if (plain) {
        more.hidden = true;
        renderTable();
        return;
      }
      bars.replaceChildren();
      const visible = expanded ? filtered : filtered.slice(0, limit);
      for (const row of visible) {
        const value = row.values[index];
        const details = block(bars, "details");
        details.dataset.row = row.id;
        const summary = block(details, "summary");
        const line = block(summary, "span", null, "bar-head");
        block(line, "span", row.label);
        block(line, "b", Number.isFinite(value) ? row.cells[table.measureIndexes[index]] : labels.missing);
        track(summary, value, minimum, maximum);
        details.addEventListener("toggle", () => {
          if (!details.open || details.querySelector("dl")) return;
          if (table.periods.length > 1) {
            const history = block(details, "div", null, "history");
            const series = row.values.filter(Number.isFinite);
            const low = Math.min(0, ...series);
            const high = Math.max(0, ...series);
            table.periods.forEach((label, i) => {
              const point = row.values[i];
              const item = block(history, "div");
              block(item, "span", label);
              if (i === index) item.setAttribute("aria-current", "true");
              track(item, point, low, high);
              block(item, "b", Number.isFinite(point) ? row.cells[table.measureIndexes[i]] : labels.missing);
            });
          }
          const list = block(details, "dl");
          list.setAttribute("aria-label", labels.detail);
          table.columns.forEach((name, i) => {
            if (table.periods.length > 1 && table.measureIndexes.includes(i)) return;
            const cell = block(list, "div");
            block(cell, "dt", name);
            block(cell, "dd", row.cells[i]);
          });
        });
        if (open.has(row.id)) details.open = true;
      }
      more.hidden = filtered.length <= limit;
      more.textContent = expanded ? labels.less : labels.more + " (" + filtered.length + ")";
      more.setAttribute("aria-expanded", String(expanded));
      renderTable();
    }
    sort.addEventListener("change", draw);
    period.addEventListener("change", draw);
    function setQuery(value) {
      search.value = value;
      expanded = false;
      if (plain) find(".numbers").open = true;
      draw();
    }
    if (table.regionSearch) regionFilters.push(setQuery);
    function updateQuery() {
      if (table.regionSearch) regionFilters.forEach(apply => apply(search.value));
      else setQuery(search.value);
    }
    search.addEventListener("input", updateQuery);
    more.addEventListener("click", () => {
      expanded = !expanded;
      draw();
      if (!expanded) article.scrollIntoView();
    });
    find(".numbers").addEventListener("toggle", renderTable);
    find(".reset").addEventListener("click", () => {
      period.selectedIndex = initial;
      sort.value = "";
      bars.replaceChildren();
      search.value = "";
      expanded = false;
      find(".numbers").open = plain;
      updateQuery();
      search.focus();
    });
    const paper = block(article, "div", null, "paper");
    window.addEventListener("beforeprint", () => {
      paper.replaceChildren();
      const rows = printAll ? table.data : filtered;
      const status = [
        table.unit,
        !printAll && search.value ? labels.query + " · " + search.value : "",
        rows.length ? labels.count + " · " + rows.length : labels.empty,
        table.breaks.length ? labels.breaks + " · " + table.breaks.join(", ") : "",
      ].filter(Boolean);
      block(paper, "p", status.join(" / "));
      paperTables(paper, table, rows);
    });
    window.addEventListener("afterprint", () => paper.replaceChildren());
    container.append(article);
    draw();
  }

  for (const [index, section] of sections.entries()) {
    for (const table of section.tables) {
      const title = table.title || section.heading || document.querySelector("h1").textContent;
      visual(table, title, section, main.children[index]);
    }
  }
  if (navigation.length > 2) {
    const choice = document.createElement("span");
    choice.className = "choice";
    choice.append(navigation);
    document.getElementById("print").before(choice);
    navigation.addEventListener("change", () => {
      const target = document.getElementById(navigation.value);
      target?.focus({ preventScroll: true });
      target?.scrollIntoView();
      navigation.selectedIndex = 0;
    });
  }
  const nav = document.querySelector("nav");
  new ResizeObserver(() => {
    document.documentElement.style.setProperty("--nav-height", nav.offsetHeight + "px");
  }).observe(nav);
  document.getElementById("print").addEventListener("click", () => window.print());
})();

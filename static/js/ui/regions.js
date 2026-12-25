/* Порядок регионов внутри округа совпадает с серверным и сохраняется в ссылке. */
export function init() {
  const groups = document.querySelector("#territory-groups");
  const input = document.querySelector(".regions input[name=q]");
  const order = input.form.elements.namedItem("order");
  const links = document.querySelectorAll(".regions-order a");
  const result = document.querySelector(".regions-result");
  const reset = document.querySelector(".regions-reset");
  const quick = document.querySelector(".regions-quick");
  const toc = document.querySelector(".regions .toc-pills");
  const district = input.form.elements.namedItem("district");

  // Карта остаётся на месте, пока читатель изучает подпись региона.
  const preview = document.querySelector(".regions-preview");
  const map = document.querySelector(".regions-map");
  const entries = new Map([...groups.querySelectorAll(".region-entry")]
    .map((row) => [row.dataset.territory, row]));
  function hidePreview() {
    preview.hidden = true;
    delete preview.dataset.code;
  }
  function describe(target) {
    const code = target?.closest("[data-territory]")?.dataset.territory;
    const row = entries.get(code);
    if (!row || row.hidden) {
      hidePreview();
      return;
    }
    if (preview.dataset.code === code) return;
    const link = row.querySelector(".region-entry__name");
    const districtName = row.closest("section").querySelector("h2").lastChild.textContent.trim();
    const meta = Array.from(row.querySelectorAll(".region-entry__meta > span"),
      (node) => node.textContent.trim());
    preview.dataset.code = code;
    preview.querySelector("[data-district]").textContent = districtName;
    preview.querySelector("[data-passport]").textContent = link.textContent;
    preview.querySelector("[data-facts]").textContent = meta.join(" · ");
    preview.hidden = false;
  }
  function restoreFocus() {
    const focused = map.querySelector("[data-territory]:focus-visible");
    describe(focused);
  }
  map?.addEventListener("pointerover", (event) => {
    if (event.target.closest("[data-territory]")) describe(event.target);
    else restoreFocus();
  });
  map?.addEventListener("pointerleave", restoreFocus);
  map?.addEventListener("pointercancel", restoreFocus);
  map?.addEventListener("focusin", (event) => describe(event.target));
  map?.addEventListener("focusout", hidePreview);
  window.addEventListener("blur", hidePreview);

  function saveFilters() {
    const url = new URL(location.href);
    const query = input.value.trim();
    if (query) {
      url.searchParams.set("q", query);
    } else {
      url.searchParams.delete("q");
    }
    if (order.value === "population") {
      url.searchParams.set("order", order.value);
    } else {
      url.searchParams.delete("order");
    }
    if (url.hash.startsWith("#district-") && document.getElementById(url.hash.slice(1))?.hidden) {
      url.hash = "";
    }
    if (url.href !== location.href) {
      history.replaceState(history.state, "", url);
    }
    links.forEach((link) => {
      url.searchParams.set("order", link.dataset.order);
      link.href = url.href;
    });
  }

  function update(shown) {
    hidePreview();
    const filtering = Boolean(input.value.trim());
    result.hidden = !filtering;
    result.querySelector("strong").textContent = String(shown);
    result.querySelector("a").hidden = !shown;
    reset.hidden = !filtering && !district;
    if (quick) {
      quick.hidden = filtering;
    }
    groups.querySelectorAll("[data-district-total]").forEach((total) => {
      total.hidden = filtering;
    });
    if (toc) {
      let count = 0;
      toc.querySelectorAll("li a").forEach((link) => {
        const section = document.getElementById(link.hash.slice(1));
        link.closest("li").hidden = section.hidden;
        if (!section.hidden) {
          count += 1;
          link.querySelector(".toc-pills__count").textContent =
            section.querySelector("[data-filter-count]").textContent;
        }
      });
      toc.hidden = count < 2;
      toc.dispatchEvent(new Event("toc:filter"));
    }
    saveFilters();
  }

  // При очистке поля все регионы уже есть на странице.
  input.addEventListener("htmx:beforeRequest", (event) => {
    if (!input.value.trim()) event.preventDefault();
  });

  groups.addEventListener("filter:change", (event) => update(event.detail.shown));
  update(groups.querySelectorAll("[data-filter-item]:not([hidden])").length);

  links.forEach((link) => {
    link.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button) {
        return;
      }
      event.preventDefault();
      order.value = link.dataset.order;
      links.forEach((choice) => choice.removeAttribute("aria-current"));
      link.setAttribute("aria-current", "true");
      groups.querySelectorAll(".region-list").forEach((list) => {
        const rows = [...list.children];
        rows.sort((a, b) => Number(a.dataset[order.value]) - Number(b.dataset[order.value]));
        list.append(...rows);
      });
      saveFilters();
    });
  });

  if (!district) {
    reset.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button) {
        return;
      }
      event.preventDefault();
      input.value = "";
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.focus({ preventScroll: true });
    });
  }
}

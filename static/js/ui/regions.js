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

/* Отбор терминов без перезагрузки. Ссылка сохраняет запрос и раздел. */
export function init() {
  const input = document.querySelector("[data-glossary-search]");
  const content = document.getElementById("glossary-groups");
  if (!input || !content) return;

  const links = document.querySelectorAll(".glossary__categories a, header a[hreflang]");
  const letters = document.querySelector(".glossary__alphabet");
  const groups = [...content.querySelectorAll(".glossary__group")].map((section) => ({
    section,
    link: letters.querySelector(`a[href="#${section.id}"]`),
    items: [...section.querySelectorAll("[data-term]")],
  }));

  function withQuery(url, query) {
    if (query) url.searchParams.set("q", query);
    else url.searchParams.delete("q");
    return url;
  }

  function apply() {
    const query = input.value.trim();
    const words = query.toLowerCase().replace(/ё/g, "е").match(/[\p{L}\p{N}_·%]+/gu) || [];
    const long = words.filter((word) => word.length >= Number(input.dataset.length));
    const selected = (long.length ? long : words).slice(0, Number(input.dataset.limit));
    let count = 0;
    for (const { section, link, items } of groups) {
      const before = count;
      for (const item of items) {
        item.hidden = !selected.every((word) => item.dataset.term.includes(word));
        if (!item.hidden) count++;
      }
      section.hidden = link.hidden = count === before;
    }
    document.querySelector("[data-glossary-count]").textContent = String(count);
    letters.hidden = !count;
    document.getElementById("glossary-empty").hidden = !!count;
    letters.dispatchEvent(new Event("toc:filter"));
    for (const link of links) link.href = withQuery(new URL(link.href), query);
    const url = new URL(location.href);
    if ((url.searchParams.get("q") || "") !== query) {
      url.hash = "";
      history.replaceState(history.state, "", withQuery(url, query));
    }
  }

  input.addEventListener("input", apply);
  input.addEventListener("search", apply);
  input.form.addEventListener("submit", (event) => {
    event.preventDefault();
    apply();
  });
  window.addEventListener("pageshow", apply);
  apply();
}

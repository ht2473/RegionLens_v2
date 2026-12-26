/* В памяти остаётся только текущий документ, до закрытия окна. */
import { fileName, finishDownload } from "./downloads.js";
import { download } from "../lib/image-export.js";

function add(parent, tag, text = "") {
  const child = document.createElement(tag);
  child.textContent = text;
  parent.append(child);
  return child;
}

function sample(page, content, rows) {
  const article = add(page, "article");
  add(article, "h3", content.title);
  add(article, "p", content.subtitle);
  if (content.summary) add(article, "p", content.summary);
  for (const item of content.tables) {
    add(article, "h4", item.title);
    add(article, "small", rows + " · " + item.count);
    const table = add(add(article, "div"), "table");
    const head = add(table, "tr");
    item.columns.forEach(column => add(head, "th", column));
    for (const row of item.rows) {
      const tr = add(table, "tr");
      row.forEach(value => add(tr, "td", value));
    }
    if (item.note) add(article, "small", item.note);
  }
  for (const pair of content.meta) add(article, "small", pair.join(" · "));
}

export function preview(button) {
  const dialog = document.querySelector("#report-preview");
  if (!dialog || dialog.open) return;
  const menu = button.closest("[popover]");
  const study = menu.querySelector("form[data-report]");
  const type = dialog.querySelector("[data-file-type]");
  const brief = dialog.querySelector("[data-brief]");
  const author = dialog.querySelector("[data-author]");
  const source = dialog.querySelector("[data-source]");
  const current = dialog.querySelector("[data-current]");
  const status = dialog.querySelector("[role=status]");
  const save = dialog.querySelector("[data-save]");
  const page = dialog.querySelector(".report-preview__page");
  const messages = dialog.dataset;
  type.replaceChildren();
  for (const link of menu.querySelectorAll("a[data-document], [data-file-url]")) {
    const label = link.querySelector(".export-menu__label")?.textContent || link.dataset.label || link.textContent.trim();
    type.add(new Option(label, link.href || link.dataset.fileUrl));
  }
  type.selectedIndex = Math.max(0, [...type.options].findIndex(o => new URL(o.value, location.href).searchParams.get("format") === "pdf"));
  for (const box of [brief, author, current, source]) if (box) box.checked = false;
  let controller, url, file;
  function clean() {
    controller?.abort();
    page.replaceChildren();
    file = null;
    if (url) URL.revokeObjectURL(url);
    url = null;
    save.disabled = true;
  }
  async function load() {
    clean();
    controller = new AbortController();
    const { signal } = controller;
    const endpoint = new URL(type.value, location.href);
    const params = endpoint.searchParams;
    const fmt = params.get("format");
    const display = ["pdf", "html"].includes(fmt);
    brief.parentElement.hidden = !["pdf", "docx"].includes(fmt) || (study && fmt === "docx");
    current.parentElement.hidden = params.get("kind") !== "series" || !params.has("year");
    if (author) author.parentElement.hidden = fmt === "csv";
    if (current.checked && !current.parentElement.hidden) params.set("periods", params.get("year"));
    if (author?.checked && !author.parentElement.hidden) params.set("author", "1");
    if (brief.checked && !brief.parentElement.hidden) params.set("brief", "1");
    source.parentElement.hidden = !study || fmt === "docx";
    if (study && fmt !== "docx") params.set("scope", source.checked ? "source" : "card");
    if (!display) params.set("outline", "1");
    status.textContent = messages.loading;
    try {
      const options = { signal, mode: "same-origin", redirect: "error", cache: "no-store" };
      if (study && display) {
        const { reportData } = await import("./report.js");
        options.method = "POST";
        options.body = await reportData(study, fmt);
      }
      const response = await fetch(endpoint, options);
      if (!response.ok) {
        const reason = response.headers.get("Content-Type")?.startsWith("text/plain") ? await response.text() : "";
        if (!signal.aborted) status.textContent = reason || messages.failed;
        return;
      }
      if (!display) {
        const data = await response.json();
        if (signal.aborted) return;
        sample(page, data, messages.rows);
        status.textContent = messages.sample;
        params.delete("outline");
        file = { endpoint, fmt };
      } else {
        const mime = fmt === "html" ? "text/html" : "application/pdf";
        if (!response.headers.has("Content-Disposition") || !response.headers.get("Content-Type")?.startsWith(mime)) throw new Error();
        const blob = await response.blob();
        const html = fmt === "html" ? await blob.text() : "";
        if (signal.aborted) return;
        file = { blob, response };
        const frame = add(page, "iframe");
        frame.title = type.selectedOptions[0].text;
        if (fmt === "html") {
          // Изоляцию обеспечивает sandbox. Убираем сценарии только из копии для просмотра.
          frame.setAttribute("sandbox", "");
          const report = new DOMParser().parseFromString(html, "text/html");
          report.querySelectorAll("script").forEach(script => script.remove());
          frame.srcdoc = "<!doctype html>" + report.documentElement.outerHTML;
          status.textContent = messages.static;
        } else {
          url = URL.createObjectURL(blob);
          frame.src = url;
          status.textContent = fileName(response, "PDF");
          const openLink = add(status, "a", messages.open);
          openLink.href = url;
          openLink.target = "_blank";
          openLink.rel = "noopener";
        }
      }
      save.disabled = false;
    } catch {
      if (!signal.aborted) status.textContent = messages.failed;
    }
  }
  save.onclick = async () => {
    const selected = file;
    if (!selected) return;
    save.disabled = true;
    try {
      let { blob, response } = selected;
      if (!blob) {
        const options = { mode: "same-origin", redirect: "error", signal: controller.signal };
        if (study && selected.fmt === "docx") {
          const { reportData } = await import("./report.js");
          options.method = "POST";
          options.body = await reportData(study, selected.fmt);
        }
        response = await fetch(selected.endpoint, options);
        if (!response.ok || !response.headers.has("Content-Disposition")) throw new Error();
        blob = await response.blob();
      }
      if (selected !== file) return;
      download(URL.createObjectURL(blob), fileName(response, "regionlens"));
      dialog.close();
      finishDownload(menu, response);
    } catch {
      if (selected === file) {
        status.textContent = messages.failed;
        save.disabled = false;
      }
    }
  };
  dialog.onchange = load;
  dialog.onclose = () => {
    clean();
    save.onclick = dialog.onchange = dialog.onclose = null;
    type.replaceChildren();
  };
  menu.hidePopover();
  dialog.showModal();
  load();
}

/* Сообщения об отказе и страницы входа не должны превращаться в файлы отчётов. */
import * as toasts from "../lib/toasts.js";

/** Имя файла из заголовка ответа: имя в UTF-8, иначе обычное. */
export function fileName(response, fallback) {
  const header = response.headers.get("Content-Disposition") || "";
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (encoded) {
    return decodeURIComponent(encoded[1]);
  }
  const plain = /filename="([^"]+)"/i.exec(header);
  return plain ? plain[1] : fallback;
}

export function showFailure(menu, response) {
  const status = menu?.querySelector("[data-document-status]");
  if (!status) return;
  const message = response?.status === 429 ? status.dataset.limit : status.dataset.failed;
  status.hidden = false;
  status.textContent = message;
  if (!menu.matches(":popover-open")) toasts.show(message, "error");
}

export function finishDownload(menu, response) {
  const status = menu?.querySelector("[data-document-status]");
  if (status) status.hidden = true;
  if (menu?.matches(":popover-open")) menu.hidePopover();
  if (status && response.headers.get("X-RegionLens-Receipt") === "unavailable") {
    const duplicate = [...document.querySelectorAll(".toast--warning .toast__text")]
      .some((node) => node.textContent === status.dataset.unsigned);
    if (!duplicate) toasts.show(status.dataset.unsigned, "warning");
  }
}

export async function onDownload(link) {
  const menu = link.closest("[popover]");
  const status = menu?.querySelector("[data-document-status]");
  if (!status) return;
  if (status.hasAttribute("aria-busy")) return;
  status.hidden = false;
  status.textContent = status.dataset.busy;
  status.setAttribute("aria-busy", "true");
  try {
    const response = await fetch(link.href, { credentials: "same-origin", redirect: "error" });
    if (!response.ok || !response.headers.has("Content-Disposition")) {
      showFailure(menu, response);
      return;
    }
    const { download } = await import("../lib/image-export.js");
    download(URL.createObjectURL(await response.blob()), fileName(response, "regionlens"));
    finishDownload(menu, response);
  } catch {
    showFailure(menu);
  } finally {
    status.removeAttribute("aria-busy");
  }
}

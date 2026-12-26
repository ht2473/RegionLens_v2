/* Нижний лист фильтров: модальный на телефоне и боковая колонка на широком экране. */

const SHEET_WIDTH = "(max-width: 1023px)";
const TAB_STOPS = "a[href], button, input, select, textarea, summary, [tabindex], [contenteditable=true]";
let openId = null;
let openedBy = null;
let background = new Set();

function rail() {
  return openId ? document.getElementById(openId) : null;
}

/** Оставить доступными лист, затемнение и объявления программы чтения. */
function lockBackground(node, backdrops) {
  const allowed = [node, ...backdrops, document.getElementById("live-status")].filter(Boolean);
  const covered = new Set();
  function visit(parent) {
    for (const child of parent.children) {
      if (!(child instanceof HTMLElement) || allowed.includes(child)) {
        continue;
      }
      if (allowed.some((part) => child.contains(part))) {
        visit(child);
      } else if (!child.inert || background.has(child)) {
        covered.add(child);
      }
    }
  }

  if (node) {
    visit(document.body);
  }
  background.forEach((child) => {
    if (!covered.has(child)) {
      child.inert = false;
    }
  });
  covered.forEach((child) => {
    child.inert = true;
  });
  background = covered;
}

/** Восстановить модальное состояние после замены фрагмента. */
export function reflect() {
  const node = rail();
  const opened = Boolean(node?.classList.contains("is-open"));
  const backdrops = [...document.querySelectorAll("[data-rail-backdrop]")];

  document.querySelectorAll("[data-rail-open], [data-rail-focus]").forEach((button) => {
    button.setAttribute(
      "aria-expanded", String(opened && button.getAttribute("aria-controls") === openId)
    );
  });
  backdrops.forEach((backdrop) => {
    backdrop.hidden = !opened;
  });
  document.body.classList.toggle("is-rail-open", opened);
  lockBackground(opened ? node : null, backdrops);

  if (!opened) {
    openId = null;
    openedBy = null;
  } else if (!node.contains(document.activeElement)) {
    node.querySelector("[data-rail-close]")?.focus({ preventScroll: true });
  }
}

/** Оставить лист над системной клавиатурой в видимой области окна. */
function fitViewport() {
  const node = rail();
  const viewport = window.visualViewport;
  if (!node || !viewport) {
    return;
  }
  const bottom = viewport.scale === 1
    ? Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop)
    : 0;
  node.style.setProperty("--rail-viewport-bottom", `${bottom}px`);
}

function open(node, opener) {
  if (!node) {
    return;
  }
  openId = node.id;
  openedBy = opener;
  node.classList.add("is-open");
  node.setAttribute("role", "dialog");
  node.setAttribute("aria-modal", "true");
  reflect();
  fitViewport();
  if (opener.dataset.railFocus) {
    node.querySelector(opener.dataset.railFocus)?.focus();
  }
}

/** Закрыть лист и вернуть фокус кнопке вызова или фильтрам в боковой колонке. */
function close({ wide = false } = {}) {
  const node = rail();
  const opener = openedBy?.isConnected ? openedBy : document.querySelector(
    `.rail-dock [data-rail-open][aria-controls="${CSS.escape(openId)}"]`
  );
  openedBy = null;
  node?.classList.remove("is-open");
  node?.removeAttribute("role");
  node?.removeAttribute("aria-modal");
  node?.style.removeProperty("--rail-viewport-bottom");
  openId = null;
  reflect();
  if (wide) {
    node?.querySelector(".filter-rail__group :is(button, select, input:not([type=hidden]))")?.focus();
  } else {
    opener?.focus({ preventScroll: true });
  }
}

function trapTab(event, node) {
  const stops = [...node.querySelectorAll(TAB_STOPS)].filter((field) =>
    field.tabIndex >= 0 &&
    !field.matches(":disabled") &&
    field.getClientRects().length &&
    getComputedStyle(field).visibility === "visible"
  );
  const edge = event.shiftKey ? stops[0] : stops.at(-1);
  if (edge === document.activeElement || !node.contains(document.activeElement)) {
    event.preventDefault();
    (event.shiftKey ? stops.at(-1) : stops[0])?.focus();
  }
}

export function init() {
  document.documentElement.dataset.rail = "sheet";
  const narrow = window.matchMedia(SHEET_WIDTH);

  document.addEventListener("click", (event) => {
    const target = event.target;
    if (!target.closest) {
      return;
    }
    const opener = target.closest("[data-rail-open], [data-rail-focus]");
    if (opener && narrow.matches) {
      event.preventDefault();
      open(document.getElementById(opener.getAttribute("aria-controls")), opener);
    } else if (opener?.dataset.railFocus) {
      const rail = document.getElementById(opener.getAttribute("aria-controls"));
      const input = rail?.querySelector(opener.dataset.railFocus);
      input?.focus({ preventScroll: true });
      input?.scrollIntoView({ block: "center" });
    } else if (openId && target.closest("[data-rail-close], [data-rail-backdrop]")) {
      event.preventDefault();
      close();
    }
  });

  document.addEventListener("keydown", (event) => {
    const node = rail();
    if (!node || event.defaultPrevented) {
      return;
    }
    if (event.key === "Tab") {
      trapTab(event, node);
    } else if (event.key === "Escape" && !node.querySelector(":popover-open")) {
      event.preventDefault();
      requestAnimationFrame(() => {
        if (rail() === node) {
          close();
        }
      });
    }
  });

  document.body.addEventListener("htmx:beforeTransition", (event) => {
    if (openId) {
      event.preventDefault();
    }
  });
  window.visualViewport?.addEventListener("resize", fitViewport);
  window.visualViewport?.addEventListener("scroll", fitViewport);
  narrow.addEventListener("change", (event) => {
    if (!event.matches && openId) {
      close({ wide: true });
    }
  });
}

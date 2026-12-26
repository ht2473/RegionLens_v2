/* Прокручиваемые области: содержимое, не помещающееся в рамку, получает фокус
   с клавиатуры и имя для программ чтения; когда помещаются — снова обычный блок.

   Шапка таблицы данных видна при прокрутке. Таблица помещается по ширине — обёртка
   не прокручивается (data-fits), и шапка закрепляется у страницы под шапкой сайта
   и строкой пути. Широкая и длинная — в рамке высотой в экран (data-tall), шапка
   закреплена в самой рамке. Высоту шапки сайта и строки пути замеряем: на телефоне
   строка пути бывает в две строки. */

const SELECTOR =
  ".data-table-wrapper, .admin-table-wrapper, .edition-list, .admin-log, .code-block, .methodology__formula-content";

/** Имя области: подпись таблицы или заголовок её блока. */
function nameOf(area) {
  const caption = area.querySelector("caption");
  if (caption && caption.textContent.trim()) {
    return caption.textContent.trim();
  }
  const formula = area.closest(".methodology__formulas");
  if (formula) {
    return area.previousElementSibling?.textContent.trim() || formula.getAttribute("aria-label") || "";
  }
  const block = area.closest("section, .card, .filter-rail__group");
  const heading = block && block.querySelector("h2, h3, h4, .filter-rail__title");
  return heading ? heading.textContent.trim() : "";
}

/** Отметить, помещается ли таблица данных по ширине и выше ли она экрана. */
function fit(area) {
  const table = area.classList.contains("data-table-wrapper")
    ? area.querySelector(":scope > table")
    : null;
  if (!table) {
    return;
  }
  const fits = table.offsetWidth <= area.clientWidth + 1;
  const pageScroll = area.hasAttribute("data-page-scroll") && matchMedia("(max-width: 767px)").matches;
  area.toggleAttribute("data-fits", fits);
  area.toggleAttribute("data-tall", !pageScroll && !fits && table.offsetHeight > window.innerHeight * 0.8);
}

/** Поставить или снять фокус области по тому, прокручивается ли она сейчас. */
function update(area) {
  fit(area);
  const scrolls =
    area.scrollWidth > area.clientWidth + 1 || area.scrollHeight > area.clientHeight + 1;
  const marked = area.dataset.scrollFocus !== undefined;
  if (scrolls && !marked) {
    area.dataset.scrollFocus = "";
    area.tabIndex = 0;
    area.setAttribute("role", "region");
    const name = nameOf(area);
    if (name) {
      area.setAttribute("aria-label", name);
    }
  } else if (!scrolls && marked) {
    delete area.dataset.scrollFocus;
    area.removeAttribute("tabindex");
    area.removeAttribute("role");
    area.removeAttribute("aria-label");
  }
}

// Следим и за обёрткой, и за самой таблицей: таблица меняет размер без обёртки (догрузился
// шрифт, пришли строки), и прежний замер «помещается ли» устаревает.
const pending = new Set();
let frame = null;
const observer =
  "ResizeObserver" in window
    ? new ResizeObserver((entries) => {
        entries.forEach((entry) => {
          const area = entry.target.closest(SELECTOR);
          if (area) {
            pending.add(area);
          }
        });
        if (frame === null) {
          frame = requestAnimationFrame(() => {
            frame = null;
            pending.forEach((area) => {
              if (area.isConnected) {
                update(area);
              }
            });
            pending.clear();
          });
        }
      })
    : null;

/** Отступ закреплённой шапки таблицы: низ шапки сайта или строки пути. */
function measureTop() {
  const bars = [document.querySelector(".app-header"), document.getElementById("breadcrumbs")];
  const top = bars.reduce((sum, bar) => sum + (bar ? bar.offsetHeight : 0), 0);
  document.documentElement.style.setProperty("--table-head-top", `${top}px`);
}

const bars = "ResizeObserver" in window ? new ResizeObserver(() => requestAnimationFrame(measureTop)) : null;

/** Следить за шапкой сайта и строкой пути: строку пути заменяет внеполосный фрагмент. */
function watchBars() {
  if (!bars) {
    return;
  }
  bars.disconnect();
  [document.querySelector(".app-header"), document.getElementById("breadcrumbs")].forEach(
    (bar) => bar && bars.observe(bar),
  );
}

/** В строке пути всегда доступен переход к результату или обратно к выбору. */
function updateJump() {
  const button = document.querySelector("[data-page-jump]");
  if (!button) return;
  const target = document.querySelector("main [data-jump-label]");
  const top = button.closest("#breadcrumbs").getBoundingClientRect().bottom;
  const nearEnd = window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2;
  const up = target ? window.scrollY > 0 && (target.getBoundingClientRect().top <= top + 32 || nearEnd)
    : window.scrollY > window.innerHeight;
  const label = up ? button.dataset.top : target?.dataset.jumpLabel;
  button.hidden = !label;
  if (!label) return;
  const text = button.querySelector("span");
  if (text.textContent !== label) text.textContent = label;
  button.classList.toggle("is-up", up);
}

function jump(event) {
  const button = event.target.closest("[data-page-jump]");
  if (!button) return;
  const top = button.classList.contains("is-up");
  const target = document.querySelector(top ? "#main-content" : "main [data-jump-label]");
  if (!target) return;
  target.focus({ preventScroll: true });
  // Кнопка открытия годовой таблицы запоминает положение сразу при нажатии.
  const distance = top ? window.scrollY : Math.abs(target.getBoundingClientRect().top);
  const smooth = !target.hasAttribute("data-year-table") && distance <= window.innerHeight * 2
    && !matchMedia("(prefers-reduced-motion: reduce)").matches;
  const behavior = smooth ? "smooth" : "instant";
  if (top) window.scrollTo({ top: 0, behavior });
  else target.scrollIntoView({ block: "start", behavior });
  updateJump();
}

/** Следить за областями поддерева; каждая подключается один раз. */
export function enhance(root = document) {
  if (!observer) {
    return;
  }
  watchBars();
  updateJump();
  requestAnimationFrame(updateJump);
  root.querySelectorAll(SELECTOR).forEach((area) => {
    if (area.dataset.scrollWatch === undefined) {
      area.dataset.scrollWatch = "";
      observer.observe(area);
      const table = area.querySelector(":scope > table");
      if (table) {
        observer.observe(table);
      }
    }
  });
}

/** WebKit иногда прокручивает поле ровно под закреплённую шапку при Shift+Tab. */
function keepKeyboardFocus(event) {
  const field = event.target;
  if (!field.closest("main") || field.closest("dialog, [popover], .is-open") ||
      !field.matches(":focus-visible") || field.tabIndex < 0) return;
  requestAnimationFrame(() => {
    if (document.activeElement !== field) return;
    const rect = field.getBoundingClientRect();
    const header = document.querySelector("#breadcrumbs") || document.querySelector(".app-header");
    const top = header?.getBoundingClientRect().bottom ?? 0;
    const dock = document.querySelector(".rail-dock");
    const bottom = dock?.offsetHeight ? dock.getBoundingClientRect().top : window.innerHeight;
    if (!rect.height || rect.height > bottom - top) return;
    if (rect.top < top && rect.bottom >= 0) {
      window.scrollBy({ top: rect.top - top - 8, behavior: "instant" });
    } else if (rect.bottom > bottom && rect.top < window.innerHeight) {
      window.scrollBy({ top: rect.bottom - bottom + 8, behavior: "instant" });
    }
  });
}

export function init() {
  document.addEventListener("focusin", keepKeyboardFocus);
  document.addEventListener("click", jump);
  window.addEventListener("scroll", updateJump, { passive: true });
  window.addEventListener("resize", updateJump);
  document.body.addEventListener("htmx:afterSettle", () => requestAnimationFrame(updateJump));
  if ("ResizeObserver" in window) {
    const content = document.getElementById("main-content");
    if (content) new ResizeObserver(() => requestAnimationFrame(updateJump)).observe(content);
  }
  enhance(document);
  // Ширина таблицы меняется, когда догрузится шрифт: перемерить все области.
  document.fonts?.ready.then(() => document.querySelectorAll(SELECTOR).forEach(update));
}

/* Всплывающие элементы и карта открываются при касании фактической цели. */

const TARGET = [
  "select",
  ".combobox__trigger",
  "[popovertarget]:not([popovertargetaction='hide'])",
  "[data-dialog-open]",
  "[data-rail-open]",
  "[data-rail-focus]",
  "[data-map-open]",
  "[data-map-step]",
  "[data-map-reset]",
  "[data-geo-map] a[data-region]",
].join(", ");
const CLICK_DELAY_LIMIT = 500;

function targetAt(element) {
  return element?.closest("label")?.control?.closest(TARGET) || element?.closest(TARGET);
}

export function init() {
  let contact = null;
  document.addEventListener("pointerdown", () => {
    contact = null;
  }, true);

  document.addEventListener("touchend", (event) => {
    if (event.touches.length || event.changedTouches.length !== 1) {
      return;
    }
    const touch = event.changedTouches[0];
    const physical = targetAt(document.elementFromPoint(touch.clientX, touch.clientY));
    const target = targetAt(touch.target);
    contact = { target: physical, endedAt: performance.now() };
    if (event.cancelable && target && target !== physical) {
      event.preventDefault();
    }
  }, { capture: true, passive: false });

  // WebKit может перенести только итоговый click, сохранив цель событий касания.
  document.addEventListener("click", (event) => {
    if (!contact || event.detail === 0 || performance.now() - contact.endedAt > CLICK_DELAY_LIMIT) {
      return;
    }
    const target = targetAt(event.target);
    const physical = contact.target;
    contact = null;
    if (target && target !== physical) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
}

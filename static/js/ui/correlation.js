/* Выбор пары: оси меняются местами при повторе, видимая часть сохраняет положение. */

import { stickyOffset } from "../lib/tokens.js";

function visibleAnchor(result) {
  if (document.body.classList.contains("is-rail-open")) {
    return null;
  }
  const line = stickyOffset();
  let closest = null;
  for (const element of result.querySelectorAll("[data-pair-position][id]")) {
    const rect = element.getBoundingClientRect();
    if (rect.bottom <= line || rect.top >= window.innerHeight) {
      continue;
    }
    if (!closest || Math.abs(rect.top - line) < Math.abs(closest.top - line)) {
      closest = { id: element.id, top: rect.top };
    }
  }
  return closest;
}

export function init() {
  const resultSelector = "#analytics-results";
  let anchor = null;
  document.body.addEventListener("htmx:beforeSwap", (event) => {
    const result = event.detail.target;
    if (!result?.matches(resultSelector)) {
      return;
    }
    const pick = event.detail.requestConfig?.triggeringEvent?.detail;
    const plot = pick?.chart && document.getElementById(pick.chart);
    anchor = plot && result.contains(plot)
      ? { id: plot.id, top: pick.top - (window.scrollY - pick.scroll) }
      : visibleAnchor(result);
  });
  document.body.addEventListener("htmx:afterSettle", (event) => {
    if (!anchor || !event.detail.target?.matches(resultSelector)) {
      return;
    }
    const element = document.getElementById(anchor.id);
    if (element) {
      const shift = element.getBoundingClientRect().top - anchor.top;
      if (Math.abs(shift) >= 1) {
        window.scrollBy({ top: shift, behavior: "instant" });
      }
    }
    anchor = null;
  });
}

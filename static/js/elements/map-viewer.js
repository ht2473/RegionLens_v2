/* Полноэкранная карта с обзором, отдельными врезками и перемещением по рисунку. */

const SCALES = [1, 1.75, 2.5, 3.5, 5, 7];

class MapViewer extends HTMLElement {
  connectedCallback() {
    if (this.opener) {
      return;
    }
    const overview = this.querySelector("[data-map-overview]");
    const map = overview?.querySelector("[data-geo-map]");
    const dialog = this.querySelector("dialog");
    if (!map || !dialog?.showModal) {
      return;
    }
    const scroll = dialog.querySelector(".map-viewer__scroll");
    const stage = dialog.querySelector(".map-viewer__stage");
    const smaller = dialog.querySelector('[data-map-step="-1"]');
    const larger = dialog.querySelector('[data-map-step="1"]');
    const reset = dialog.querySelector("[data-map-reset]");
    const resetLabel = reset.getAttribute("aria-label");
    const overviewLabel = reset.textContent;
    const originalViewBox = map.getAttribute("viewBox");
    const { x, y, width, height } = map.viewBox.baseVal;
    const whole = { x, y, width, height: Number(map.dataset.mapHeight) || height };
    const insets = [...map.querySelectorAll(".geo-map__inset")];
    const mainRegions = map.querySelector(".geo-map__regions");
    let activeInset = null;
    let view = whole;
    const shapeOf = (code) => {
      return (activeInset || mainRegions)?.querySelector(
        `.geo-map__region[data-region="${CSS.escape(code)}"] use`
      );
    };
    const owner = this.closest("rl-choropleth");
    const index = owner?.querySelector("[data-map-index]");
    const legend = owner?.querySelector(".map-legend");
    const indexSlot = dialog.querySelector("[data-map-viewer-index]");
    const indexDetails = index?.querySelector("details");
    const legendSlot = dialog.querySelector("[data-map-viewer-legend]");
    const legendBox = legendSlot.closest("details");
    const area = dialog.querySelector("[data-map-area]");
    const symbols = [...map.querySelectorAll(".geo-map__symbol")].map((circle) =>
      [circle, circle.getAttribute("r")]
    );
    this.opener = this.querySelector("[data-map-open]");
    let step = 0;
    let renderedWidth = 0;
    let indexNext;
    let legendNext;

    const centre = (shape) => {
      const box = shape.getBoundingClientRect();
      const frame = scroll.getBoundingClientRect();
      scroll.scrollBy(box.left + box.width / 2 - frame.left - scroll.clientWidth / 2,
        box.top + box.height / 2 - frame.top - scroll.clientHeight / 2);
    };
    const insetView = (inset) => {
      if (!inset) return whole;
      const box = inset.querySelector(".geo-map__inset-frame").getBBox();
      return { x: box.x, y: box.y, width: box.width, height: box.height };
    };
    this.resizeObserver = new ResizeObserver(() => zoom(step));
    indexDetails?.addEventListener("toggle", () => {
      if (indexDetails.open) legendBox.open = false;
    });
    legendBox.addEventListener("toggle", () => {
      if (legendBox.open && indexDetails) indexDetails.open = false;
    });

    const zoom = (next, resetPosition = false) => {
      const viewport = scroll.getBoundingClientRect();
      const oldBox = map.getBoundingClientRect();
      const padding = Number.parseFloat(getComputedStyle(stage).paddingLeft);
      const availableWidth = Math.max(1, scroll.clientWidth - 2 * padding);
      const availableHeight = Math.max(1, scroll.clientHeight - 2 * padding);
      const fit = (box) => Math.min(availableWidth, availableHeight * box.width / box.height);
      const base = fit(whole);
      const scale = SCALES[next];
      const nextWidth = fit(view) * scale;
      if (nextWidth === renderedWidth && next === step && !resetPosition) return;
      const ratio = nextWidth / (oldBox.width || nextWidth);
      renderedWidth = nextWidth;
      step = next;
      stage.style.setProperty("--viewer-map-width", `${nextWidth}px`);
      symbols.forEach(([circle, radius]) => circle.setAttribute(
        "r", String(Number(radius) * base * view.width / (nextWidth * whole.width))
      ));
      legendSlot.style.setProperty("--map-symbol-width", `${base}px`);
      const newBox = map.getBoundingClientRect();
      scroll.toggleAttribute("data-map-pan", scroll.scrollWidth > scroll.clientWidth + 1 ||
        scroll.scrollHeight > scroll.clientHeight + 1);
      if (resetPosition || step === 0) {
        scroll.scrollTo(0, 0);
      } else {
        scroll.scrollBy(
          newBox.left - viewport.left + (viewport.left + scroll.clientWidth / 2 - oldBox.left) * ratio - scroll.clientWidth / 2,
          newBox.top - viewport.top + (viewport.top + scroll.clientHeight / 2 - oldBox.top) * ratio - scroll.clientHeight / 2
        );
      }
      const percentage = new Intl.NumberFormat(document.documentElement.lang, { style: "percent" }).format(scale);
      reset.textContent = step === 0 && !activeInset ? overviewLabel : `${percentage} · ${overviewLabel}`;
      reset.setAttribute("aria-label", step === 0 && !activeInset ? resetLabel : `${percentage} · ${resetLabel}`);
      // aria-disabled сохраняет фокус на кнопке на границе шкалы.
      smaller.setAttribute("aria-disabled", String(step === 0));
      larger.setAttribute("aria-disabled", String(step === SCALES.length - 1));
    };

    const setView = (inset = null) => {
      activeInset = inset;
      view = insetView(inset);
      map.setAttribute("viewBox", [view.x, view.y, view.width, view.height].join(" "));
      for (const group of [mainRegions, ...insets]) {
        if (!group) continue;
        const visible = group === (inset || mainRegions);
        group.toggleAttribute("inert", !visible);
        if (visible) group.removeAttribute("aria-hidden");
        else group.setAttribute("aria-hidden", "true");
        for (const link of group.querySelectorAll("a[data-region]")) {
          link.setAttribute("tabindex", visible ? "0" : "-1");
        }
      }
      zoom(0, true);
    };

    const locate = (code) => {
      const insetIndex = insets.findIndex((inset) => inset.dataset.mapInsetRegions.split(" ").includes(code));
      if (insetIndex >= 0) {
        area.value = String(insetIndex);
        setView(insets[insetIndex]);
        return;
      }
      if (activeInset) {
        area.value = "";
        setView();
      }
      const shape = shapeOf(code);
      if (shape) {
        zoom(Math.max(1, step));
        centre(shape);
      }
    };

    smaller.addEventListener("click", () => {
      if (step > 0) {
        zoom(step - 1);
      }
    });
    larger.addEventListener("click", () => {
      if (step < SCALES.length - 1) {
        zoom(step + 1);
      }
    });
    reset.addEventListener("click", () => {
      if (area) area.value = "";
      setView();
    });
    area?.addEventListener("change", () => {
      setView(area.value === "" ? null : insets[Number(area.value)]);
    });
    owner?.addEventListener("map-region:pick", (event) => {
      if (dialog.open && event.detail.centre) locate(event.detail.code);
    });

    let drag;
    let dragged = false;
    scroll.addEventListener("dragstart", (event) => event.preventDefault());
    scroll.addEventListener("pointerdown", (event) => {
      dragged = false;
      if (event.pointerType === "mouse" && event.button === 0 && scroll.hasAttribute("data-map-pan")) {
        drag = { x: event.clientX, y: event.clientY, left: scroll.scrollLeft, top: scroll.scrollTop };
      }
    });
    scroll.addEventListener("pointermove", (event) => {
      if (!drag) return;
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      if (!dragged && Math.hypot(dx, dy) < 5) return;
      if (!dragged) scroll.setPointerCapture(event.pointerId);
      dragged = true;
      scroll.setAttribute("data-map-dragging", "");
      scroll.scrollTo(drag.left - dx, drag.top - dy);
    });
    for (const type of ["pointerup", "pointercancel", "pointerleave", "lostpointercapture"]) {
      scroll.addEventListener(type, () => {
        drag = null;
        scroll.removeAttribute("data-map-dragging");
      });
    }
    scroll.addEventListener("click", (event) => {
      if (dragged && event.detail) {
        event.preventDefault();
        event.stopPropagation();
      }
      dragged = false;
    }, true);

    this.opener.hidden = false;
    this.opener.addEventListener("click", () => {
      this.opener.focus({ preventScroll: true });
      stage.append(map);
      if (index) {
        indexNext = index.nextSibling;
        indexSlot.append(index);
      }
      if (legend) {
        legendNext = legend.nextSibling;
        legendSlot.append(legend);
        legendBox.hidden = false;
      }
      dialog.showModal();
      setView();
      if (this.dataset.mapFocus) locate(this.dataset.mapFocus);
      this.resizeObserver.observe(scroll);
    });
    dialog.addEventListener("close", () => {
      overview.append(map);
      this.resizeObserver.disconnect();
      map.setAttribute("viewBox", originalViewBox);
      for (const group of [mainRegions, ...insets]) {
        if (!group) continue;
        group.removeAttribute("inert");
        group.removeAttribute("aria-hidden");
        for (const link of group.querySelectorAll("a[data-region]")) {
          if (group === mainRegions) link.removeAttribute("tabindex");
          else link.setAttribute("tabindex", "-1");
        }
      }
      symbols.forEach(([circle, radius]) => circle.setAttribute("r", radius));
      if (index) owner.insertBefore(index, indexNext);
      if (legend) {
        owner.insertBefore(legend, legendNext);
        legendBox.open = false;
      }
      if (area) area.value = "";
      this.opener.focus({ preventScroll: true });
    });
  }

  disconnectedCallback() {
    this.resizeObserver?.disconnect();
  }
}

customElements.define("rl-map-viewer", MapViewer);

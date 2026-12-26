/* Полноэкранная карта с обзором, отдельными врезками и перемещением по рисунку. */

const SCALES = [1, 1.75, 2.5, 3.5, 5, 7];

class MapViewer extends HTMLElement {
  connectedCallback() {
    if (this.opener) {
      this.overviewObserver.observe(this.querySelector("[data-map-overview]"));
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
    const pan = dialog.querySelector(".map-viewer__pan");
    const overviewLabel = reset.textContent;
    map.setAttribute("preserveAspectRatio", "xMidYMid meet");
    const originalViewBox = map.getAttribute("viewBox");
    const { x, y, width, height } = map.viewBox.baseVal;
    const whole = { x, y, width, height: Number(map.dataset.mapHeight) || height };
    const insets = [...map.querySelectorAll(".geo-map__inset")];
    // На узкой карте подписи врезок мельче основного текста в несколько раз.
    // Крупные планы остаются в списке областей полноэкранного просмотра.
    const fitOverview = () => {
      if (!overview.contains(map)) return;
      const compact = insets.length && overview.clientWidth < 640;
      const box = compact ? [x, y, width, whole.height].join(" ") : originalViewBox;
      if (map.getAttribute("viewBox") !== box) map.setAttribute("viewBox", box);
    };
    this.overviewObserver = new ResizeObserver(() => requestAnimationFrame(fitOverview));
    this.overviewObserver.observe(overview);
    // Во время замены блока в сетке ещё может оставаться предыдущая карта.
    queueMicrotask(fitOverview);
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
    const indexParent = index?.parentNode;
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
    this.resizeObserver = new ResizeObserver(() => requestAnimationFrame(() => {
      if (dialog.open) zoom(step);
    }));
    indexDetails?.addEventListener("toggle", () => {
      if (indexDetails.open) legendBox.open = false;
    });
    legendBox.addEventListener("toggle", () => {
      if (legendBox.open && indexDetails) indexDetails.open = false;
    });

    const updatePan = () => {
      if (pan.hidden) return;
      const limits = {
        left: scroll.scrollLeft,
        right: scroll.scrollWidth - scroll.clientWidth - scroll.scrollLeft,
        up: scroll.scrollTop,
        down: scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop,
      };
      for (const button of pan.children) {
        button.setAttribute("aria-disabled", String(limits[button.dataset.pan] <= 1));
      }
    };
    scroll.addEventListener("scroll", updatePan, { passive: true });
    pan.addEventListener("click", (event) => {
      const button = event.target.closest("[data-pan]");
      if (!button || button.getAttribute("aria-disabled") === "true") return;
      const direction = button.dataset.pan;
      const axis = direction === "left" || direction === "right" ? "left" : "top";
      const size = axis === "left" ? scroll.clientWidth : scroll.clientHeight;
      const sign = direction === "left" || direction === "up" ? -1 : 1;
      scroll.scrollBy({ [axis]: sign * size * 0.6 });
    });
    const zoom = (next, resetPosition = false, focus = null) => {
      pan.hidden = next === 0;
      const viewport = scroll.getBoundingClientRect();
      const oldBox = map.getBoundingClientRect();
      const padding = Number.parseFloat(getComputedStyle(stage).paddingLeft);
      const availableWidth = Math.max(1, scroll.clientWidth - 2 * padding);
      const availableHeight = Math.max(1, scroll.clientHeight - 2 * padding);
      const fit = (box) => Math.min(availableWidth, availableHeight * box.width / box.height);
      const base = fit(whole);
      const scale = SCALES[next];
      const nextWidth = fit(view) * scale;
      if (nextWidth === renderedWidth && next === step && !resetPosition) {
        updatePan();
        return;
      }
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
        const cx = focus?.clientX ?? viewport.left + scroll.clientWidth / 2;
        const cy = focus?.clientY ?? viewport.top + scroll.clientHeight / 2;
        scroll.scrollBy(newBox.left + (cx - oldBox.left) * ratio - cx,
          newBox.top + (cy - oldBox.top) * ratio - cy);
      }
      const percentage = new Intl.NumberFormat(document.documentElement.lang, { style: "percent" }).format(scale);
      reset.textContent = view !== whole && step === 0 && area ? area.options[0].textContent :
        step === 0 ? overviewLabel : `${percentage} · ${overviewLabel}`;
      updatePan();
      // aria-disabled сохраняет фокус на кнопке на границе шкалы.
      smaller.setAttribute("aria-disabled", String(step === 0));
      larger.setAttribute("aria-disabled", String(step === SCALES.length - 1));
    };

    const liveMap = this.closest("rl-live-map");
    const districtOf = (link) => liveMap?.state?.districts?.[link.dataset.region];
    const districtBox = (district) => {
      const boxes = [...mainRegions.querySelectorAll("a[data-region]")]
        .filter((link) => districtOf(link) === district)
        .map((link) => link.querySelector("use").getBBox());
      if (!boxes.length) return whole;
      const pad = whole.width * 0.008;
      const left = Math.max(x, Math.min(...boxes.map((b) => b.x)) - pad);
      const top = Math.max(y, Math.min(...boxes.map((b) => b.y)) - pad);
      const right = Math.min(x + width, Math.max(...boxes.map((b) => b.x + b.width)) + pad);
      const bottom = Math.min(y + whole.height, Math.max(...boxes.map((b) => b.y + b.height)) + pad);
      return { x: left, y: top, width: right - left, height: bottom - top };
    };
    const setView = (inset = null, district = "") => {
      activeInset = inset;
      view = district ? districtBox(district) : insetView(inset);
      map.setAttribute("viewBox", [view.x, view.y, view.width, view.height].join(" "));
      for (const group of [mainRegions, ...insets]) {
        if (!group) continue;
        const visible = group === (inset || mainRegions);
        group.toggleAttribute("inert", !visible);
        if (visible) group.removeAttribute("aria-hidden");
        else group.setAttribute("aria-hidden", "true");
        for (const link of group.querySelectorAll("a[data-region]")) {
          const outside = Boolean(district && districtOf(link) !== district);
          link.classList.toggle("is-muted", outside);
          link.setAttribute("tabindex", visible && !outside ? "0" : "-1");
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
      if (activeInset || view !== whole) {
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
      if (area.value.startsWith("FD-")) setView(null, area.value);
      else setView(area.value === "" ? null : insets[Number(area.value)]);
    });
    owner?.addEventListener("map-region:pick", (event) => {
      if (dialog.open && event.detail.centre) locate(event.detail.code);
    });

    // Масштабирование относительно указателя или середины между пальцами.
    const pointers = new Map();
    let drag;
    let pinch;
    let dragged = false;
    let wheel = 0;
    let lastWheel = 0;
    const moveStep = (delta, point) => zoom(Math.max(0, Math.min(SCALES.length - 1, step + delta)), false, point);
    scroll.addEventListener("wheel", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || !event.deltaY) return;
      event.preventDefault();
      if (event.timeStamp - lastWheel > 180 || wheel * event.deltaY < 0) wheel = 0;
      lastWheel = event.timeStamp;
      wheel += event.deltaMode ? event.deltaY * 40 : event.deltaY;
      if (Math.abs(wheel) >= 70) {
        moveStep(-Math.sign(wheel), event);
        wheel = 0;
      }
    }, { passive: false });
    scroll.addEventListener("keydown", (event) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "0") reset.click();
      else if (event.key === "+" || event.key === "=") moveStep(1);
      else if (event.key === "-") moveStep(-1);
      else return;
      event.preventDefault();
    });
    const resume = () => {
      const [a, b] = pointers.values();
      drag = a && { x: a.clientX, y: a.clientY, left: scroll.scrollLeft, top: scroll.scrollTop };
      pinch = b && { distance: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY), step };
    };
    scroll.addEventListener("dragstart", (event) => event.preventDefault());
    scroll.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      if (!pointers.size) dragged = false;
      pointers.set(event.pointerId, event);
      resume();
      if (pinch) dragged = true;
    });
    scroll.addEventListener("pointermove", (event) => {
      if (!pointers.has(event.pointerId)) return;
      pointers.set(event.pointerId, event);
      if (pinch) {
        const [a, b] = pointers.values();
        const distance = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
        const wanted = SCALES[pinch.step] * distance / Math.max(1, pinch.distance);
        const next = SCALES.reduce((best, value, i) =>
          Math.abs(value - wanted) < Math.abs(SCALES[best] - wanted) ? i : best, 0);
        zoom(next, false, { clientX: (a.clientX + b.clientX) / 2, clientY: (a.clientY + b.clientY) / 2 });
        return;
      }
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      if (!dragged && Math.hypot(dx, dy) < 5) return;
      if (!scroll.hasPointerCapture(event.pointerId)) scroll.setPointerCapture(event.pointerId);
      dragged = true;
      scroll.setAttribute("data-map-dragging", "");
      scroll.scrollTo(drag.left - dx, drag.top - dy);
    });
    for (const type of ["pointerup", "pointercancel", "pointerleave", "lostpointercapture"]) {
      scroll.addEventListener(type, (event) => {
        // При передаче захвата от контура к области прокрутки прежний
        // элемент тоже получает lostpointercapture. Жест при этом продолжается.
        if (type === "lostpointercapture" && event.target !== scroll) return;
        if (!pointers.delete(event.pointerId)) return;
        resume();
        if (!pointers.size) scroll.removeAttribute("data-map-dragging");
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
    let trigger = this.opener;
    const openMap = (button, district = "") => {
      trigger = button;
      trigger.focus({ preventScroll: true });
      overview.style.height = overview.offsetHeight + "px";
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
      const live = this.closest("rl-live-map");
      live?.stop?.();
      const years = live?.lens?.placeHandle(stage);
      dialog.querySelector("[data-viewer-period]").textContent = years || index?.dataset.mapPeriod || live?.year || "";
      dialog.showModal();
      if (area) area.value = district;
      setView(null, district);
      if (!district && this.dataset.mapFocus) locate(this.dataset.mapFocus);
      this.resizeObserver.observe(scroll);
    };
    this.opener.addEventListener("click", () => openMap(this.opener));
    const districts = liveMap?.querySelector(".home-districts");
    if (districts && area) {
      districts.open = matchMedia("(min-width: 1181px)").matches;
      for (const link of districts.querySelectorAll("[data-district]")) {
        // WebKit может пропустить ссылки при обходе клавишей Tab.
        link.tabIndex = 0;
        link.setAttribute("aria-haspopup", "dialog");
        link.addEventListener("click", (event) => {
          if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          openMap(link, link.dataset.district);
        });
      }
    }
    dialog.addEventListener("close", () => {
      pointers.clear();
      scroll.removeAttribute("data-map-dragging");
      overview.append(map);
      liveMap?.lens?.placeHandle(overview);
      this.resizeObserver.disconnect();
      overview.style.removeProperty("height");
      fitOverview();
      for (const group of [mainRegions, ...insets]) {
        if (!group) continue;
        group.removeAttribute("inert");
        group.removeAttribute("aria-hidden");
        for (const link of group.querySelectorAll("a[data-region]")) {
          link.classList.remove("is-muted");
          if (group === mainRegions) link.removeAttribute("tabindex");
          else link.setAttribute("tabindex", "-1");
        }
      }
      symbols.forEach(([circle, radius]) => circle.setAttribute("r", radius));
      if (index) indexParent.insertBefore(index, indexNext);
      if (legend) {
        owner.insertBefore(legend, legendNext);
        legendBox.open = false;
      }
      if (area) area.value = "";
      trigger.focus({ preventScroll: true });
    });
  }

  disconnectedCallback() {
    this.resizeObserver?.disconnect();
    this.overviewObserver?.disconnect();
  }
}

customElements.define("rl-map-viewer", MapViewer);

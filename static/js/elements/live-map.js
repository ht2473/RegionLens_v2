/* Живая карта <rl-live-map>: карточки региона, перебор годов, поиск и перечни крайних
   поверх серверной карты. Всё показанное приходит готовым в кадрах (apps/core/showcase.py);
   ячейки data-live необязательны. */

const FRAME_DELAY = 800;
const CARD_SHEET = window.matchMedia("(max-width: 720px)");

function regionUrl(path) {
  const url = new URL(path, location.origin);
  if (url.origin !== location.origin || url.protocol !== location.protocol) {
    throw new TypeError("Invalid region URL");
  }
  return url;
}

class LiveMap extends HTMLElement {
  connectedCallback() {
    const source = document.getElementById(this.dataset.state);
    if (!source) {
      return;
    }
    this.state = JSON.parse(source.textContent);
    this.frames = { [String(this.state.year)]: this.state.frame };
    this.year = this.state.year;
    this.hovered = null;
    this.marked = null;
    this.timer = null;
    this.loading = null;

    // Фигуры субъекта: одна на общей карте и ещё одна во врезке у малых регионов.
    this.index = new Map(this.state.codes.map((code, position) => [code, position]));
    this.shapes = new Map();
    this.querySelectorAll("[data-geo-map] [data-region]").forEach((shape) => {
      const code = shape.dataset.region;
      if (!this.shapes.has(code)) {
        this.shapes.set(code, []);
      }
      this.shapes.get(code).push(shape);
    });

    this.slots = {};
    this.querySelectorAll("[data-live]").forEach((node) => {
      this.slots[node.dataset.live] = node;
    });
    if (!this.state.names) {
      const names = new Map(Array.from(this.slots["region-select"].options, o => [o.value, o.text]));
      this.state.names = this.state.codes.map(code => names.get(code));
      this.state.links = this.state.codes.map(code => this.shapes.get(code)?.[0].getAttribute("href"));
    }
    this.panel = document.getElementById(this.dataset.cardPanel);
    this.card = this.querySelector(".live-map__card");
    this.overviewTitle = this.slots["preview-name"]?.textContent;

    // При возврате назад WebKit может восстановить поля следующего кадра.
    // Выбор в форме должен совпадать с уже показанной картой.
    this.syncSelection = () => {
      if (this.slots["series-select"]) this.slots["series-select"].value = this.state.series;
      if (this.slots["year-select"]) this.slots["year-select"].value = String(this.year);
      if (this.slots.range) this.slots.range.value = String(this.year);
    };
    this.syncSelection();
    window.addEventListener("pageshow", this.syncSelection);
    this.bind();
    if (this.state.summaries) {
      this.local = this.closest("#indicator-page")?.querySelector("[data-local-choice]");
      if (this.local) {
        this.local.closest("[data-local-band]").hidden = false;
        this.local.onchange = () => {
          this.state.home = this.local.value || null;
          this.paintSummary(this.frames[String(this.year)]);
          const url = new URL(location.href);
          if (this.local.value) url.searchParams.set("territory", this.local.value);
          else url.searchParams.delete("territory");
          history.replaceState(history.state, "", url);
        };
        this.paintSummary(this.state.frame);
      }
    }
    if (this.querySelector("[data-lens-toggle]")) {
      import("./time-lens.js").then(({ TimeLens }) => {
        if (this.isConnected) this.lens = new TimeLens(this);
      });
    }
    this.revealChoice();
    this.fitBounds();
    this.onResize = () => this.fitBounds();
    window.addEventListener("resize", this.onResize);
  }

  disconnectedCallback() {
    this.stop();
    this.lens?.request?.abort();
    this.cardRequest?.abort();
    window.removeEventListener("resize", this.onResize);
    window.removeEventListener("pageshow", this.syncSelection);
    this.panelEvents?.abort();
  }

  /** Выделить округ с легенды на общей карте и на врезках. */
  bindDistricts(map) {
    const legend = this.querySelector(".home-districts");
    if (!legend || !this.state.districts) return;
    const preview = (district) => {
      for (const [code, shapes] of this.shapes) {
        const outside = Boolean(district && this.state.districts[code] !== district);
        for (const shape of shapes) shape.classList.toggle("is-outside-district", outside);
      }
    };
    for (const link of legend.querySelectorAll("[data-district]")) {
      const show = () => {
        if (legend.open && !map.closest("dialog")) preview(link.dataset.district);
      };
      link.addEventListener("pointerenter", (event) => {
        if (event.pointerType !== "touch") show();
      });
      link.addEventListener("focus", () => {
        if (link.matches(":focus-visible")) show();
      });
      for (const event of ["pointerleave", "blur", "click"]) {
        link.addEventListener(event, () => preview(null));
      }
    }
    legend.addEventListener("toggle", () => {
      if (!legend.open) preview(null);
    });
  }

  /** Подключить обработчики наведения, щелчка, ползунка и поиска. */
  bind() {
    const map = this.querySelector("[data-geo-map]");
    if (map) {
      this.bindDistricts(map);
      for (const shape of map.querySelectorAll("a[data-region]")) {
        const label = shape.querySelector("title");
        if (label) {
          shape.setAttribute("aria-label", label.textContent.trim());
          label.remove();
        }
      }
      map.addEventListener("pointerover", (event) => {
        if (event.pointerType === "touch" || this.panel?.matches(":modal, :popover-open") || event.buttons) {
          return;
        }
        const code = this.codeAt(event.target);
        this.showCard(code || null);
      });
      map.addEventListener("pointerleave", () => this.showCard(null));
      map.addEventListener("focusout", () => this.showCard(null));
      map.addEventListener("focusin", (event) => {
        const code = this.codeAt(event.target);
        if (code && !this.panel?.open) {
          this.showCard(code);
        }
      });
      map.addEventListener("click", (event) => {
        const code = this.codeAt(event.target);
        // Щелчок с модификатором — обычная ссылка.
        if (!code || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) {
          return;
        }
        event.preventDefault();
        if (event.detail === 0 || code === this.codeAt(document.elementFromPoint(event.clientX, event.clientY))) {
          if (this.lens?.active) this.lens.pin(code);
          else this.openCard(code, event.target.closest("[data-region]"));
        }
      });
    }

    const year = this.slots["year-select"];
    year?.addEventListener("change", () => {
      if (this.lens?.active) {
        this.stop();
        this.setYear(Number(year.value));
      } else {
        year.form.requestSubmit();
      }
    });

    const range = this.slots.range;
    if (range) {
      range.addEventListener("input", () => {
        this.stop();
        this.setYear(Number(range.value));
      });
      // Кадры забираются при первом касании ползунка.
      range.addEventListener("pointerdown", () => this.load(), { once: true });
      range.addEventListener("focus", () => this.load(), { once: true });
    }

    if (this.slots.play) {
      this.slots.play.addEventListener("click", () => {
        if (this.timer !== null) {
          this.stop();
        } else {
          this.play();
        }
      });
    }

    const find = this.slots.find;
    if (find) {
      find.addEventListener("change", () => {
        const code = this.codeByName(find.value);
        if (code) {
          this.openCard(code, find);
        }
      });
      find.form.addEventListener("submit", (event) => {
        const code = this.codeByName(find.value);
        if (code) {
          event.preventDefault();
          this.openCard(code, find);
        }
      });
    }

    const region = this.slots["region-select"];
    region?.addEventListener("change", () => {
      if (this.lens?.active) {
        this.lens.pin(region.value);
      } else if (region.value) {
        this.openCard(region.value, region);
        region.value = "";
      }
    });

    if (this.panel) {
      this.panelEvents = new AbortController();
      const signal = this.panelEvents.signal;
      this.panel.addEventListener("toggle", (event) => {
        // Закрытие окна обрабатывает close, а панели — toggle.
        if (event.newState === "closed" && this.panel.hasAttribute("popover")) {
          this.mark(null);
        }
      }, { signal });
      this.panel.addEventListener("close", () => {
        this.mark(null);
        this.cardOpener?.focus({ preventScroll: true });
      }, { signal });
      this.panel.addEventListener("click", (event) => {
        if (!event.target.closest("[data-region-card-close]")) {
          return;
        }
        this.cardRequest?.abort();
        if (this.panel.open) {
          this.panel.close();
        } else {
          this.panel.hidePopover();
        }
      }, { signal });
      CARD_SHEET.addEventListener("change", () => {
        if (this.panel.open) {
          this.panel.close();
        } else if (this.panel.matches(":popover-open")) {
          this.panel.hidePopover();
        }
      }, { signal });
    }

    // Обработчики — на перечнях: строки переписываются при смене года.
    [this.slots.top, this.slots.bottom].forEach((list) => {
      if (!list) {
        return;
      }
      list.addEventListener("pointerover", (event) => this.pointAt(this.codeInList(event.target)));
      list.addEventListener("focusin", (event) => this.pointAt(this.codeInList(event.target)));
      list.addEventListener("pointerleave", () => this.pointAt(null));
      list.addEventListener("focusout", () => this.pointAt(null));
      list.addEventListener("click", (event) => {
        const code = this.codeInList(event.target);
        if (!code || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) {
          return;
        }
        event.preventDefault();
        this.openCard(code, event.target.closest("a[data-code]"));
      });
    });
  }

  /** Код региона строки перечня крайних. */
  codeInList(node) {
    const link = node && node.closest ? node.closest("[data-code]") : null;
    return link ? link.dataset.code : null;
  }

  /**
   * Показать регион строки перечня на карте и в карточке под указателем;
   * без строки — вернуть отметку региона, чья карточка открыта.
   *
   * @param {string|null} code код субъекта
   */
  pointAt(code) {
    this.highlight(code !== null ? code : this.marked);
    this.showCard(code);
  }

  /** Прокрутить полосу выбора к выбранному показателю, не двигая страницу. */
  revealChoice() {
    const chosen = this.querySelector('.choice-chip[aria-current="true"]');
    const strip = chosen ? chosen.closest(".choice-list") : null;
    if (!strip || strip.scrollWidth <= strip.clientWidth) {
      return;
    }
    const item = chosen.parentElement;
    const start = item.offsetLeft - strip.offsetLeft;
    const end = start + item.offsetWidth;
    if (end > strip.scrollLeft + strip.clientWidth || start < strip.scrollLeft) {
      strip.scrollLeft = Math.max(0, end - strip.clientWidth + item.offsetWidth / 2);
    }
  }

  /** Код субъекта, к фигуре которого относится элемент. */
  codeAt(node) {
    const shape = node && node.closest ? node.closest("[data-region]") : null;
    return shape ? shape.dataset.region : null;
  }

  /** Код субъекта по названию, введённому в поиск; регистр не важен. */
  codeByName(value) {
    const wanted = value.trim().toLocaleLowerCase();
    if (!wanted) {
      return null;
    }
    const position = this.state.names.findIndex((name) => name.toLocaleLowerCase() === wanted);
    return position >= 0 ? this.state.codes[position] : null;
  }

  /* --- Карточка под указателем ------------------------------------------------------ */

  /**
   * Показать в карточке субъект под указателем; без указателя — мой регион или Россию.
   *
   * @param {string|null} code код субъекта
   */
  showCard(code) {
    this.hovered = code;
    this.lens?.describe();
    if (this.overviewTitle) {
      const index = this.index.get(code);
      this.slots["preview-name"].textContent = this.state.names[index] || this.overviewTitle;
      for (const link of this.querySelectorAll("[data-district]")) {
        link.classList.toggle("is-current", this.state.districts?.[code] === link.dataset.district);
      }
      const capital = this.slots["preview-capital"];
      capital.textContent = this.state.capitals[index] || "";
      capital.hidden = !capital.textContent;
      return;
    }
    const frame = this.frames[String(this.year)];
    const shown = code === null ? this.state.home : code;
    const position = shown === null ? -1 : this.index.get(shown);
    if (!frame || position === undefined || position < 0) {
      this.showCountry(frame);
      return;
    }
    const labels = this.card.dataset;
    const value = frame.values[position];
    this.slots["card-label"].textContent = code === null ? labels.labelHome : labels.labelHover;
    this.slots["card-name"].textContent = this.state.names[position];
    this.slots["card-value"].textContent = value || "—";
    this.slots["card-place-line"].hidden = !value;
    this.slots["card-place"].textContent = frame.places[position];
    this.slots["card-standing"].textContent = frame.standings[position];
    this.slots["card-standing"].className = `verdict verdict--${frame.tones[position] || "neutral"}`;
    this.slots["card-versus"].textContent = value ? frame.versus[position] : this.dataset.labelMissing;
    this.slots["card-versus"].hidden = value ? !frame.versus[position] : false;
  }

  /**
   * Показать в карточке значение по России за год кадра.
   *
   * @param {object|undefined} frame кадр года
   */
  showCountry(frame) {
    const labels = this.card.dataset;
    this.slots["card-label"].textContent = labels.labelCountry;
    this.slots["card-name"].textContent = labels.countryName;
    this.slots["card-value"].textContent = (frame && frame.country) || "—";
    this.slots["card-place-line"].hidden = true;
    this.slots["card-versus"].hidden = true;
  }

  /* --- Карточка региона ------------------------------------------------------------- */

  /**
   * Открыть короткий паспорт региона во всплывающей панели.
   *
   * @param {string} code код субъекта
   * @param {Element} opener элемент, вызвавший карточку
   */
  async openCard(code, opener) {
    const position = this.index.get(code);
    if (position === undefined || !this.panel) {
      return;
    }
    this.stop();
    const selectedYear = this.year;
    const viewer = opener?.closest(".map-viewer");
    this.cardRequest?.abort();
    const request = new AbortController();
    this.cardRequest = request;
    const body = this.panel.querySelector("[data-region-card-body]");
    body.setAttribute("aria-busy", "true");
    try {
      const url = regionUrl(this.state.cards[position]);
      if (this.state.series) url.searchParams.set("series", this.state.series);
      const response = await fetch(url, {
        redirect: "error",
        headers: { Accept: "text/html" },
        signal: request.signal,
      });
      if (!response.ok) {
        throw new Error(String(response.status));
      }
      const markup = await response.text();
      if (request.signal.aborted || (viewer && !viewer.open)) {
        return;
      }
      body.innerHTML = markup;
      const selection = body.querySelector("[data-card-selection]");
      const frame = this.frames[String(selectedYear)];
      if (selection && frame) {
        const value = frame.values[position];
        const label = this.querySelector(".live-map__head h1, .live-map__head .page-head__title");
        const title = label?.textContent.trim() || String(selectedYear);
        const figure = value ? [value, this.state.unit].join(" ") : this.dataset.labelMissing;
        selection.querySelector("[data-card-figure]").textContent = [title, figure].join(" · ");
        const compare = selection.querySelector("[data-card-compare]");
        const url = new URL(compare.href);
        url.searchParams.set("series", this.state.series);
        url.searchParams.set("year", selectedYear);
        url.searchParams.set("territory", code);
        compare.href = url.href;
        selection.hidden = false;
      }
    } catch (error) {
      if (!request.signal.aborted && (!viewer || viewer.open)) {
        window.location.assign(regionUrl(this.state.links[position]).href);
      }
      return;
    } finally {
      if (this.cardRequest === request) {
        body.removeAttribute("aria-busy");
      }
    }
    this.cardOpener = opener;
    if (viewer || CARD_SHEET.matches) {
      this.panel.removeAttribute("popover");
      if (!this.panel.open) {
        this.panel.showModal();
      }
    } else {
      this.panel.setAttribute("popover", "");
      if (!this.panel.matches(":popover-open")) {
        this.panel.showPopover();
      }
    }
    this.mark(code);
    this.showCard(code);
    const scroll = body.querySelector(".region-card__content");
    if (scroll.scrollHeight > scroll.clientHeight) {
      scroll.tabIndex = 0;
    }
    const heading = body.querySelector("h2");
    if (heading) {
      heading.setAttribute("tabindex", "-1");
      heading.focus({ preventScroll: true });
    }
  }

  /**
   * Отметить субъект на карте обводкой или снять отметку.
   *
   * @param {string|null} code код субъекта
   */
  mark(code) {
    this.marked = code;
    this.highlight(code);
  }

  /**
   * Обвести субъект на карте, не меняя отметки открытой карточки.
   *
   * @param {string|null} code код субъекта
   */
  highlight(code) {
    this.querySelectorAll("[data-region].is-highlighted").forEach((shape) => {
      shape.classList.remove("is-highlighted");
    });
    if (code !== null) {
      (this.shapes.get(code) || []).forEach((shape) => shape.classList.add("is-highlighted"));
    }
  }

  /* --- Годы ------------------------------------------------------------------------- */

  /** Забрать кадры всех годов; повторный вызов ждёт тот же ответ. */
  load() {
    if (!this.loading) {
      this.loading = fetch(this.state.framesUrl, { headers: { Accept: "application/json" } })
        .then((response) => {
          if (!response.ok) {
            throw new Error(String(response.status));
          }
          return response.json();
        })
        .then((payload) => {
          Object.assign(this.frames, payload.frames);
        })
        .catch(() => {
          // Кадры не пришли — повтор при следующем касании.
          this.loading = null;
        });
    }
    return this.loading;
  }

  /**
   * Показать карту за год.
   *
   * @param {number} year год
   */
  async setYear(year) {
    this.requestedYear = year;
    if (!this.frames[String(year)]) {
      await this.load();
    }
    // Рисуется последний выбранный год.
    if (!this.isConnected || this.requestedYear !== year) return;
    if (!this.frames[String(year)]) {
      this.stop();
      this.syncSelection();
      this.reveal("load-error", true);
      return;
    }
    this.reveal("load-error", false);
    this.year = year;
    this.paint(this.frames[String(year)]);
  }

  /**
   * Перекрасить карту и переписать подписи по кадру года.
   *
   * @param {object} frame кадр, собранный сервером
   */
  paint(frame) {
    const unit = this.state.unit;
    this.state.codes.forEach((code, position) => {
      const index = frame.classes[position];
      const fill = index === null || index === undefined ? this.state.noData : `var(${frame.palette[index]})`;
      const value = frame.values[position];
      const title = value ? `${this.state.names[position]}: ${value} ${unit}` : this.state.names[position];
      (this.shapes.get(code) || []).forEach((shape) => {
        shape.dataset.class = index === null || index === undefined ? "" : String(index);
        const use = shape.querySelector("use");
        if (use) {
          use.setAttribute("fill", fill);
        }
        shape.setAttribute("aria-label", title);
      });
    });

    this.setSlotText("year", String(frame.year));
    this.setSlotText("year-output", String(frame.year));
    if (this.slots.range) {
      this.slots.range.value = String(frame.year);
    }
    if (this.slots["year-select"]) {
      this.slots["year-select"].value = String(frame.year);
    }
    if (frame.highest) {
      this.setSlotText("highest-name", frame.highest.name);
      this.setSlotText("highest-value", frame.highest.value);
    }
    if (frame.lowest) {
      this.setSlotText("lowest-name", frame.lowest.name);
      this.setSlotText("lowest-value", frame.lowest.value);
    }
    this.setSlotText("country", frame.country);
    this.reveal("country-line", Boolean(frame.country));
    this.setSlotText("missing-count", String(frame.missing));
    this.reveal("missing", Boolean(frame.missing));
    this.paintLegend(frame.legend);
    this.paintLeaders(this.slots.top, frame, frame.top);
    this.paintLeaders(this.slots.bottom, frame, frame.bottom);

    if (this.card) this.showCard(this.hovered);
    for (const link of this.querySelectorAll("[data-live-link]")) {
      const url = new URL(link.href);
      url.searchParams.set("year", frame.year);
      link.href = url.href;
    }
    if (this.state.summaries) this.paintSummary(frame);
    this.remember(frame.year);
    this.lens?.paint();
  }

  /** Сводка и переходы со страницы показателя относятся к году на карте. */
  paintSummary(frame) {
    const page = this.closest("#indicator-page");
    const summary = this.state.summaries[frame.year];
    if (!page || !summary) return;
    const field = (name) => page.querySelector(`[data-summary="${name}"]`);
    field("year").textContent = frame.year;
    const plot = page.querySelector('[data-options="indicator-timeline-option"]');
    if (plot) {
      plot.parentElement.querySelector("[data-timeline-controls]").dataset.year = frame.year;
      plot.timeline?.showYear?.(frame.year);
    }
    field("regions").textContent = summary.regions;
    field("median").textContent = summary.median;
    field("difference").hidden = !summary.gap;
    field("gap").textContent = summary.gap;
    for (const side of ["bottom", "top"]) {
      const index = frame[side][0][0];
      field(side).textContent = frame.values[index];
      const link = field(side + "-name");
      link.textContent = this.state.names[index];
      link.href = this.state.links[index];
    }
    const code = this.local?.value;
    if (this.local) {
      const value = page.querySelector("[data-local-value]");
      const country = page.querySelector("[data-local-country]");
      const trend = page.querySelector("[data-local-trend]");
      const reading = frame.values[this.index.get(code)];
      const unit = this.state.unit;
      value.textContent = code ? (reading ? reading + " " + unit : this.dataset.labelMissing) : "";
      country.textContent = frame.country ? country.dataset.label + " · " + frame.country + " " + unit : "";
      const delta = summary.changes[this.index.get(code)];
      trend.textContent = delta ? trend.dataset.label + " · " + delta + " " +
        (unit.startsWith("%") ? trend.dataset.points : unit) : "";
    }
    for (const link of page.querySelectorAll("#export-menu [data-document]")) {
      const target = new URL(link.href);
      target.searchParams.set("year", frame.year);
      if (code) target.searchParams.set("regions", code);
      else target.searchParams.delete("regions");
      link.href = target.href;
    }
    for (const link of page.querySelectorAll("[data-summary-link]")) {
      const scope = new URL(link.href);
      if (code) scope.searchParams.set("territory", code);
      else scope.searchParams.delete("territory");
      scope.searchParams.set("year", frame.year);
      link.href = scope.href;
    }
  }

  /**
   * Записать текст в ячейку, если она есть в разметке.
   *
   * @param {string} name имя ячейки (data-live)
   * @param {string} text текст
   */
  setSlotText(name, text) {
    if (this.slots[name]) {
      this.slots[name].textContent = text;
    }
  }

  /**
   * Показать или скрыть ячейку, если она есть в разметке.
   *
   * @param {string} name имя ячейки (data-live)
   * @param {boolean} visible показывать ли
   */
  reveal(name, visible) {
    if (this.slots[name]) {
      this.slots[name].hidden = !visible;
    }
  }

  /**
   * Переписать перечень крайних регионов по кадру года (как catalog/partials/_leader_row.html).
   *
   * @param {HTMLElement|undefined} list перечень
   * @param {object} frame кадр
   * @param {Array<[number, string]>|undefined} rows номера регионов и длины полосок
   */
  paintLeaders(list, frame, rows) {
    if (!list || !rows) {
      return;
    }
    const items = rows.map(([position, share]) => {
      const item = document.createElement("li");
      item.className = "leader-list__item";
      const link = document.createElement("a");
      link.className = "leader-list__name";
      link.href = regionUrl(this.state.links[position]).href;
      link.dataset.code = this.state.codes[position];
      link.textContent = this.state.names[position];
      const value = document.createElement("span");
      value.className = "leader-list__value numeric";
      value.textContent = frame.values[position];
      item.append(link, value);
      if (share) {
        const bar = document.createElement("span");
        bar.className = "leader-list__bar";
        bar.setAttribute("aria-hidden", "true");
        bar.style.setProperty("--share", share);
        const index = frame.classes[position];
        if (index !== null && index !== undefined) {
          bar.style.setProperty("--bar", `var(${frame.palette[index]})`);
        }
        item.append(bar);
      }
      return item;
    });
    list.replaceChildren(...items);
  }

  /**
   * Переписать легенду по кадру года (как core/partials/_live_legend.html).
   *
   * @param {Array<{colour: string, range: string, lower: string, upper: string}>} legend классы
   */
  paintLegend(legend) {
    const list = this.slots.legend;
    if (list) {
      list.replaceChildren(
        ...legend.map((entry) => {
          const item = document.createElement("li");
          item.className = "live-legend__item";
          item.title = entry.range;
          const swatch = document.createElement("span");
          swatch.className = "live-legend__swatch";
          swatch.style.backgroundColor = `var(${entry.colour})`;
          item.append(swatch);
          return item;
        })
      );
    }

    const bounds = this.slots.bounds;
    if (bounds && legend.length) {
      const bound = (text, share) => {
        const item = document.createElement("li");
        item.style.setProperty("--at", `${Math.round(share * 100)}%`);
        item.textContent = text;
        return item;
      };
      bounds.replaceChildren(
        bound(legend[0].lower, 0),
        ...legend.map((entry, index) => bound(entry.upper, (index + 1) / legend.length))
      );
      this.fitBounds();
    }
  }

  /** Скрыть внутренние границы, наезжающие на соседние; крайние остаются. */
  fitBounds() {
    const bounds = this.slots.bounds;
    if (!bounds) {
      return;
    }
    const items = [...bounds.children];
    items.forEach((item) => {
      item.style.visibility = "";
    });
    const GAP = 12;
    const last = items[items.length - 1];
    let edge = -Infinity;
    items.forEach((item, index) => {
      const box = item.getBoundingClientRect();
      const clashesEnd = item !== last && last && box.right + GAP > last.getBoundingClientRect().left;
      if (index > 0 && item !== last && (box.left < edge + GAP || clashesEnd)) {
        item.style.visibility = "hidden";
        return;
      }
      edge = box.right;
    });
  }

  /**
   * Записать год в адрес заменой текущей записи истории.
   *
   * @param {number} year год
   */
  remember(year) {
    const url = new URL(window.location.href);
    url.searchParams.set("series", this.state.series);
    if (year === this.state.years[this.state.years.length - 1]) {
      url.searchParams.delete("year");
    } else {
      url.searchParams.set("year", String(year));
    }
    window.history.replaceState(window.history.state, "", url);
  }

  /** Запустить перебор годов; с последнего года он начинается сначала. */
  async play() {
    const years = this.state.years;
    this.setPlaying(true);
    await this.load();
    // Воспроизведение могли остановить, пока шли кадры.
    if (!this.playing) {
      return;
    }
    let position = years.indexOf(this.year);
    if (position < 0 || position >= years.length - 1) {
      position = -1;
    }
    const step = () => {
      position += 1;
      this.setYear(years[position]);
      if (position >= years.length - 1) {
        this.stop();
      }
    };
    step();
    if (this.playing) {
      this.timer = window.setInterval(step, FRAME_DELAY);
    }
  }

  /** Остановить перебор годов. */
  stop() {
    if (this.timer !== null) {
      window.clearInterval(this.timer);
      this.timer = null;
    }
    this.setPlaying(false);
  }

  /**
   * Отметить кнопку воспроизведения: знак, подпись и состояние для программ чтения.
   *
   * @param {boolean} playing идёт ли перебор
   */
  setPlaying(playing) {
    this.playing = playing;
    const button = this.slots.play;
    if (!button) {
      return;
    }
    button.setAttribute("aria-pressed", playing ? "true" : "false");
    this.slots["play-label"].textContent = playing ? this.dataset.labelPause : this.dataset.labelPlay;
  }
}

if (!customElements.get("rl-live-map")) {
  customElements.define("rl-live-map", LiveMap);
}

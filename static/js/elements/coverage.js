/* Состояния регионов в выбранном году профиля покрытия. */

const nameKey = (name) => name.toLocaleLowerCase().replaceAll("ё", "е").trim();

class Coverage extends HTMLElement {
  connectedCallback() {
    if (this.ready) {
      return;
    }
    const data = JSON.parse(this.querySelector("script").textContent);
    const year = this.querySelector("#coverage-year");
    const region = this.querySelector("#coverage-region");
    const state = this.querySelector("#coverage-state");
    const list = this.querySelector("[data-coverage-regions]");
    const empty = this.querySelector("[data-coverage-empty]");
    const details = this.querySelector("details");
    const counts = this.querySelectorAll("[data-coverage-count]");
    const labels = new Map([...state.options].map((option) => [option.value, option.textContent]));

    const render = () => {
      const index = Number(year.value);
      counts.forEach((count) => {
        count.textContent = data.years[index].counts[count.dataset.coverageCount];
      });
      if (!details.open) {
        return;
      }
      const query = nameKey(region.value);
      const rows = data.regions.filter((item) =>
        (!state.value || state.value === item.states[index]) && nameKey(item.name).includes(query)
      ).map((item) => {
        const row = document.createElement("li");
        const name = document.createElement("b");
        const result = document.createElement("span");
        name.textContent = item.name;
        result.textContent = labels.get(item.states[index]);
        row.append(name, result);
        return row;
      });
      empty.hidden = rows.length !== 0;
      list.replaceChildren(...rows);
    };

    year.addEventListener("change", render);
    state.addEventListener("change", render);
    region.addEventListener("input", render);
    region.addEventListener("search", render);
    details.addEventListener("toggle", render);
    render();
    this.ready = true;
    this.hidden = false;
  }
}

customElements.define("rl-coverage", Coverage);

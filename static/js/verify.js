/* У поля файла нет name. Даже при обычной отправке формы уходит только SHA-256. */
const form = document.querySelector("[data-file-check]");
if (form && window.crypto?.subtle) {
  const picker = form.querySelector("[data-picker]");
  const input = picker.querySelector("input");
  const field = form.elements.sha256;
  const title = picker.querySelector("[data-file-title]");
  const hint = form.querySelector("#check-hint");
  const submit = form.querySelector("button");
  const status = form.querySelector("[data-check-state]");
  const details = form.querySelector("details");
  picker.hidden = false;
  function manual() {
    input.value = "";
    title.textContent = title.dataset.default;
    status.textContent = "";
    const valid = field.validity.valid;
    submit.disabled = !valid;
    field.setAttribute("aria-invalid", String(!valid && Boolean(field.value)));
    hint.classList.toggle("field__error", !valid && Boolean(field.value));
  }

  let change = 0;
  async function readFile() {
    const current = ++change;
    field.value = "";
    field.removeAttribute("aria-invalid");
    hint.classList.remove("field__error");
    submit.disabled = true;
    const file = input.files[0];
    title.textContent = file?.name || title.dataset.default;
    status.textContent = file ? status.dataset.reading : "";
    if (!file) return;
    // Web Crypto читает файл целиком. Для больших файлов доступен ввод готовой суммы.
    if (file.size > 128 * 1024 * 1024) {
      status.textContent = status.dataset.large;
      details.open = true;
      return;
    }
    try {
      const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
      if (current !== change) return;
      field.value = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
      status.textContent = status.dataset.ready;
      submit.disabled = false;
    } catch {
      if (current === change) {
        status.textContent = status.dataset.error;
        details.open = true;
      }
    }
  }

  input.addEventListener("change", readFile);
  field.addEventListener("input", () => {
    change += 1;
    manual();
  });
  field.addEventListener("paste", (event) => {
    const text = event.clipboardData?.getData("text/plain");
    if (!text) return;
    event.preventDefault();
    field.setRangeText(text.trim(), field.selectionStart, field.selectionEnd, "end");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  function restore() {
    details.open = Boolean(field.value && !input.files.length);
    if (input.files.length) readFile();
    else manual();
  }
  restore();
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) restore();
  });
  field.addEventListener("invalid", () => { details.open = true; });
}

/* У поля файла нет name. Даже при обычной отправке формы уходит только SHA-256. */
const form = document.querySelector("[data-file-check]");
if (form && window.crypto?.subtle) {
  const picker = form.querySelector("[data-picker]");
  const input = picker.querySelector("input");
  const field = form.elements.sha256;
  const submit = form.querySelector("button");
  const status = form.querySelector("[data-check-state]");
  const details = form.querySelector("details");
  picker.hidden = false;
  details.open = false;
  submit.disabled = true;

  let change = 0;
  input.addEventListener("change", async () => {
    const current = ++change;
    field.value = "";
    submit.disabled = true;
    const file = input.files[0];
    status.textContent = file ? status.dataset.reading : "";
    if (!file) return;
    // Web Crypto читает файл целиком. Для больших файлов доступен ввод готовой суммы.
    if (file.size > 128 * 1024 * 1024) {
      status.textContent = status.dataset.error;
      details.open = true;
      return;
    }
    try {
      const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
      if (current !== change) return;
      field.value = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
      status.textContent = "";
      submit.disabled = false;
    } catch {
      if (current === change) status.textContent = status.dataset.error;
    }
  });
  field.addEventListener("input", () => {
    change += 1;
    input.value = "";
    status.textContent = "";
    submit.disabled = !field.validity.valid;
  });
  field.addEventListener("invalid", () => { details.open = true; });
}

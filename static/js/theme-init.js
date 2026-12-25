/* Применение выбранной темы до отрисовки, без вспышки светлого фона; синхронно в head. */

(function () {
  // До загрузки модулей оставляем место под их элементы управления.
  document.documentElement.setAttribute("data-js", "");
  // При ошибке загрузки возвращаем обычные ссылки и ручную отправку форм.
  document.addEventListener("error", function (event) {
    if (event.target instanceof HTMLScriptElement && event.target.hasAttribute("data-app-entry")) {
      document.documentElement.removeAttribute("data-js");
    }
  }, true);
  var stored = null;
  try {
    stored = window.localStorage.getItem("regionlens:theme");
  } catch (error) {
    /* Локальное хранилище недоступно — остаётся системное оформление. */
  }
  if (stored === "light" || stored === "dark") {
    document.documentElement.setAttribute("data-theme", stored);
  }
})();

"""Сборка обложки для ссылок из знака, шрифтов и панорам атласа через Playwright."""

from __future__ import annotations

import base64
from pathlib import Path

from playwright.sync_api import sync_playwright

STATIC = Path(__file__).resolve().parents[1] / "static"
TARGET = STATIC / "img" / "og-cover.png"
WIDTH, HEIGHT = 1200, 630


def _asset(path: str, mime: str = "image/svg+xml") -> str:
    """Встроить ресурс в страницу для сборки без сервера."""
    data = base64.b64encode((STATIC / path).read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}"


def page() -> str:
    """Каждый столбец кадрирует свою панораму по главной достопримечательности."""
    wordmark = (STATIC / "img/wordmark.svg").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><style>
{(STATIC / "css/tokens.css").read_text(encoding="utf-8")}
:root {{ color-scheme: light; }}
@font-face {{ font-family: Onest; font-weight: 100 900;
  src: url("{_asset("fonts/onest-latin.woff2", "font/woff2")}"); }}
@font-face {{ font-family: Onest; font-weight: 100 900;
  src: url("{_asset("fonts/onest-cyrillic.woff2", "font/woff2")}"); unicode-range: U+0400-04FF; }}
body {{ margin: 0; background: var(--surface-base); color: var(--text-primary); }}
.brand {{ position: absolute; top: 90px; left: 61px; width: 341px; fill: var(--brand-ink); }}
h1 {{ position: absolute; top: 241px; left: 61px; margin: 0;
  font: normal 64px/1 var(--font-display); letter-spacing: -.065em; }}
em {{ color: var(--accent); }}
p {{ position: absolute; top: 414px; left: 61px; margin: 0; color: var(--text-secondary);
  font: 400 26px/1.33 var(--font-sans); letter-spacing: -.015em; }}
.sun {{ position: absolute; top: 126px; left: 653px; width: 98px; height: 98px;
  border-radius: 50%; background: var(--brand-sun); }}
.atlas {{ position: absolute; right: 56px; bottom: 77px; display: flex;
  align-items: flex-end; gap: 19px; }}
.atlas img {{ width: 165px; object-fit: cover; object-position: var(--focus) center;
  clip-path: polygon(0 84px, 100% 0, 100% 100%, 0 100%); }}
.smolensk {{ height: 286px; --focus: 74%; }}
.kazan {{ height: 389px; --focus: 76%; }}
.vostochny {{ height: 491px; --focus: 71%; }}
</style></head><body>
  <svg class="brand" viewBox="0 0 466 100">
    <image href="{_asset("img/logo.svg")}" width="100" height="100"/>
    <g transform="translate(114 0)">{wordmark}</g>
  </svg>
  <h1>Регионы России<br><em>в цифрах</em></h1>
  <p>Интерактивные карты, рейтинги<br>и сравнительный анализ<br>
    социально-экономических показателей.</p>
  <div class="sun"></div>
  <div class="atlas">
    <img class="smolensk" alt="Смоленск" src="{_asset("img/atlas/smo.svg")}">
    <img class="kazan" alt="Казань" src="{_asset("img/atlas/ta.svg")}">
    <img class="vostochny" alt="Восточный" src="{_asset("img/atlas/amu.svg")}#night-mode">
  </div>
</body></html>"""


def build() -> None:
    """Дождаться загрузки панорам и шрифтов перед сохранением."""
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        view = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, color_scheme="light")
        view.set_content(page())
        view.evaluate("document.fonts.ready")
        view.evaluate("Promise.all(Array.from(document.images, image => image.decode()))")
        view.screenshot(path=str(TARGET))
        browser.close()
    print(f"Обложка записана: {TARGET.name} ({TARGET.stat().st_size} байт)")


if __name__ == "__main__":
    build()

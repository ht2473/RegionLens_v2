"""Карта и полоса значений для печати по готовым координатам и классам холста."""

from __future__ import annotations

import io
import math
from functools import cache
from pathlib import Path
from typing import Any

from django.conf import settings
from django.utils.translation import gettext
from PIL import Image, ImageChops, ImageDraw, ImageFont

from apps.core.templatetags.formatting import ru_number
from apps.maps.cartogram import CANVAS_WIDTH, InsetLayout, Layout, layout, symbol_radius
from apps.maps.panel import MARKS_SYMBOLS, MODE_GEOGRAPHIC

from ..renderers.fonts import _find_cyrillic_font
from ..renderers.palette import _DECLARATION

WIDTH = int(CANVAS_WIDTH)
MARGIN = 100
LEGEND_HEIGHT = 192
LEGEND_COLUMNS = 4
DOT = 14
Context = dict[str, Any]


@cache
def _palette() -> dict[str, str]:
    tokens = (Path(settings.BASE_DIR) / "static/css/tokens.css").read_text(encoding="utf-8")
    return {name: "#" + value for name, value in _DECLARATION.findall(tokens)}


def _font(draw: ImageDraw.ImageDraw, size: int) -> None:
    path = _find_cyrillic_font()
    draw.font = ImageFont.truetype(str(path), size) if path else ImageFont.load_default(size=size)


def _fill(row: Context, symbols: bool) -> str:
    if row["mapped"] is None:
        return _palette()["--no-data-fill"]
    key = "--symbol-land" if symbols else row["colour"] or "--scale-seq-4"
    return _palette()[key]


def _tiles(context: Context) -> Image.Image:
    grid = context["tile_grid"]
    step = WIDTH / grid["columns"]
    size = round(step * 0.93)
    image = Image.new(
        "RGB", (WIDTH, math.ceil(step * grid["rows"])), _palette()["--surface-raised"]
    )
    draw = ImageDraw.Draw(image)
    for row in context["rows"]:
        if row.get("tile_x") is None or row.get("tile_y") is None:
            continue
        x, y = row["tile_x"] * step, row["tile_y"] * step
        edge = _palette()["--accent"] if row["selected"] else None
        draw.rounded_rectangle(
            (x, y, x + size, y + size), radius=8, fill=_fill(row, False), outline=edge, width=6
        )
        name = row["abbreviation"] or row["code"]
        _font(draw, min(33, round(size * 1.35 / len(name))))
        ink = _palette()["--map-label-on-high" if row["light_label"] else "--map-label-on-low"]
        draw.text((x + size / 2, y + size / 2), name, fill=ink, anchor="mm")
    return image


def _paint_shape(
    image: Image.Image, rings: list[list[tuple[float, float]]], fill: str, *, selected: bool
) -> None:
    """Чётное число покрытий оставляет отверстие (например, внутри края)."""
    if not rings:
        return
    xs, ys = zip(*(pt for ring in rings for pt in ring), strict=True)
    left = max(0, math.floor(min(xs)))
    top = max(0, math.floor(min(ys)))
    w = min(image.width, math.ceil(max(xs)) + 1) - left
    h = min(image.height, math.ceil(max(ys)) + 1) - top
    if w < 1 or h < 1:
        return
    mask = Image.new("1", (w, h))
    for ring in rings:
        polygon = Image.new("1", mask.size)
        ImageDraw.Draw(polygon).polygon([(x - left, y - top) for x, y in ring], fill=1)
        mask = ImageChops.logical_xor(mask, polygon)
    image.paste(fill, (left, top, left + w, top + h), mask)
    draw = ImageDraw.Draw(image)
    for ring in rings:
        draw.line(
            ring,
            fill=_palette()["--accent" if selected else "--surface-raised"],
            width=6 if selected else 2,
        )


def _layer(
    plan: Layout, rows: dict[str, Context], symbols: bool, inset: InsetLayout | None = None
) -> Image.Image:
    left, top, w, h = inset.frame if inset else (0, 0, plan.width, plan.map_height)
    image = Image.new("RGB", (round(w), round(h)), _palette()["--surface-raised"])
    codes = list(inset.codes if inset else plan.shapes)

    def xy(pt: tuple[float, float]) -> tuple[float, float]:
        x, y = inset.place(pt) if inset else pt
        return x - left, y - top

    for code in sorted(codes, key=lambda code: rows.get(code, {}).get("selected", False)):
        row = rows.get(code)
        if not row:
            continue
        rings = [[xy(p) for p in ring] for ring in plan.shapes[code].rings]
        _paint_shape(image, rings, _fill(row, symbols), selected=row["selected"])
    draw = ImageDraw.Draw(image, "RGBA")
    if symbols:
        highest = max(r["mapped"] or 0 for r in rows.values())
        skip = {code for item in plan.insets for code in item.focus}
        keys = list(inset.focus) if inset else [c for c in codes if c not in skip]
        for code in sorted(keys, key=lambda c: -(rows.get(c, {}).get("mapped") or 0)):
            radius = symbol_radius(rows.get(code, {}).get("mapped") or 0, highest)
            if radius:
                _bubble(draw, *xy(plan.anchor(code)), radius)
    if inset:
        _font(draw, 21)
        for code in inset.focus:
            if row := rows.get(code):
                draw.text(
                    xy(plan.anchor(code)),
                    row["abbreviation"] or code,
                    fill=_palette()["--text-primary"],
                    stroke_width=3,
                    stroke_fill=_palette()["--surface-raised"],
                    anchor="mm",
                )
    return image


def _bubble(draw: ImageDraw.ImageDraw, x: float, y: float, radius: float) -> None:
    draw.ellipse(
        (x - radius, y - radius, x + radius, y + radius),
        fill=_palette()["--scale-seq-7"] + "99",
        outline=_palette()["--symbol-stroke"],
        width=2,
    )


def _geographic(context: Context, plan: Layout) -> Image.Image:
    rows = {r["code"]: r for r in context["rows"]}
    symbols = context["marks"] == MARKS_SYMBOLS
    image = Image.new("RGB", (WIDTH, round(plan.height)), _palette()["--surface-raised"])
    image.paste(_layer(plan, rows, symbols))
    draw = ImageDraw.Draw(image)
    _font(draw, 27)
    for frame in plan.insets:
        x, y, w, h = frame.frame
        layer = _layer(plan, rows, symbols, frame)
        image.paste(layer, (round(x), round(y)))
        draw.rectangle((x, y, x + w, y + h), outline=_palette()["--border-strong"], width=2)
        draw.text(
            (frame.caption_x, y + h + 6),
            str(frame.title),
            fill=_palette()["--text-primary"],
            anchor="mt",
        )
    return image


def _strip(context: Context, decimals: int) -> Image.Image:
    """Одна точка на регион. По вертикали разводим только перекрытия."""
    rows = sorted(
        (r for r in context["rows"] if r["mapped"] is not None), key=lambda r: r["mapped"]
    )
    low, high = rows[0]["mapped"], rows[-1]["mapped"]

    def x_pos(v: float) -> float:
        return MARGIN + (WIDTH - 2 * MARGIN) * (v - low) / (high - low) if high > low else WIDTH / 2

    lanes: list[float] = []
    dots = []
    for row in rows:
        x = x_pos(row["mapped"])
        lane = next((i for i, last in enumerate(lanes) if x - last >= DOT * 2 + 4), len(lanes))
        if lane == len(lanes):
            lanes.append(x)
        else:
            lanes[lane] = x
        dots.append((x, lane, row))
    spacing = min(DOT * 2 + 4, 1200 / max(1, len(lanes)))
    radius = min(DOT, spacing * 0.45)
    baseline = max(260, round(spacing * len(lanes) + 100))
    image = Image.new("RGB", (WIDTH, baseline + 90), _palette()["--surface-raised"])
    draw = ImageDraw.Draw(image)
    _font(draw, 30)
    for key in ["p25_value", "p75_value", "median_value"]:
        value = context.get("statistics", {}).get(key)
        if value is not None and low <= value <= high:
            x = x_pos(value)
            median = key == "median_value"
            draw.line(
                (x, 63, x, baseline),
                _palette()["--brand-green-deep" if median else "--border-strong"],
                width=4,
            )
            if median:
                draw.text(
                    (max(225, min(WIDTH - 225, x)), 30),
                    gettext("Медиана") + " · " + ru_number(value, decimals),
                    _palette()["--text-primary"],
                    anchor="mm",
                )
    for x, lane, row in dots:
        y = baseline - spacing * (lane + 0.75)
        draw.ellipse(
            (x - radius, y - radius, x + radius, y + radius),
            fill=_fill(row, False),
            outline=_palette()["--accent" if row["selected"] else "--map-label-on-low"],
            width=5 if row["selected"] else 1,
        )
    draw.line((MARGIN, baseline, WIDTH - MARGIN, baseline), _palette()["--text-secondary"], width=2)
    if low == high:
        draw.text(
            (WIDTH / 2, baseline + 35),
            ru_number(low, decimals),
            _palette()["--text-primary"],
            anchor="mm",
        )
    else:
        for i in range(6):
            value = low + (high - low) * i / 5
            draw.text(
                (max(155, min(WIDTH - 155, x_pos(value))), baseline + 35),
                ru_number(value, decimals),
                _palette()["--text-primary"],
                anchor="mm",
            )
    return image


def _legend(draw: ImageDraw.ImageDraw, context: Context, top: int, decimals: int) -> None:
    items = context.get("symbol_legend") or context["intervals"]
    if context["no_data_count"]:
        items = [*items, {"label": gettext("Нет данных") + " · " + str(context["no_data_count"])}]
    for i, item in enumerate(items):
        x = 25 + (i % LEGEND_COLUMNS) * (WIDTH // LEGEND_COLUMNS)
        y = top + 52 + (i // LEGEND_COLUMNS) * 87
        if "diameter" in item:
            _bubble(draw, x + 42, y, float(item["diameter"]) / 2)
            x += 50
        else:
            draw.rectangle(
                (x, y - 18, x + 36, y + 18), fill=_palette()[item.get("colour", "--no-data-fill")]
            )
        if "label" in item:
            text = item["label"]
        else:
            low = ru_number(item["lower"], decimals)
            high = ru_number(item["upper"], decimals)
            text = f"{low} – {high}  ·  {item['count']}"
        _font(draw, 29)
        available = WIDTH // LEGEND_COLUMNS - 72
        if draw.textlength(text) > available:
            _font(draw, max(16, int(29 * available / draw.textlength(text))))
        draw.text((x + 49, y), text, _palette()["--text-primary"], anchor="lm")


def picture(context: Context, *, distribution: bool, decimals: int) -> bytes:
    """Добавить к иллюстрации ту же легенду, что у пользовательской выборки."""
    if distribution:
        base = _strip(context, decimals)
    elif context["mode"] == MODE_GEOGRAPHIC and (plan := layout()):
        base = _geographic(context, plan)
    else:
        base = _tiles(context)
    image = Image.new(
        "RGB", (base.width, base.height + LEGEND_HEIGHT), _palette()["--surface-raised"]
    )
    image.paste(base)
    _legend(ImageDraw.Draw(image, "RGBA"), context, base.height, decimals + 1)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()

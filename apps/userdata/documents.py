"""
Таблицы из документов: Word (DOCX) и PDF с текстовым слоем.

Word — таблицы тела документа (вложенные в клетки — нет). Объединения раскрываются, как во
вставке с разметкой: `w:gridSpan` — по столбцам, `w:vMerge` — по строкам, текст — в первой
клетке, остальные пустые. Название таблицы — абзац перед ней («Таблица 3. Численность…»).
Таблица под абзацем «Продолжение табл. …» с теми же столбцами и повторённой шапкой — та же
таблица (так «Регионы России» делят субъектов по страницам); с другой шапкой — отдельная.

PDF — таблицы страниц (pdfplumber, по линиям таблицы). Таблица, продолженная на следующей
странице с тем же числом столбцов и без своего названия, — одна таблица без повторённой
шапки; рамки подписей внутри таблицы — её часть, а не отдельные таблицы. Расчерчена только
шапка (так верстают сборники Росстата и ведомств) — столбцы берутся по её линиям, строки — по
строкам текста под ней. Подпись, повёрнутая на 90°, читается по строке. Скан без текстового
слоя — понятный отказ; страниц и времени чтения — не больше пределов настроек.

Таблицы документа извлекаются один раз и хранятся рядом с файлом (JSON): выбор таблицы,
новый разбор и новая версия документ заново не читают. Выбранная таблица дальше идёт тем же
путём, что вставка из буфера, — файлом TSV.
"""

from __future__ import annotations

import bisect
import itertools
import json
import re
import statistics
import time
import zipfile
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree  # nosec B405 — объявления сущностей отклоняются до разбора
from xml.parsers import expat  # nosec B407 — только чтобы найти объявления до разбора

from django.conf import settings
from django.utils.translation import gettext as _

from .ingest import RATIO_CHECK_FROM, IngestError

# Пространство имён разметки Word.
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# Объединение больше этого — ошибка разметки, как во вставке.
MAX_SPAN = 200
# Название таблицы — абзац перед ней не длиннее этого.
CAPTION_LENGTH = 160
# Таблица — хотя бы две строки и два столбца с текстом.
MIN_ROWS = 2
MIN_COLUMNS = 2
MIN_RANK_BANDS = 3
SIDECAR = ".tables.json"


@dataclass(slots=True)
class DocumentTable:
    """Таблица документа: название и строки клеток текстом."""

    name: str
    rows: list[list[str]]
    period_context: str = ""


def sidecar(path: Path) -> Path:
    """Файл с таблицами документа рядом с ним."""
    return path.with_name(path.name + SIDECAR)


def save(path: Path, found: list[DocumentTable]) -> None:
    sidecar(path).write_text(
        json.dumps([asdict(item) for item in found], ensure_ascii=False), encoding="utf-8"
    )


def load(path: Path) -> list[DocumentTable]:
    """Таблицы документа, извлечённые при загрузке."""
    data = json.loads(sidecar(path).read_text(encoding="utf-8"))
    return [
        DocumentTable(
            name=str(item["name"]), rows=item["rows"], period_context=item.get("period_context", "")
        )
        for item in data
    ]


# --- Word -----------------------------------------------------------------------------------


class _DeclarationError(Exception):
    """В разметке встретилось объявление типа документа или сущности."""


def _declares(data: bytes) -> bool:
    """
    Есть ли в разметке объявление типа документа или сущности. В документе Word их не бывает:
    такой файл — подделка (раздувание сущностями, ссылки на внешние файлы). Ищет сам
    парсер, а не поиск байтов: в UTF-16 у «<!ENTITY» другие байты. Повреждённая разметка
    здесь не отклоняется — об этом скажет разбор.
    """

    def refuse(*_args: object) -> None:
        raise _DeclarationError

    probe = expat.ParserCreate()
    probe.StartDoctypeDeclHandler = refuse
    probe.EntityDeclHandler = refuse
    try:
        probe.Parse(data, True)
    except _DeclarationError:
        return True
    except expat.ExpatError:
        return False
    return False


def word_tables(path: Path, name: str = "") -> list[DocumentTable]:
    """Таблицы документа Word; повреждённый или подозрительный файл — отказ."""
    from .paste import append

    label = name or "DOCX"
    try:
        with zipfile.ZipFile(path) as bundle:
            info = bundle.getinfo("word/document.xml")
            if info.file_size > settings.USERDATA_TABLE_MAX_BYTES:
                raise IngestError(
                    _("Документ «%(name)s» слишком большой.") % {"name": label}, "table_size"
                )
            ratio = info.file_size / max(info.compress_size, 1)
            if info.file_size > RATIO_CHECK_FROM and ratio > settings.USERDATA_ZIP_MAX_RATIO:
                raise IngestError(
                    _("Документ «%(name)s» сжат слишком сильно. Такой файл не принимается.")
                    % {"name": label},
                    "ratio",
                )
            data = bundle.read(info)
    except (zipfile.BadZipFile, KeyError) as error:
        raise IngestError(
            _("Документ «%(name)s» повреждён.") % {"name": label}, "broken"
        ) from error
    if _declares(data):
        raise IngestError(_("Документ «%(name)s» повреждён.") % {"name": label}, "broken")
    try:
        root = ElementTree.fromstring(data)  # noqa: S314  # nosec B314 — сущности отклонены выше
    except ElementTree.ParseError as error:
        raise IngestError(
            _("Документ «%(name)s» повреждён.") % {"name": label}, "broken"
        ) from error
    body = root.find(f"{W}body")
    found: list[DocumentTable] = []
    caption = ""
    for element in body if body is not None else []:
        if element.tag == f"{W}p":
            text = _paragraph(element)
            if text:
                caption = text
        elif element.tag == f"{W}tbl":
            rows = _grid(element)
            if len(rows) >= MIN_ROWS and max(map(len, rows), default=0) >= MIN_COLUMNS:
                if found and _continues(found[-1], caption, rows):
                    found[-1].rows = append(found[-1].rows, rows)
                else:
                    title = _("Таблица %(number)s") % {"number": len(found) + 1}
                    found.append(DocumentTable(name=_titled(title, caption), rows=rows))
            caption = ""
    return found


def _continues(previous: DocumentTable, caption: str, rows: list[list[str]]) -> bool:
    """
    Таблица — продолжение предыдущей: над ней «Продолжение табл. …» или «Окончание табл. …»,
    столбцов столько же и шапка повторена целиком — после общих первых строк идёт строка
    значений с подписью, а не другая строка шапки (как у правой части широкой таблицы).
    """
    if not caption.casefold().startswith(("продолжение", "окончание")):
        return False
    if len(previous.rows[0]) != len(rows[0]):
        return False
    common = 0
    for before, after in zip(previous.rows, rows, strict=False):
        if _key(before) != _key(after):
            break
        common += 1
    return 0 < common < len(rows) and bool(rows[common][0].strip())


def _key(row: list[str]) -> str:
    return " ".join(cell.strip().lower() for cell in row if cell.strip())


def _titled(title: str, caption: str) -> str:
    """
    Название таблицы: номер и подпись над ней; подпись уже с номером («Таблица 3. …») —
    она сама; длинный абзац над таблицей подписью не считается.
    """
    if not caption or len(caption) > CAPTION_LENGTH:
        return title
    if caption.casefold().startswith(("таблица", "табл.", "table")):
        return caption
    return f"{title}: {caption}"


def _paragraph(element: ElementTree.Element) -> str:
    """Текст абзаца: прогоны, табуляции и переносы — пробелами, мягкий перенос — ничем."""
    parts: list[str] = []
    for node in element.iter():
        if node.tag == f"{W}t" and node.text:
            parts.append(node.text)
        elif node.tag in {f"{W}tab", f"{W}br", f"{W}cr"}:
            parts.append(" ")
        elif node.tag == f"{W}noBreakHyphen":
            parts.append("-")
    return " ".join("".join(parts).split())


def _cell(cell: ElementTree.Element) -> str:
    """Текст клетки — её абзацы через пробел; вложенные таблицы пропускаются."""
    texts = [_paragraph(item) for item in cell if item.tag == f"{W}p"]
    return " ".join(text for text in texts if text)


def _value(element: ElementTree.Element | None, tag: str) -> str | None:
    """Значение атрибута w:val свойства ``tag``; нет свойства — None, нет значения — пусто."""
    if element is None:
        return None
    found = element.find(f"{W}{tag}")
    if found is None:
        return None
    return found.get(f"{W}val", "")


def _span(raw: str | None) -> int:
    try:
        return min(max(int(raw or 1), 1), MAX_SPAN)
    except ValueError:
        return 1


def _grid(table: ElementTree.Element) -> list[list[str]]:
    """Строки таблицы с раскрытыми объединениями; пустые строки отброшены."""
    rows: list[list[str]] = []
    for row in table.findall(f"{W}tr"):
        cells: list[str] = []
        # Пропущенные клетки сетки в начале строки.
        before = _value(row.find(f"{W}trPr"), "gridBefore")
        if before:
            cells.extend([""] * _span(before))
        for cell in row.findall(f"{W}tc"):
            properties = cell.find(f"{W}tcPr")
            span = _span(_value(properties, "gridSpan"))
            merge = _value(properties, "vMerge")
            # Продолжение объединения по строкам — пустая клетка: текст — в первой.
            text = "" if merge is not None and merge != "restart" else _cell(cell)
            cells.extend([text] + [""] * (span - 1))
        rows.append(cells)
    width = max(map(len, rows), default=0)
    grid = [row + [""] * (width - len(row)) for row in rows]
    return [row for row in grid if any(cell.strip() for cell in row)]


# --- PDF ------------------------------------------------------------------------------------

# Название таблицы PDF — строка текста над ней в этой полосе (пунктов).
CAPTION_BAND = 40


def _check_page_objects(path: Path) -> None:
    """
    Страница с десятками тысяч линий и знаков разбирается pdfplumber минутами и съедает
    гигабайты, а предел времени проверяется только между страницами. Поэтому объекты страниц
    считаются заранее, библиотекой на C, со спуском во вложенные формы.

    Замер 10.11.2026: у сборников ведомств — до 2 646 объектов на странице, у страницы
    из 120 000 прямоугольников разбор шёл 13 с и занимал 1,5 ГБ. Повреждённый файл
    и пароль здесь пропускаются: их назовёт pdfplumber. pypdfium2 ставится вместе с ним.
    """
    import pypdfium2 as pdfium

    limit = settings.USERDATA_PDF_PAGE_OBJECTS
    try:
        document = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError:
        return
    try:
        for index in range(len(document)):
            page = document[index]
            try:
                objects = itertools.islice(page.get_objects(max_depth=8), limit + 1)
                if sum(1 for _object in objects) > limit:
                    raise IngestError(
                        _(
                            "На странице %(page)s PDF слишком много линий и знаков, чтобы "
                            "разобрать её как таблицу. Сохраните таблицу в Excel или CSV "
                            "и загрузите этот файл."
                        )
                        % {"page": index + 1},
                        "pdf_objects",
                    )
            finally:
                page.close()
    finally:
        document.close()


def pdf_tables(path: Path, name: str = "") -> list[DocumentTable]:
    """Таблицы PDF с текстовым слоем; скан, пароль, повреждение и пределы — отказ."""
    import pdfplumber

    from .paste import append

    label = name or "PDF"
    _check_page_objects(path)
    try:
        document = pdfplumber.open(path)
    except Exception as error:  # библиотека сообщает о пароле и повреждении своими исключениями
        if "password" in type(error).__name__.lower() or "password" in str(error).lower():
            raise IngestError(
                _("PDF защищён паролем. Снимите защиту и загрузите снова."), "password"
            ) from error
        raise IngestError(_("PDF «%(name)s» повреждён.") % {"name": label}, "broken") from error
    with document:
        if len(document.pages) > settings.USERDATA_PDF_MAX_PAGES:
            raise IngestError(
                _(
                    "В PDF больше %(limit)s страниц. Сохраните страницы с нужной таблицей "
                    "отдельным файлом и загрузите его."
                )
                % {"limit": settings.USERDATA_PDF_MAX_PAGES},
                "pdf_pages",
            )
        started = time.monotonic()
        found: list[DocumentTable] = []
        # Страница, на которой кончилась последняя таблица, и название над ней.
        last_page = 0
        last_caption = ""
        previous_period = ""
        texts = 0
        for number, page in enumerate(document.pages, start=1):
            if time.monotonic() - started > settings.USERDATA_PDF_SECONDS:
                raise IngestError(
                    _(
                        "PDF читается слишком долго. Сохраните страницы с нужной таблицей "
                        "отдельным файлом и загрузите его."
                    ),
                    "pdf_time",
                )
            texts += bool(page.chars)
            first_here = True
            page_period = ""
            for bbox, found_rows in _page_tables(page):
                rows = [row for row in found_rows if any(row)]
                if len(rows) < MIN_ROWS or max(map(len, rows), default=0) < MIN_COLUMNS:
                    continue
                if first_here and bbox[1] > 0:
                    heading = (
                        page.crop((page.bbox[0], page.bbox[1], page.bbox[2], bbox[1])).extract_text(
                            x_tolerance=1
                        )
                        or ""
                    )
                    page_period = _heading_period(heading)
                    if re.fullmatch(r"[\s\d]*(продолжение|окончание)\s*", heading, re.I):
                        page_period = previous_period
                previous = found[-1] if found else None
                caption = _caption(page, bbox)
                if (
                    previous is not None
                    and first_here
                    and last_page == number - 1
                    and _continues_page(previous, last_caption, caption, rows)
                ):
                    # Продолжение таблицы с прошлой страницы: повторённая шапка отбрасывается.
                    previous.rows = append(previous.rows, rows)
                else:
                    title = _("Таблица %(number)s, стр. %(page)s") % {
                        "number": len(found) + 1,
                        "page": number,
                    }
                    found.append(
                        DocumentTable(
                            name=_titled(title, caption),
                            rows=rows,
                            period_context=_named_school_period(
                                document.pages[max(0, number - 3) : number], caption
                            )
                            or page_period,
                        )
                    )
                    last_caption = caption
                last_page = number
                first_here = False
            previous_period = page_period
            page.close()
        if not texts:
            raise IngestError(
                _(
                    "Это скан: в PDF нет текстового слоя, таблицу из него не прочитать. Нужен PDF, "
                    "сохранённый из Word или Excel, или сама таблица."
                ),
                "scan",
            )
    return found


def _page_tables(page: Any) -> list[tuple[tuple[float, float, float, float], list[list[str]]]]:
    """
    Таблицы страницы сверху вниз: рамка и строки. По линиям таблицы; нет ни одной — по
    горизонтальным линейкам без вертикальных (так верстают письма территориальных органов).
    """
    found_here = page.find_tables()
    # Рамки подписей внутри большой таблицы pdfplumber находит отдельными таблицами.
    outer = [
        table
        for table in found_here
        if not any(other is not table and _inside(table, other) for other in found_here)
    ]
    if not outer:
        return _rule_tables(page)
    if len(outer) >= MIN_RANK_BANDS:
        striped = _striped_ranking(page, outer)
        if striped is not None:
            return [striped]
    tables = []
    aligned = None
    for table in outer:
        below = [item.bbox[1] for item in outer if item.bbox[1] > table.bbox[3]]
        cells = _cells(page, table)
        if _has_padding_columns(table, cells):
            if aligned is None:
                aligned = page.find_tables({"snap_x_tolerance": CELL_PADDING})
            cells = _aligned_cells(page, table, cells, aligned)
        rows = _unruled_body(page, table, cells, min(below, default=page.height)) or cells
        tables.append((table.bbox, rows))
    return tables


def _striped_ranking(
    page: Any, fragments: list[Any]
) -> tuple[tuple[float, float, float, float], list[list[str]]] | None:
    """Места подряд в таблице с заливкой через строку: границы клеток задаёт заливка."""
    first, last = fragments[0].bbox, fragments[-1].bbox
    if any(abs(t.bbox[0] - first[0]) > 1 or abs(t.bbox[2] - first[2]) > 1 for t in fragments):
        return None
    axes = _stripe_axes(page, first[1], last[3])
    if axes is None:
        return None
    x, y = axes
    area = _crop(page, (x[0], y[0], x[-1], y[-1]))
    table = area.find_table(
        {
            "vertical_strategy": "explicit",
            "horizontal_strategy": "explicit",
            "explicit_vertical_lines": x,
            "explicit_horizontal_lines": y,
        }
    )
    rows = _cells(page, table) if table is not None else []
    if len(rows) + 1 != len(y):
        return None
    # По краям могли захватить подпись, колонтитул или соседнюю строку с местом.
    offset = int(not rows[0][0].isdecimal())
    header = rows[offset][0].casefold().startswith(("место", "позиция", "rank"))
    end = len(rows) - int(not rows[-1][0].isdecimal())
    body = rows[offset + int(header) : end]
    if len(body) < MIN_RANK_BANDS or not all(r[0].isdecimal() and any(r[1:]) for r in body):
        return None
    if any(int(b[0]) != int(a[0]) + 1 for a, b in itertools.pairwise(body)):
        return None
    return (x[0], y[offset], x[-1], y[end]), rows[offset:end]


def _stripe_axes(page: Any, top: float, bottom: float) -> tuple[list[float], list[float]] | None:
    """Границы залитых клеток и незалитых строк той же высоты между ними."""
    bands: dict[tuple[float, float], list[tuple[float, float]]] = {}
    for rect in page.rects:
        if rect["top"] >= top - 1 and rect["bottom"] <= bottom + 1:
            key = round(rect["top"], 2), round(rect["bottom"], 2)
            bands.setdefault(key, []).append((round(rect["x0"], 2), round(rect["x1"], 2)))
    if len(bands) < MIN_RANK_BANDS:
        return None
    grid = sorted(next(iter(bands.values())))
    if len(grid) < MIN_COLUMNS or any(sorted(cells) != grid for cells in bands.values()):
        return None
    if any(abs(left[1] - right[0]) > 1 for left, right in itertools.pairwise(grid)):
        return None
    x = [a for a, _ in grid] + [grid[-1][1]]
    ordered = sorted(bands)
    height = statistics.median(b - a for a, b in ordered)
    if height < 1:
        return None
    edges = sorted({y for band in bands for y in band})
    for before, after in itertools.pairwise(ordered):
        gap = after[0] - before[1]
        if gap > 1 and abs(gap - height) > 1:
            return None
    y = [max(0, edges[0] - height), *edges, min(page.height, edges[-1] + height)]
    return x, y


# Внутренние рамки текстовых ячеек в PDF расположены рядом с основной линией.
CELL_PADDING = 6.0


def _has_padding_columns(table: Any, rows: list[list[str]]) -> bool:
    edges = sorted({cell[0] for cell in table.cells} | {table.bbox[2]})
    if not rows or len(edges) != len(rows[0]) + 1:
        return False
    narrow = [i for i, (a, b) in enumerate(itertools.pairwise(edges)) if b - a <= CELL_PADDING]
    return len(narrow) >= 2 and all(  # noqa: PLR2004
        not _is_number(texts[i])
        for row, texts in zip(table.rows, rows, strict=True)
        for i in narrow
        if (box := row.cells[i]) and box[2] - box[0] <= CELL_PADDING
    )


def _aligned_cells(
    page: Any, table: Any, rows: list[list[str]], candidates: list[Any]
) -> list[list[str]]:
    """Принять сетку без отступов только при сохранении текста и чисел по строкам."""
    for candidate in candidates:
        if any(abs(a - b) > CELL_PADDING for a, b in zip(table.bbox, candidate.bbox, strict=True)):
            continue
        aligned = _cells(page, candidate)
        if (
            aligned
            and len(aligned[0]) < len(rows[0])
            and _grid_content(rows) == _grid_content(aligned)
        ):
            return aligned
    return rows


def _grid_content(rows: list[list[str]]) -> tuple[Counter[str], list[list[str]]]:
    chars = Counter(char for row in rows for cell in row for char in cell if not char.isspace())
    numbers = [[cell for cell in row if _is_number(cell)] for row in rows]
    return chars, [row for row in numbers if row]


def _continues_page(
    previous: DocumentTable, previous_caption: str, caption: str, rows: list[list[str]]
) -> bool:
    """
    Первая таблица страницы — продолжение последней таблицы прошлой: столбцов столько же,
    а своего названия нет, оно «Продолжение…», или название и шапка те же. Таблица с другим
    названием — другая, даже той же ширины (так идут «Свиньи» и «Молоко» в сборнике Росстата).
    Без названия, но со своей, другой шапкой — тоже другая (так на слайдах идут
    «Животноводство» и «Растениеводство»); повторённая шапка или сразу строки значений —
    продолжение. Подпись без значений («в том числе:», перенос названия субъекта) — строка
    таблицы, а не шапка.
    """
    if len(previous.rows[0]) != len(rows[0]):
        return False
    if caption.casefold().startswith(("продолжение", "окончание")):
        return True
    if caption != previous_caption and re.fullmatch(
        r"(?:https?://)?(?:[\w-]+\.)+[a-zа-я]{2,}/?", caption, re.IGNORECASE
    ):
        return _rank_continues(previous.rows, rows)
    if not caption:
        if (
            previous.rows[0][0].casefold().startswith(("место", "позиция", "rank"))
            and previous.rows[-1][0].isdecimal()
            and rows[0][0].isdecimal()
            and int(rows[0][0]) == int(previous.rows[-1][0]) + 1
        ):
            return True
        known = {_key(row) for row in previous.rows[:10]}
        head = itertools.takewhile(lambda row: not _has_values(row), rows)
        return all(_key(row) in known or _numbering(row) or not any(row[1:]) for row in head)
    return caption == previous_caption and _key(previous.rows[0]) == _key(rows[0])


def _rank_continues(previous: list[list[str]], rows: list[list[str]]) -> bool:
    """Адрес издателя над страницей рейтинга: шапки совпадают и нумерация продолжается."""
    for column, label in enumerate(rows[0]):
        if not re.match(r"^(место|позиция|rank|position)\b", label, re.IGNORECASE):
            continue
        last = previous[-1][column].strip() if column < len(previous[-1]) else ""
        if not last.isdecimal():
            return False
        for before, after in zip(previous, rows, strict=False):
            value = after[column].strip() if column < len(after) else ""
            if value.isdecimal():
                return int(value) == int(last) + 1 and _has_values(before)
            if before != after:
                return False
        return False
    return False


def _named_school_period(pages: list[Any], caption: str) -> str:
    """Период названного мероприятия из ближайшей фразы с тем же названием."""
    names = re.findall(r"«([^«»]{3,80})»", caption)
    if len(names) != 1:
        return ""
    pattern = re.compile(
        rf"«{re.escape(names[0])}»\s+в\s+((?:19|20)\d{{2}}\s*[-–—/]\s*(?:19|20)\d{{2}}"
        r"\s+учебн\w*\s+год\w*)",
        re.I,
    )
    periods_found = set()
    for page in pages:
        text = " ".join((page.extract_text(x_tolerance=1) or "").split())
        periods_found.update(pattern.findall(text))
    return periods_found.pop() if len(periods_found) == 1 else ""


def _heading_period(text: str) -> str:
    """Отчётный период в заголовке PDF, включая перенос перед «в 2019 году»."""
    matches = re.findall(
        r"\b(?:в|за)\s+(?:[а-я]+\s*[–—-]\s*[а-я]+\s+)?(?:19|20)\d{2}\s*(?:год(?:у|а)?\b|г\.)",
        text,
        re.I,
    )
    distinct = {" ".join(value.lower().split()) for value in matches}
    return distinct.pop() if len(distinct) == 1 else ""


def _caption(page: object, bbox: tuple[float, float, float, float]) -> str:
    """Последняя строка текста над таблицей — её название, если оно короткое."""
    top = bbox[1]
    if top <= 0:
        return ""
    try:
        band = page.within_bbox((0, max(0.0, top - CAPTION_BAND), page.width, top))  # type: ignore[attr-defined]
        lines = [line.strip() for line in (band.extract_text() or "").splitlines() if line.strip()]
    except ValueError:
        return ""
    caption = " ".join(lines[-1].split()) if lines else ""
    # Строка значений над таблицей — конец прошлой таблицы, а не название.
    values = [item for item in caption.split() if _is_number(item) and item not in YEAR_WORDS]
    if len(values) > 1:
        return ""
    # В бюллетенях под названием показателя отдельной строкой указан период.
    if (
        len(lines) > 1
        and lines[-2].isupper()
        and caption.lower().startswith(("в ", "за ", "на "))
        and any(word in YEAR_WORDS for word in caption.split())
    ):
        named = f"{lines[-2]} {caption}"
        if len(named) <= CAPTION_LENGTH:
            return named
    return caption if len(caption) <= CAPTION_LENGTH else ""


# Знаки одной вертикальной строки — в этой полосе по x (пунктов).
TURNED_TOLERANCE = 1.5
# Повёрнутая подпись — хотя бы столько букв.
TURNED_MIN = 3
# Слова одной строки текста — в этой полосе по высоте (пунктов).
LINE_TOLERANCE = 3
# Строки без линий кончаются на пустой полосе выше стольких высот строки.
GAP_LINES = 2.5
# Слово в строке текста, если перекрывает её по высоте на такую долю.
LINE_OVERLAP = 0.5
# Число в клетке: «97,1», «-35,7», «1 856», «12%».
_NUMBER = re.compile(r"[-–−+]?\d[\d\s]*(?:[.,]\d+)?\s*%?")
# Число из этих — год в шапке, а не значение.
_YEARS = range(1900, 2101)
YEAR_WORDS = frozenset(str(year) for year in _YEARS)


def _inside(table: Any, other: Any) -> bool:
    x0, top, x1, bottom = table.bbox
    left, upper, right, lower = other.bbox
    smaller = (x1 - x0) * (bottom - top) < (right - left) * (lower - upper)
    return smaller and left <= x0 and upper <= top and x1 <= right and bottom <= lower


def _crop(page: Any, bbox: tuple[float, float, float, float]) -> Any:
    """Часть страницы; рамка, чуть выходящая за край страницы, обрезается по нему."""
    x0, top, x1, bottom = bbox
    left, upper, right, lower = page.bbox
    return page.crop((max(x0, left), max(top, upper), min(x1, right), min(bottom, lower)))


def _cells(page: Any, table: Any) -> list[list[str]]:
    """Клетки таблицы текстом; подпись, повёрнутая на 90°, — по строке, а не по букве."""
    rows = []
    for row, texts in zip(table.rows, table.extract(), strict=False):
        cells = []
        for bbox, text in zip(row.cells, texts, strict=False):
            turned = _turned(page, bbox) if bbox and text and "\n" in text else None
            cells.append(" ".join((turned or text or "").split()))
        rows.append(cells)
    return _without_cell_padding(table, rows)


def _without_cell_padding(table: Any, rows: list[list[str]]) -> list[list[str]]:
    """Убрать пустые рамки внутри столбцов, если цельные строки подтверждают общую сетку."""
    grids = Counter(
        tuple((box[0], box[2]) for box in row.cells if box)
        for row, texts in zip(table.rows, rows, strict=True)
        if _has_values(texts)
        and all(text for box, text in zip(row.cells, texts, strict=True) if box)
    )
    if not grids:
        return rows
    grid, count = grids.most_common(1)[0]
    if count < 2 or len(grid) < 2 or len(grid) == len(rows[0]):  # noqa: PLR2004
        return rows
    left_edges = [left for left, _ in grid]
    right_edges = [right for _, right in grid]
    if left_edges[1:] != right_edges[:-1]:
        return rows
    compact = []
    for row, texts in zip(table.rows, rows, strict=True):
        values = [""] * len(grid)
        for box, text in zip(row.cells, texts, strict=True):
            if not text:
                continue
            # Рамка внутри клетки может отступать от края на несколько пунктов.
            # Заголовок над несколькими столбцами относится к началу диапазона.
            start = bisect.bisect_right(left_edges, box[0]) - 1
            end = bisect.bisect_left(right_edges, box[2])
            if not 0 <= start <= end < len(grid) or values[start]:
                return rows
            left_padding = box[0] - left_edges[start]
            right_padding = right_edges[end] - box[2]
            if (
                left_padding * 4 >= right_edges[start] - left_edges[start]
                or right_padding * 4 >= right_edges[end] - left_edges[end]
                or (start != end and _is_number(text))
            ):
                return rows
            values[start] = text
        compact.append(values)
    return compact


def _turned(page: Any, bbox: tuple[float, float, float, float]) -> str | None:
    """
    Текст клетки, повёрнутый на 90°: знаки стоят столбиком (pdfplumber читает по знаку
    в строке). Против часовой стрелки — снизу вверх, строки слева направо; по часовой —
    сверху вниз, строки справа налево. Направление — по заглавной букве в начале.
    """
    chars = _crop(page, bbox).chars
    if sum(1 for char in chars if char["text"].strip()) < TURNED_MIN:
        return None
    columns: list[list[dict[str, Any]]] = []
    for char in sorted(chars, key=lambda item: item["x0"]):
        if columns and char["x0"] - columns[-1][-1]["x0"] <= TURNED_TOLERANCE:
            columns[-1].append(char)
        else:
            columns.append([char])
    # Горизонтальный текст даёт по столбику на знак; повёрнутый — столбики из многих знаков.
    if any(len(column) == 1 for column in columns) or len(columns) * TURNED_MIN > len(chars):
        return None
    upward = " ".join(
        "".join(char["text"] for char in sorted(column, key=lambda item: -item["top"]))
        for column in columns
    )
    downward = " ".join(
        "".join(char["text"] for char in sorted(column, key=lambda item: item["top"]))
        for column in reversed(columns)
    )
    first_up, first_down = upward.strip()[:1], downward.strip()[:1]
    if first_down.isupper() and not first_up.isupper():
        return downward
    return upward


def _is_number(text: str) -> bool:
    return bool(text) and bool(_NUMBER.fullmatch(text))


def _has_values(row: list[str]) -> bool:
    """
    Строка значений, а не шапки: число вне столбца подписей, кроме годов и нумерации
    столбцов («1 2 3» под шапкой формы).
    """
    numbers = [cell.replace(" ", "") for cell in row[1:] if _is_number(cell)]
    years = [item for item in numbers if item.isdigit() and int(item) in _YEARS]
    if len(numbers) == len(years):
        return False
    counted = [int(item) for item in numbers if item.isdigit()]
    return not (
        len(counted) == len(numbers)
        and counted == list(range(counted[0], counted[0] + len(counted)))
    )


def _numbering(row: list[str]) -> bool:
    """Нумерация столбцов под шапкой формы: «1 2 3 …» после клетки подписей."""
    numbers = [cell.replace(" ", "") for cell in row[1:] if cell.strip()]
    if len(numbers) < MIN_COLUMNS or not all(item.isdigit() for item in numbers):
        return False
    first = int(numbers[0])
    return [int(item) for item in numbers] == list(range(first, first + len(numbers)))


def _unruled_body(
    page: Any, table: Any, cells: list[list[str]], limit: float
) -> list[list[str]] | None:
    """
    Таблица с расчерченной шапкой и строками без линий: pdfplumber находит одну шапку.
    Столбцы — по вертикальным линиям шапки, края — по её горизонтальным линиям (боковых
    рамок у таких таблиц нет); строки — строки текста под шапкой до пустой полосы или
    следующей таблицы. Нет хотя бы двух строк с числами — это не такая таблица. ``cells`` —
    клетки найденной таблицы: со строкой значений это обычная таблица.
    """
    if any(_has_values(row) for row in cells):
        return None
    x0, top, x1, bottom = table.bbox
    band = [edge for edge in page.horizontal_edges if top - 1 <= edge["top"] <= bottom + 1]
    left = min([x0, *(edge["x0"] for edge in band)])
    right = max([x1, *(edge["x1"] for edge in band)])
    lines = _lines_below(page, left, right, bottom, limit)
    if not lines:
        return None
    left = min(left, *(word["x0"] for line in lines for word in line)) - 1
    right = max(right, *(word["x1"] for line in lines for word in line)) + 1
    bounds = [left]
    for edge in sorted(page.vertical_edges, key=lambda item: item["x0"]):
        # Линия, нарисованная тонким прямоугольником, даёт два края рядом — берётся первый.
        apart = edge["x0"] - bounds[-1] > LINE_TOLERANCE and right - edge["x0"] > LINE_TOLERANCE
        if apart and edge["top"] < bottom - 1 and edge["bottom"] > top + 1:
            bounds.append(edge["x0"])
    bounds.append(right)
    width = len(bounds) - 1
    if width < MIN_COLUMNS:
        return None
    body = [_placed(line, bounds) for line in lines]
    if sum(1 for row in body if _has_values(row)) < MIN_ROWS:
        return None
    settings = {"vertical_strategy": "explicit", "explicit_vertical_lines": bounds}
    head = _crop(page, (left, top, right, bottom)).find_table(settings)
    header = _cells(page, head) if head is not None else []
    return [*((row + [""] * width)[:width] for row in header), *_joined(body)]


def _lines_below(
    page: Any, left: float, right: float, bottom: float, limit: float, **options: float
) -> list[list[dict[str, Any]]]:
    """
    Строки слов под шапкой в её ширину — до пустой полосы выше нескольких строк. Слово
    под шапкой — серединой по высоте: строка шапки, лежащая на её нижней линии, — не строка
    таблицы (обрезка страницы подрезала бы рамку слова, и она попала бы в обе части).
    """
    if limit - bottom < 1:
        return []
    words = _band_words(page.extract_words(**options), left, right, bottom, limit)
    lines: list[list[dict[str, Any]]] = []
    for word in sorted(words, key=lambda item: (item["top"], item["x0"])):
        if lines and _same_line(word, lines[-1]):
            lines[-1].append(word)
        else:
            lines.append([word])
    if not lines:
        return []
    height = statistics.median(word["bottom"] - word["top"] for line in lines for word in line)
    kept: list[list[dict[str, Any]]] = []
    edge = bottom
    for line in lines:
        if line[0]["top"] - edge > GAP_LINES * height:
            break
        kept.append(line)
        edge = max(word["bottom"] for word in line)
    return kept


def _same_line(word: dict[str, Any], line: list[dict[str, Any]]) -> bool:
    """
    Слово в той же строке текста: по высоте перекрывает строку хотя бы на половину меньшей
    высоты. Числа бывают набраны мельче подписи и стоят ниже её верха на несколько пунктов.
    """
    top = min(item["top"] for item in line)
    bottom = max(item["bottom"] for item in line)
    overlap = min(bottom, word["bottom"]) - max(top, word["top"])
    return overlap >= LINE_OVERLAP * min(word["bottom"] - word["top"], bottom - top)


def _placed(line: list[dict[str, Any]], bounds: list[float]) -> list[str]:
    """Слова строки — по столбцам: столбец — тот, где середина слова."""
    cells: list[list[str]] = [[] for _ in range(len(bounds) - 1)]
    for word in sorted(line, key=lambda item: item["x0"]):
        middle = (word["x0"] + word["x1"]) / 2
        column = min(max(bisect.bisect(bounds, middle) - 1, 0), len(cells) - 1)
        cells[column].append(word["text"])
    return [" ".join(parts) for parts in cells]


def _joined(rows: list[list[str]]) -> list[list[str]]:
    """
    Подпись, перенесённая на несколько строк: строки с одной подписью присоединяются
    к следующей строке со значениями, если она продолжает их (со строчной буквы, после
    переноса или так, что вместе получается название территории), — значения в таких
    таблицах стоят у последней строки подписи. Подпись с двоеточием («в том числе:») —
    своя строка; продолжение после значений («– Югра») — к прошлой строке.
    """
    from .matching import quick_match

    result: list[list[str]] = []
    pending: list[str] = []
    for row in rows:
        label, rest = row[0], row[1:]
        if any(rest):
            while pending and _continues_label(pending[-1], label, quick_match):
                label = _glued(pending.pop(), label)
            result.extend([text, *[""] * len(rest)] for text in pending)
            pending = []
            result.append([label, *rest])
        elif result and not pending and (label[:1] in "–-(" or result[-1][0].endswith(("-", "–"))):
            result[-1][0] = _glued(result[-1][0], label)
        else:
            pending.append(label)
    result.extend([text, *[""] * (len(rows[0]) - 1)] for text in pending)
    return result


def _continues_label(before: str, after: str, quick_match: Any) -> bool:
    if before.endswith(":"):
        return False
    if before.endswith(("-", "–")) or after[:1].islower():
        return True
    return quick_match(_glued(before, after)).is_territory and not quick_match(after).is_territory


def _glued(before: str, after: str) -> str:
    """Перенос со знаком «-» в конце — без пробела, иначе — через пробел."""
    return f"{before}{after}" if before.endswith("-") else f"{before} {after}"


# --- PDF: таблица из одних горизонтальных линеек ----------------------------------------------

# Линейка таблицы — горизонтальная линия не короче этой доли ширины страницы.
RULE_SHARE = 0.5
# Отрезки одной линейки сходятся встык с таким зазором (пунктов).
RULE_GAP = 2
# Полоса шапки между линейками — не выше этого (пунктов).
HEADER_BAND = 150
# Граница столбца в промежутке между словами (с таким запасом, пунктов) делит надпись.
STRADDLE = 2
# Слова одной надписи разделены промежутком меньше этой доли высоты строки (пробел).
PHRASE_GAP = 0.45
# Буквы одного слова — ближе этого (пунктов): письма Word в PDF часто без знаков пробела.
WORD_GAP = 1.5


@dataclass(slots=True)
class _Rule:
    """Горизонтальная линейка: высота, края и стыки отрезков — границы столбцов."""

    top: float
    x0: float
    x1: float
    joints: list[float]


def _rules(page: Any) -> list[_Rule]:
    """
    Горизонтальные линейки страницы сверху вниз. Word рисует границу каждой клетки
    отдельным отрезком: отрезки одной высоты, сомкнутые встык, — одна линейка, а стыки —
    невидимые вертикальные границы столбцов. Тонкий прямоугольник даёт два края рядом.
    """
    edges = sorted(page.horizontal_edges, key=lambda item: (item["top"], item["x0"]))
    groups: list[list[dict[str, Any]]] = []
    for edge in edges:
        if groups and edge["top"] - groups[-1][0]["top"] <= 1:
            groups[-1].append(edge)
        else:
            groups.append([edge])
    rules = []
    for group in groups:
        chain: _Rule | None = None
        for edge in sorted(group, key=lambda item: item["x0"]):
            if chain is not None and edge["x0"] <= chain.x1 + RULE_GAP:
                if abs(edge["x0"] - chain.x1) <= RULE_GAP:
                    chain.joints.append(edge["x0"])
                chain.x1 = max(chain.x1, edge["x1"])
                continue
            if chain is not None:
                rules.append(chain)
            chain = _Rule(edge["top"], edge["x0"], edge["x1"], [])
        if chain is not None:
            rules.append(chain)
    return [rule for rule in rules if rule.x1 - rule.x0 >= RULE_SHARE * page.width]


def _rule_tables(page: Any) -> list[tuple[tuple[float, float, float, float], list[list[str]]]]:
    """
    Таблицы, размеченные одними горизонтальными линейками (верх, линейки шапки, низ), без
    вертикальных линий: pdfplumber их не видит. Тело — строки текста под линейкой, под
    которой идут значения; столбцы — по стыкам отрезков линеек таблицы; шапка — полосы
    между линейками над телом. Шапка кончается на прошлой таблице, на полосе без текста
    или со значениями. Столбцы без текста во всей таблице отбрасываются.
    """
    rules = _rules(page)
    if not rules:
        return []
    words = page.extract_words(x_tolerance=WORD_GAP)
    tables = []
    taken = -1  # последняя линейка, уже вошедшая в таблицу
    for index, rule in enumerate(rules):
        if index <= taken:
            continue
        limit = rules[index + 1].top if index + 1 < len(rules) else page.height
        lines = _lines_below(page, rule.x0, rule.x1, rule.top, limit, x_tolerance=WORD_GAP)
        bounds = _rule_bounds(rule, [rule])
        placed = [_placed(line, bounds) for line in lines]
        if len(bounds) - 1 < MIN_COLUMNS or sum(map(_has_values, placed)) < MIN_ROWS:
            continue
        start = index
        while start - 1 > taken and _header_band(words, rules[start - 1], rules[start], rule):
            start -= 1
        bounds = _rule_bounds(rule, rules[start : index + 1])
        header = [
            row
            for number in range(start, index)
            for row in _header_rows(words, rules[number].top, rules[number + 1].top, bounds)
        ]
        body = _joined([_placed(line, bounds) for line in lines])
        bottom = max(word["bottom"] for line in lines for word in line)
        height = max(word["bottom"] - word["top"] for line in lines for word in line)
        tables.append(((rule.x0, rules[start].top, rule.x1, bottom), _filled([*header, *body])))
        # Линейка сразу под телом — нижняя граница этой таблицы, а не верх следующей.
        taken = index + 1 if limit - bottom <= GAP_LINES * height else index
    return tables


def _rule_bounds(rule: _Rule, rules: list[_Rule]) -> list[float]:
    """Границы столбцов: края линейки над телом и стыки линеек таблицы внутри неё."""
    joints = sorted(
        joint
        for item in rules
        for joint in item.joints
        if rule.x0 + LINE_TOLERANCE < joint < rule.x1 - LINE_TOLERANCE
    )
    bounds = [rule.x0]
    for joint in joints:
        if joint - bounds[-1] > LINE_TOLERANCE:
            bounds.append(joint)
    return [*bounds, rule.x1]


def _band_words(
    words: list[dict[str, Any]], left: float, right: float, top: float, bottom: float
) -> list[dict[str, Any]]:
    """
    Слова полосы: в ширине таблицы, середина по высоте — внутри полосы. Слова берутся со
    всей страницы: обрезка страницы подрезала бы рамку слова на линейке, и строка попала
    бы в обе полосы.
    """
    return [
        word
        for word in words
        if word["x1"] > left
        and word["x0"] < right
        and top <= (word["top"] + word["bottom"]) / 2 < bottom
    ]


def _header_band(words: list[dict[str, Any]], upper: _Rule, lower: _Rule, rule: _Rule) -> bool:
    """Полоса между линейками — шапка: в ширине таблицы, невысокая, с текстом без значений."""
    if lower.top - upper.top > HEADER_BAND:
        return False
    if upper.x0 < rule.x0 - LINE_TOLERANCE or upper.x1 > rule.x1 + LINE_TOLERANCE:
        return False
    band = _band_words(words, rule.x0, rule.x1, upper.top, lower.top)
    return bool(band) and not _band_values(band)


def _band_values(words: list[dict[str, Any]]) -> bool:
    """В полосе строка значений: два числа и больше в одной строке, кроме годов."""
    lines: dict[int, int] = {}
    for word in words:
        text = word["text"]
        if _is_number(text) and not (text.isdigit() and int(text) in _YEARS):
            key = round(word["top"] / LINE_TOLERANCE)
            lines[key] = lines.get(key, 0) + 1
    return any(count > 1 for count in lines.values())


def _header_rows(
    words: list[dict[str, Any]], top: float, bottom: float, bounds: list[float]
) -> list[list[str]]:
    """
    Строки шапки из полосы между линейками. Слова через пробел — одна надпись, пока граница
    столбца не попала в промежуток между ними; надпись над несколькими столбцами (граница
    проходит сквозь слово) — в первом из них, остальные пустые, как у объединённой клетки
    Word. Под такой надписью в той же полосе бывают подписи столбцов («млн рублей», «в % к
    …»): надпись со строками над ней — верхняя строка шапки, подписи — нижняя.
    """
    lines: list[list[dict[str, Any]]] = []
    band = _band_words(words, bounds[0], bounds[-1], top, bottom)
    for word in sorted(band, key=lambda item: (item["top"], item["x0"])):
        if lines and _same_line(word, lines[-1]):
            lines[-1].append(word)
        else:
            lines.append([word])
    pieces = [_pieces(line, bounds) for line in lines]
    covered = _covered(pieces)
    upper: list[list[str]] = [[] for _ in range(len(bounds) - 1)]
    lower: list[list[str]] = [[] for _ in range(len(bounds) - 1)]
    for number, line in enumerate(pieces):
        for first, _last, text in line:
            cover = covered.get(first)
            if cover is None:
                # Подпись столбца без общей надписи — сверху, как клетка, объединённая по высоте.
                upper[first].append(text)
            elif number < cover[1]:
                upper[cover[0]].append(text)
            else:
                lower[first].append(text)
    rows = [[" ".join(parts) for parts in cells] for cells in (upper, lower)]
    return [row for row in rows if any(row)]


def _covered(pieces: list[list[tuple[int, int, str]]]) -> dict[int, tuple[int, int]]:
    """
    Столбцы под надписью над несколькими столбцами: её первый столбец и строка, с которой
    под ней идут подписи столбцов (в строке начинается надпись не в первом её столбце).
    """
    covered: dict[int, tuple[int, int]] = {}
    for number, line in enumerate(pieces):
        for first, last, _text in line:
            if last == first:
                continue
            end = next(
                (
                    later
                    for later in range(number + 1, len(pieces))
                    if any(first < start <= last for start, _end, _text in pieces[later])
                    and not _continued_date(pieces[later], first, last)
                ),
                len(pieces),
            )
            for column in range(first, last + 1):
                if column not in covered or end > covered[column][1]:
                    covered[column] = (first, end)
    return covered


def _continued_date(line: list[tuple[int, int, str]], first: int, last: int) -> bool:
    """Конец общей надписи пересёк границу двух дочерних ячеек: «плата в мае | 2026»."""
    parts = [(start, text) for start, _, text in line if first <= start <= last]
    if len(parts) != 2 or parts[0][0] != first or not re.fullmatch(r"(?:19|20)\d{2}", parts[1][1]):  # noqa: PLR2004
        return False
    return bool(
        re.search(
            r"\b(?:в|за)\s+(?:январ[ьея]|феврал[ьея]|март[ае]?|апрел[ьея]|ма[йея]|ию[нл][ьея]|"
            r"август[ае]?|сентябр[ьея]|октябр[ьея]|ноябр[ьея]|декабр[ьея])$",
            parts[0][1],
            re.I,
        )
    )


def _pieces(line: list[dict[str, Any]], bounds: list[float]) -> list[tuple[int, int, str]]:
    """Надписи строки шапки: первый и последний столбец (по краям слов) и текст."""
    pieces: list[list[dict[str, Any]]] = []
    for word in sorted(line, key=lambda item: item["x0"]):
        if pieces:
            last = pieces[-1][-1]
            apart = any(
                last["x1"] - STRADDLE <= bound <= word["x0"] + STRADDLE for bound in bounds[1:-1]
            )
            if not apart and word["x0"] - last["x1"] < PHRASE_GAP * (word["bottom"] - word["top"]):
                pieces[-1].append(word)
                continue
        pieces.append([word])
    found = []
    for piece in pieces:
        head, tail = piece[0], piece[-1]
        first = min(head["x0"] + STRADDLE, (head["x0"] + head["x1"]) / 2)
        last = max(tail["x1"] - STRADDLE, (tail["x0"] + tail["x1"]) / 2)
        text = " ".join(word["text"] for word in piece)
        found.append((_column(bounds, first), _column(bounds, last), text))
    return found


def _column(bounds: list[float], x: float) -> int:
    return min(max(bisect.bisect(bounds, x) - 1, 0), len(bounds) - 2)


def _filled(rows: list[list[str]]) -> list[list[str]]:
    """Без столбцов, пустых во всей таблице."""
    width = max(map(len, rows), default=0)
    keep = [index for index in range(width) if any(index < len(row) and row[index] for row in rows)]
    return [[row[index] if index < len(row) else "" for index in keep] for row in rows]

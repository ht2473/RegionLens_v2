# Команды управления

Команды выполняются из корня проекта в активном окружении. Для запуска через uv
добавьте `uv run` перед `python`. Например, `uv run python manage.py etl_build --check`.

| Команда | Назначение |
|---|---|
| `python manage.py seed_reference` | Загрузка справочника территорий с проверкой целостности (`--check` — только проверка) |
| `python manage.py etl_build --full` | Полная сборка аналитического склада |
| `python manage.py etl_build --marts` | Пересчёт витрин без перезагрузки наблюдений |
| `python manage.py etl_build --check` | Профиль исходного файла без записи |
| `python manage.py seed_content`, `seed_content_en` | Тексты методики и глоссария на двух языках |
| `python manage.py seed_catalog_names` | Английские названия разделов, показателей, разрезов, единиц, изданий и переводы примечаний (`--check` — перечень непереведённого) |
| `python manage.py build_boundaries` | Подготовка границ субъектов для карты (`--input FILE` — из скачанного файла) |
| `python manage.py collect --all` | Сбор выпусков источников: в архив, разбор, пересборка склада; с `--due` и `--all` — ещё и проверка новой версии набора (`--due` — кому пора, `--url`, `--file`, `--reparse`, `--no-build`, `--verify`; `--restore` — журнал выпусков по разобранным файлам) |
| `python manage.py visits` | Статистика посещений по журналу Caddy (GoAccess из образа; на стенде — таймер раз в час) |
| `python manage.py prune_personal_data` | Удаление персональных данных по сроку из политики обработки (на стенде — таймер раз в сутки) |
| `python manage.py reset_two_factor ПОЧТА` | Выключить вход с кодом у учётной записи, потерявшей телефон и резервные коды |
| `python manage.py crypto_keys` | Новые ключи: для секретов в базе (`--field`) и для резервных копий (`--backup ФАЙЛ`) |
| `python manage.py reencrypt_secrets` | Перешифровать ключи кодов входа текущим ключом после смены (`--dry-run` — только посчитать) |
| `python manage.py record_backup` | Отметка о снятой резервной копии для панели (вызывает `scripts/backup.sh`) |
| `python manage.py backup_seal КАТАЛОГ` | Зашифровать файлы резервной копии и подписать опись |
| `python manage.py seal_sources --help` | Параметры подписи описи выпуска на машине подготовки |
| `python manage.py verify_receipt --help` | Проверка файла и ZIP с подтверждением без обращения к сайту |
| `python manage.py backup_verify ОПИСЬ` | Проверить подпись описи и суммы файлов копии, ничего не расшифровывая |
| `python manage.py backup_open ОПИСЬ` | Проверить и расшифровать копию для восстановления (закрытый ключ приносит администратор) |
| `python manage.py userdata_build ВЕРСИЯ extract\|build` | Разбор большой таблицы своих данных отдельным процессом (запускается со страницы мастера) |
| `python manage.py userdata_summarize ВЕРСИЯ` | Сводка большой таблицы своих данных отдельным процессом |
| `python manage.py userdata_worker` | Служба разборов своих данных: выполняет заявки сайта из очереди (на стенде — контейнер `userdata-worker`) |
| `python scripts/userdata_corpus.py check\|files\|tables\|build` | Замер распознавания и пути до карты на корпусе настоящих файлов (корпус — вне репозитория) |
| `python scripts/i18n_tools.py extract --locale en` | Обновление каталога перевода интерфейса |
| `python scripts/i18n_tools.py compile` | Сборка двоичного каталога перевода |

Новый выпуск набора загружается и из панели управления («Загрузка данных»): файл
проверяется сборкой рядом с рабочим складом и отчётом о различиях, а после решения
администратора склад собирается из него отдельным процессом (`etl_build --run`); ход
сборки виден на карточке запуска. Одновременно идёт не больше одной сборки.

Сборка склада требует исключительного доступа к файлу DuckDB. В Windows запущенный
сервер разработки держит файл открытым, и сборка завершится сообщением «файл занят
другим процессом» — остановите сервер на время сборки. На Linux новый склад подменяет
прежний и при работающем сервере.


## Обновление зависимостей

Изменения версий вносите в `uv.lock` через `uv lock --upgrade-package ИМЯ`.
После этого пересоберите `requirements.txt` из того же файла версий.

```bash
uv export --locked --no-dev --no-emit-project --format requirements-txt -o requirements.txt
uv sync --frozen
```

В `requirements.txt` входят основные зависимости. Образ приложения собирается
из `uv.lock` с дополнительной группой `production`, в которую входит Gunicorn.
Проверка в [CI](../.github/workflows/ci.yml) сравнивает версии и контрольные суммы
экспорта с `requirements.txt`. После обновления Playwright установите браузеры
командой `uv run playwright install chromium webkit`.

## Исходные файлы выпусков

Для повторного разбора выпусков нужен архив. В [выпуске данных](https://github.com/ht2473/RegionLens_v2/releases/tag/data-2026-11-19)
опубликованы ZIP и контрольная сумма. Выполните из корня репозитория в PowerShell.

```powershell
$base = "https://github.com/ht2473/RegionLens_v2/releases/download/data-2026-11-19"
$name = "regionlens-archive-2026-11-19.zip"
Invoke-WebRequest "$base/$name" -OutFile $name
Invoke-WebRequest "$base/$name.sha256" -OutFile "$name.sha256"
$expected = (Get-Content "$name.sha256" -Raw).Trim().Split(" ")[0]
if ((Get-FileHash $name -Algorithm SHA256).Hash -ne $expected) {
    throw "Не совпала контрольная сумма архива"
}
Expand-Archive $name -DestinationPath data/archive
uv run python manage.py collect --verify
uv run python manage.py collect --restore
uv run python manage.py collect rosstat_bulletin rosstat_grp cbr fns_sme --reparse
```

`collect --verify` сверяет каждый файл с описью, `collect --restore` дописывает журналу
выпусков пути к файлам, последняя команда заново разбирает выпуски указанных источников
и пересобирает склад. Склад получается тем же, что после `main.py --setup`. `git status` после этого
может показать файлы `data/sources` изменёнными: в каждом записаны версии библиотек,
которыми он сохранён. Таблицы и сведения о выпусках в них те же.

[Локальный запуск](../README.md#быстрый-старт)

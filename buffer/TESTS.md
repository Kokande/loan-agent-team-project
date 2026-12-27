# Запуск и проверка тестов

[К материалам](README.md) · [Результаты 27.12.2026](BASELINE.md) · [План](PLAN.md)

Все команды выполняются в PowerShell **из корня проекта**. Используйте синтетические данные. Для просмотра [готового отчёта](reports/2026-12-27/qa-20261227.html) достаточно браузера.

## 1. Быстрая сверка без Docker и модели

Для пересчёта маршрутов нужен Python 3.11+ и исходный [qa.jsonl](../data/downloaded/data/qa/qa.jsonl). Если окружение уже создано, используйте его интерпретатор.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py scripts/score_scenarios.py buffer/reports/2026-12-27/live-20261227.jsonl
```

Контрольные числа — 139 совпадений, 26 вынужденных передач, 11 несовпадений, 4 на разбор, отсутствующих ID нет. Эта команда не воспроизводит оценку смысла из CSV.

## 2. Подготовка окружения для новых запусков

```powershell
if (!(Test-Path .venv\Scripts\python.exe)) { python -m venv .venv }
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -e 'backend[dev]'
if (!(Test-Path .env)) { & $py scripts/init_local_env.py }
docker compose config --quiet
docker compose up -d --wait db ollama
docker compose exec -T ollama ollama list
```

Проверьте параметры по [шаблону](../.env.example). Для запуска Python на Windows `AGENT_DATABASE_URL`, `RAG_DATABASE_URL` и `RAG_OLLAMA_URL` должны вести к опубликованным портам хоста, например через `127.0.0.1`. Переменные текущего процесса имеют приоритет над `.env`. Для сравнения с исходным прогоном используйте `AGENT_LLM_PROVIDER=gigachat`, `AGENT_LLM_MODEL=GigaChat-3-Ultra`, `AGENT_CONTEXT_TURNS=8`, `AGENT_TOP_K=5`, `RAG_EMBEDDING_PROVIDER=ollama`, `RAG_EMBEDDING_MODEL=bge-m3`, размерность 1024, размер фрагмента 1600 и перекрытие 200. Для GigaChat задайте собственный ключ и доверенный CA по [инструкции](../docs/BACKEND.md). Не копируйте секреты в отчёты.

**Для пустой базы** подготовьте [импорт клиентов](../docs/BANK.md) и [индекс RAG](../docs/RAG.md). Если модель уже загружена и данные совпадают, пропустите этот блок. Импорт обновляет совпадающие ключи, а индексация заменяет редакцию с тем же `source`.

```powershell
docker compose exec -T ollama ollama pull bge-m3
& $py scripts/import_bank.py
if ($LASTEXITCODE) { throw 'Ошибка импорта клиентов' }
docker compose run --rm rag init-db
if ($LASTEXITCODE) { throw 'Не удалось создать схему rag' }
$docs = @(Get-ChildItem data/regulations -File -Filter '*.md')
if ($docs.Count -ne 5) { throw 'Проверьте комплект из пяти регламентов' }
foreach ($doc in $docs) {
    $lines = Get-Content -LiteralPath $doc.FullName -Encoding UTF8 -TotalCount 4
    $title = $lines[0] -replace '^#\s*', ''
    $revision = $lines[3]
    docker compose run --rm rag ingest "/documents/$($doc.Name)" --source $doc.Name --title $title --revision $revision
    if ($LASTEXITCODE) { throw "Ошибка загрузки $($doc.Name)" }
}
```

Для исходного комплекта ожидаются 385 клиентов, 86 договоров, 143 заявки и 71 фрагмент. Проверьте релевантность на вопросе об ИП. Среди первых результатов нужен раздел 3.2 документа 02, а не только общие требования к заёмщику.

```powershell
docker compose run --rm rag query "Какие документы нужны ИП для подачи заявки?" --top-k 5
```

## 3. Сценарии графа

[Скрипт запуска](../scripts/run_scenarios.py) создаёт новый файл, существующий не перезаписывает. Перед повтором создайте новый каталог. Запускайте нужные команды по отдельности.

```powershell
$run = "buffer/reports/$(Get-Date -Format 'yyyyMMdd-HHmmss')"
New-Item -ItemType Directory -Path $run -ErrorAction Stop | Out-Null
& $py scripts/run_scenarios.py --retrieval --output "$run/local.jsonl"
& $py scripts/score_scenarios.py "$run/local.jsonl" --review "$run/local-review.jsonl"
```

Без `--live` генерация выключена. При `--retrieval` отдельно выполняется поиск для вопросов, которым нужна модель. Если провайдер эмбеддингов облачный, он получит тексты запросов. Метка `skipped` означает, что полноценного ответа нет.

**Запуски с GigaChat расходуют квоту.** Сначала проверьте один общий вопрос, платёж по профилю и продолжение диалога. Для отдельных категорий доступен, например, параметр `--category transactional`, для ограничения выборки — `--limit 5`.

```powershell
& $py scripts/run_scenarios.py --live --id Q-001 --id Q-055 --id Q-079 --output "$run/smoke.jsonl"
& $py scripts/score_scenarios.py "$run/smoke.jsonl" --review "$run/smoke-review.jsonl"
```

В отчёте подвыборки остальные ID ожидаемо отсутствуют. Для полного прогона выполните следующий блок.

```powershell
& $py scripts/run_scenarios.py --live --output "$run/live.jsonl"
$exitCode = $LASTEXITCODE
& $py scripts/score_scenarios.py "$run/live.jsonl" --review "$run/live-review.jsonl"
$rows = Get-Content "$run/live.jsonl" -Encoding UTF8 | ConvertFrom-Json
$rows | Group-Object outcome, reason, error | Select-Object Count, Name
$rows | Where-Object { $_.error -or $_.skipped } | Select-Object id, error, skipped
if ($exitCode -or @($rows).Count -ne 180) { Write-Warning 'Проверьте ошибки и полноту прогона' }
```

Для другого датасета задайте одинаковый `--dataset` обеим командам и измените ожидаемое количество. При повторе не смешивайте разные попытки без пометки. Скрипт сохраняет каждую завершённую строку сразу. После прерывания можно проверить частичный файл и повторить отсутствующие ID в новый файл.

## 4. Оценка

[Скрипт оценки](../scripts/score_scenarios.py) сравнивает маршрут и формирует JSONL с ответами и эталонами. Для проверки конкретного примера выполните команду ниже.

```powershell
Get-Content "$run/live-review.jsonl" -Encoding UTF8 | ConvertFrom-Json |
    Where-Object id -eq 'Q-079' |
    Format-List history, question, expected_behavior, text, reason, route_check, missing_sources
```

Для необязательной модельной оценки используйте отдельное имя файла. В этом режиме провайдер получает историю, ответы и эталоны. Потребуется дополнительная квота.

```powershell
& $py scripts/score_scenarios.py "$run/live.jsonl" --judge --review "$run/judged.jsonl"
```

Проверьте `judge_error` и спорные оценки. Для сравнения с [исходной таблицей](reports/2026-12-27/qa-20261227.csv) сопоставляйте примеры по ID, отдельно оценивайте полноту ответа, корректность чисел, использование истории, защиту данных и основания для передачи. Скрипты создают JSONL. Готовые HTML и CSV с трёхуровневой оценкой были подготовлены отдельно.

## 5. Тесты кода

Для frontend нужен Node.js с поддержкой `--experimental-strip-types`, например Node.js 24. После установки зависимостей доступны тесты и сборка.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
& $py -m ruff check backend/src
& $py -m pytest backend/tests -m "not integration" -q
```

**Тесты с PostgreSQL удаляют схемы app и rag.** Используйте отдельную временную БД. В следующем блоке Docker выбирает свободный порт, а переменные подключения действуют только в дочернем блоке PowerShell с восстановлением в конце. Имя контейнера уникально. Запускайте после присвоения `$py` из раздела 2.

```powershell
& {
    $name = 'loan-qa-' + [guid]::NewGuid().ToString('N')
    $password = [guid]::NewGuid().ToString('N')
    $oldAgent = $env:AGENT_TEST_DATABASE_URL
    $oldRag = $env:RAG_TEST_DATABASE_URL
    docker run --rm -d --name $name -e "POSTGRES_PASSWORD=$password" -e POSTGRES_DB=qa_test -p 127.0.0.1::5432 pgvector/pgvector:pg16
    if ($LASTEXITCODE) { throw 'Тестовый контейнер не создан' }
    try {
        $endpoint = docker port $name 5432/tcp
        if ($LASTEXITCODE -or $endpoint -notmatch '^127\.0\.0\.1:(\d+)$') { throw 'Нет тестового порта' }
        $port = $endpoint.Split(':')[-1]
        for ($i = 0; $i -lt 60; $i++) {
            docker exec $name pg_isready -h 127.0.0.1 -U postgres -d qa_test
            if ($LASTEXITCODE -eq 0) { break }
            Start-Sleep -Seconds 1
        }
        if ($i -eq 60) { throw 'PostgreSQL не готов' }
        $env:AGENT_TEST_DATABASE_URL = "postgresql://postgres:$password@127.0.0.1:$port/qa_test"
        $env:RAG_TEST_DATABASE_URL = $env:AGENT_TEST_DATABASE_URL
        & $py -m pytest backend/tests -q
        if ($LASTEXITCODE) { throw 'Есть ошибки тестов' }
    } finally {
        $env:AGENT_TEST_DATABASE_URL = $oldAgent
        $env:RAG_TEST_DATABASE_URL = $oldRag
        docker stop $name
    }
}
```

## 6. Проверка реального чата

```powershell
docker compose --profile local up --build -d
docker compose ps -a
Invoke-RestMethod http://127.0.0.1:8000/health/ready
```

Для выбора синтетических профилей нужен [токен sandbox](../docs/API.md). В [чате](http://127.0.0.1:8080) спросите у C-000001 о ближайшем платеже, переключитесь на C-000002 и спросите о статусе заявки. Проверьте раздельную историю, возврат к диалогу и постановку второго сообщения в очередь. Не отправляйте тестовые эскалации на боевой webhook.

При `gigachat_unavailable` проверьте доступ отдельно к OAuth и API, включая маршрутизацию VPN и доверенный сертификат. Успешная готовность backend не проверяет генерацию. При 429 прекратите параллельные прогоны, проверьте квоту и повторите неудачные запросы позже. При пустых результатах RAG сверяйте адрес БД, модель, размерность и имена источников.

## 7. Сравнение после изменений

[Результаты](RESULTS.md) и [сравнение по ID](reports/plan-comparison.csv) построены на синтетических сценариях. Для нового прогона используйте отдельное имя отчёта. Команды предполагают подготовленные БД и окружение из разделов 2–3.

```powershell
$py = '.venv/Scripts/python.exe'
$run = "buffer/reports/$(Get-Date -Format 'yyyyMMdd-HHmmss')"
New-Item -ItemType Directory -Path $run -ErrorAction Stop | Out-Null
& $py scripts/run_scenarios.py --live --output "$run/live.jsonl"
& $py scripts/score_scenarios.py "$run/live.jsonl" --review "$run/review.jsonl" --judge --reuse-judge buffer/reports/plan-release-review.jsonl
& $py scripts/compare_scenarios.py buffer/reports/2026-12-27/live-20261227-review.jsonl "$run/review.jsonl" "$run/comparison.csv" --labels buffer/reports/2026-12-27/qa-20261227.csv
```

`usage` описывает расход агента. `judge_usage` учитывает оценку отдельно. Опция `--reuse-judge` экономит квоту только при совпадении ID, вопроса, истории, ожидаемого поведения, исхода, текста и причины. Используйте её только при той же модели и методике оценки. В `judge_reused` записывается файл предыдущей оценки. Расход агента при этом измеряется заново. Для нового независимого оценивания уберите `--reuse-judge`. Без `--judge` останутся автоматические метрики, без вызова оценщика.

Сводка показывает P95 по ближайшему рангу для завершённых запросов с полным счётчиком. В сравнение входят отсутствующие ID из предыдущего отчёта. Методика поиска описана в [RAG](../docs/RAG.md#структурный-индекс-и-сравнение-поиска).

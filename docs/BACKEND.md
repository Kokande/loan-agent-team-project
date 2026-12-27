# Запуск backend-агента без frontend

Реализован Python-backend с FastAPI, графом LangGraph, существующим RAG и устойчивой очередью в PostgreSQL. API и worker запускаются отдельными процессами из одного образа. Frontend для запуска и проверки не нужен; доступны Swagger UI и HTTP-команды.

Для синтетических клиентов доступно [чтение схемы bank и тестирование на QA](BANK.md). Критерии передачи оператору остаются учебными. Агент не принимает кредитные решения.

## Быстрый запуск: GigaChat для агента, Ollama для RAG

Нужны Docker Desktop / Engine с Linux-контейнерами и Compose v2; для терминального клиента — Python 3.11+. Все команды выполняются из корня проекта.

1. Для нового окружения выполните `python scripts/init_local_env.py`. Существующий `.env` не перезаписывайте. Скрипт создаёт отдельный случайный токен доступа к нашему API (`AGENT_API_TOKENS`).
2. Установите `AGENT_MODE=agent` и задайте в `.env` ключ `GIGACHAT_CREDENTIALS` из личного кабинета GigaChat (**Authorization key** без префикса `Basic`). Токен нашего API и временный access token для этого поля не подходят.
3. Проверьте конфигурацию:

   ```dotenv
   GIGACHAT_SCOPE=GIGACHAT_API_PERS
   GIGACHAT_BASE_URL=https://api.giga.chat/v1
   GIGACHAT_AUTH_URL=https://ngw.devices.sberbank.ru:9443/api/v2/oauth
   AGENT_LLM_PROVIDER=gigachat
   AGENT_LLM_MODEL=GigaChat-2-Pro
   RAG_EMBEDDING_PROVIDER=ollama
   RAG_EMBEDDING_MODEL=bge-m3
   RAG_EMBEDDING_DIMENSIONS=1024
   ```

4. Запустите БД и Ollama, скачайте только модель эмбеддингов:

   ```console
   docker compose up -d db ollama
   docker compose exec ollama ollama pull bge-m3
   ```

5. Запустите backend и терминальный чат:

   ```console
   docker compose up -d --build backend-api backend-worker
   docker compose ps -a
   python scripts/chat.py
   ```

   Работают PostgreSQL + pgvector, Ollama для эмбеддингов, API и worker. `backend-init` создаёт схемы `app` и `rag` и заканчивается с кодом 0. Модель генерации локально не скачивается. При смене ключа пересоздайте процессы командой `docker compose up -d backend-api backend-worker`: `restart` не перечитывает `.env`.

6. Откройте [Swagger UI](http://127.0.0.1:8000/docs) или [готовность API](http://127.0.0.1:8000/health/ready). API, БД и Ollama доступны только на localhost. В Swagger для Authorize нужен токен `demo` из `AGENT_API_TOKENS`, а не ключ GigaChat. Успешная readiness проверяет только API/схему БД; доступ к модели подтверждает завершённый запрос.

### Как подключён GigaChat

`src/gigachat.py` получает access token по OAuth, хранит его в памяти процесса и обновляет до истечения срока. После HTTP 401 выполняется одно обновление и один повтор; ошибки 429/5xx передаются worker для ограниченного повтора задания. Ключ, access token и тела ошибок не выводятся в журнал. [Контракт авторизации GigaChat](https://developers.sber.ru/docs/ru/gigachat/api/reference/rest/gigachat-api).

Генерация использует `/chat/completions` с JSON schema и последующей проверкой Pydantic. GigaChat получает вопросы, ограниченную историю и найденные фрагменты для маршрутизации, ответа и проверки. **Эмбеддинги и поиск RAG остаются на Ollama `bge-m3` и PostgreSQL.** Ключ GigaChat не передаётся отдельному RAG-контейнеру. [Структурированный вывод GigaChat](https://developers.sber.ru/docs/ru/gigachat/guides/structured-output).

Модель генерации задаётся через `AGENT_LLM_MODEL`; доступ зависит от аккаунта. Для организации scope меняется на `GIGACHAT_API_B2B` или `GIGACHAT_API_CORP` согласно её типу доступа. Качество на вашем корпусе требует отдельной оценки.

Пустой ответ GigaChat при HTTP 200 считается временной ошибкой `llm_empty_response`: worker повторяет ход в пределах `AGENT_MAX_ATTEMPTS`. Непустой ответ, не прошедший JSON/Pydantic-проверку, завершает ход с `invalid_model_response`. В журнал попадают только имя схемы и тип ошибки валидации.

По умолчанию `GIGACHAT_VERIFY_SSL=true`. Для дополнительного доверенного PEM CA bundle положите файл в `data/certs/` и задайте `GIGACHAT_DOCKER_CA_BUNDLE=/certs/имя.pem`. Для Python на хосте используется `GIGACHAT_CA_BUNDLE=путь/к/файлу.pem`. [Инструкция поставщика по сертификатам](https://developers.sber.ru/docs/ru/gigachat/certificates).

### Загрузка документов

В репозитории нет реального нормативного корпуса. Положите свой документ в `data/regulations/` и замените имя и метаданные в примере:

```console
docker compose run --rm rag ingest /documents/regulation.pdf --source lending-policy --title "Правила кредитования МСБ" --revision "Редакция 1"
docker compose run --rm rag query "Какие документы нужны для заявки?" --top-k 5
```

Поддерживаются TXT, MD, PDF с текстовым слоем и DOCX. После загрузки начните `/new` в терминальном чате. Без источников агент не сможет подтвердить нормативный ответ. Заполнение корпуса и проверка применимости редакций выполняются отдельно. Подробнее: [RAG.md](RAG.md).

## Другой совместимый API (не GigaChat)

Генерация и эмбеддинги настраиваются независимо. Можно использовать облачный API для обоих компонентов либо только для одного.

Для генерации в `.env`:

```dotenv
AGENT_LLM_PROVIDER=api
AGENT_LLM_MODEL=ИМЯ_ВАШЕЙ_CHAT_МОДЕЛИ
AGENT_LLM_URL=https://YOUR_PROVIDER/compatible-mode/v1
AGENT_LLM_DOCKER_URL=https://YOUR_PROVIDER/compatible-mode/v1
AGENT_LLM_API_KEY=ВАШ_КЛЮЧ
```

URL задаётся **без `/chat/completions`**. Нужен сервис, принимающий Bearer-ключ и `POST /chat/completions` с `messages`, `response_format: {"type":"json_object"}`, `temperature`, `max_tokens`, `stream: false`. Ответ должен содержать `choices[0].message.content` с JSON по переданной в промпте схеме. Не все модели поддерживают такой контракт; ошибки схемы завершают запуск с `invalid_model_response`. Для внешних API требуется HTTPS, перенаправления с ключом не выполняются. HTTP допускается только для loopback при разработке. HTTP Ollama допустим внутри локальной Docker-сети.

Для облачных эмбеддингов дополнительно настройте `RAG_EMBEDDING_PROVIDER=api`, `RAG_EMBEDDING_MODEL`, `RAG_EMBEDDING_API_BASE_URL`, `RAG_EMBEDDING_API_KEY` по [инструкции RAG](RAG.md). После настройки обоих облачных провайдеров достаточно:

```console
docker compose up -d --build backend-api backend-worker
```

Ollama не стартует, поскольку находится в профиле `local`. Если хотя бы один компонент использует Ollama, запустите её явно и скачайте нужную модель. При изменении `.env` пересоздайте процессы через `docker compose up -d backend-api backend-worker`; обычный `restart` не перечитывает окружение контейнера.

В облачном режиме выбранному сервису передаются вопросы, ограниченная история и найденные фрагменты. Перед использованием реальных данных нужно определить допустимого поставщика и правила обработки данных. Секреты передаются окружением; `.env` исключён из Git.

## Проверка без frontend

Для обычного диалога проще запустить `python scripts/chat.py`: клиент читает токен из `.env` и сохраняет одну сессию между сообщениями. Команды `/new`, `/status`, `/wait`, `/retry` и примеры Swagger описаны в [CHAT.md](CHAT.md).

Скопируйте значение токена `demo` из `.env` в переменную текущего терминала. Это **значение токена**, не JSON целиком.

PowerShell:

```powershell
$env:AGENT_TOKEN = 'ЗНАЧЕНИЕ_ТОКЕНА_ИЗ_ENV'
python scripts/backend_smoke.py
```

bash:

```bash
export AGENT_TOKEN='ЗНАЧЕНИЕ_ТОКЕНА_ИЗ_ENV'
python scripts/backend_smoke.py
```

По умолчанию скрипт отправляет «Позовите оператора». Этот маршрут проверяет API → PostgreSQL → worker → события без вызова моделей. При ненастроенном канале ожидается `handoff_requested` и `handoff.status: unavailable`; это успешная проверка обработки, но не доставки человеку. Скрипт создаёт отдельную сессию при каждом запуске и ждёт завершённого хода.

Для полного пути RAG и LLM, после загрузки документа:

```console
python scripts/backend_smoke.py "Какие документы нужны для заявки?"
```

Проверьте содержание ответа и его `citations` по исходному документу. Если результат — уточнение или передача оператору, это не доказательство корректного нормативного ответа. Скрипт завершается после ответа агента; последующую доставку webhook проверяйте через GET или команду `handoffs`.

### Ручной HTTP-пример в PowerShell

```powershell
$headers = @{ Authorization = "Bearer $env:AGENT_TOKEN" }
$chatId = [guid]::NewGuid().ToString()
$messageId = [guid]::NewGuid().ToString()
$body = @{
  session_id = $null
  client_chat_id = $chatId
  client_message_id = $messageId
  text = 'Какие документы нужны для заявки?'
} | ConvertTo-Json
$accepted = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/v1/invoke' -Headers $headers -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
$accepted
$sessionId = $accepted.session_id
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/get?session_id=$sessionId&after_event_id=0" -Headers $headers | ConvertTo-Json -Depth 10
```

`invoke` возвращает HTTP 202 после commit, а не готовый ответ. Повторяйте `get`, пока не появится `assistant.message` или `run.failed`. Курсор для следующего чтения — `next_event_id`; если `has_more=true`, сразу прочитайте следующую страницу. Для следующего сообщения используйте прежние `session_id` и `client_chat_id`, но новый `client_message_id`.

## Действующий контракт API

### GET `/api/v1/info`

Проверяет Bearer-токен и готовность схемы приложения. Возвращает режим API в поле `mode` со значением `agent`, `demo` или `rag`. Доступность модели и worker проверяется отдельным запросом через чат. [Подключение веб-клиента](API.md).

### POST `/api/v1/invoke`

Тело: `session_id: UUID | null`, `client_chat_id: str`, `client_message_id: str`, `text: str`.

- `text` — 1–8000 символов после удаления крайних пробелов; идентификаторы клиента — 1–100 букв, цифр, `_`, `-`, `.`.
- Первый запрос с `session_id: null` создаёт или находит сессию по `(principal_id, client_chat_id)`.
- Веб-клиент формирует `client_chat_id` из двух UUID через точку. Первый задаёт список чатов браузера, второй идентифицирует диалог. Новый чат получает новый второй UUID. При продолжении восстанавливаются оба идентификатора и `session_id`.
- Повтор `(session, client_message_id)` с тем же нормализованным текстом возвращает те же идентификаторы и текущий статус запуска. Иной текст с прежним ключом — 409.
- Подтверждение: `{session_id, message_id, run_id, status}`. В `human_pending` новые сообщения сохраняются со `status: awaiting_operator` и `run_id: null`.

### GET `/api/v1/chats`

Запрос требует Bearer-токен и заголовок `X-Chat-History` с UUID списка браузера. Параметр `offset` начинается с 0, `limit` от 1 до 100, по умолчанию 30. Ответ содержит `chats` и `has_more`. У каждой записи есть `session_id`, `client_chat_id`, `session_state`, `title` и `updated_at`. Выборка ограничена субъектом токена и префиксом идентификатора чата. Время последнего входящего сообщения определяет порядок от новых к старым.

### GET `/api/v1/get`

Параметры: `session_id`, `after_event_id` (по умолчанию 0), `limit` (1–100, по умолчанию 100).

Ответ: `session_id`, `session_state`, `events`, `next_event_id`, `has_more`, `active_run_id`, `queued_count`, `awaiting_operator_count`, `handoff`. Курсор — номер события внутри одной сессии. Чтение не удаляет события; повтор может вернуть те же события. Курсор за пределами текущего журнала даёт 422. Пустая страница не меняет курсор.

События:

| Тип | Содержимое |
| --- | --- |
| `message.accepted` | Идентификаторы сообщения и запуска, статус приёма. С заголовком `X-Chat-History` также возвращаются `client_message_id` и `text` из таблицы сообщений. Несовпадение UUID списка с префиксом чата даёт 404 |
| `run.started` | run_id, номер attempt |
| `run.retrying` | run_id, безопасный error_code, retryable=true |
| `assistant.message` | run_id, reply_to_message_id, outcome, text, citations |
| `run.failed` | run_id, error_code, retryable=false после прекращения автоматических попыток |
| `handoff.updated` | handoff_id, status, ticket_id или null |
| `session.closed` | Подтверждение административного закрытия |

Исходы ответа: `answer`, `clarification`, `handoff_requested`. Источники нормативного ответа содержат evidence_id, source, title, revision, effective_date, chunk_index, page, score. Внутренние снимки evidence и feedback критика в публичные события не попадают.

Ошибки: 401 — неверный токен; 404 — отсутствующая или чужая сессия; 409 — конфликт ключа/чата либо закрытая сессия; 422 — неверный запрос; 429 + `Retry-After` — очередь заполнена; 503 — недоступность БД. Ошибка модели после принятия запроса возвращается событием, а не изменяет уже отправленный HTTP 202.

### Авторизация первой версии

`AGENT_API_TOKENS` — JSON-объект `субъект → случайный секрет`. Все сессии принадлежат субъекту, определённому по Bearer-токену, а не по пользовательскому тексту. Один общий токен означает одного общего субъекта, поэтому для разных пользователей нужны разные записи. Это конфигурационная авторизация для пилота; полноценный вход, ротация ключей без перезапуска, глобальные rate limits и TLS-терминация ещё требуют интеграции.

## Реальная логика графа и очередь

1. `route` обрабатывает явные триггеры передачи, ограничения и ряд запросов к договорам и заявкам без LLM. Остальные обращения классифицирует модель с учётом истории.
2. `retrieve`: существующий RAG вызывается через `asyncio.to_thread`; сохраняется снимок используемых фрагментов и их hash.
3. `draft`: модель возвращает только утверждения с evidence_ids. Если доказательств мало, допускается одна переформулировка и повторный поиск.
4. `verify`: код проверяет существование ссылок и чисел в цитируемых фрагментах; модель-критик дополнительно проверяет смысл. Допускается одно исправление. При неуспехе — запрос оператору.
5. Worker атомарно фиксирует итог, событие и при необходимости запись outbox.

Уточнение завершает текущий ход; следующее сообщение обрабатывается как новый ход с историей. История ограничена последними `AGENT_CONTEXT_TURNS` завершёнными ходами и бюджетом 24000 символов. Суммаризация истории и checkpoint-продолжение отдельных узлов пока не реализованы: после сбоя повторяется весь ход. До фиксации результата граф только читает внешние данные, поэтому повтор не создаёт внешнюю заявку; передача вынесена в устойчивый outbox.

Очередь FIFO внутри сессии, разные сессии могут выполняться параллельно. Worker арендует сессию, обновляет heartbeat и проверяет поколение аренды при записи. После истечения lease старый worker не может опубликовать результат. Отложенный повтор блокирует последующие сообщения этой сессии. Максимум попыток применяется и к восстановлению после падения. Гарантируется единственная зафиксированная публикация на ход, но вызов модели при восстановлении может повториться.

Один worker одновременно выполняет один ход и обслуживает доставку оператору. Для увеличения параллелизма:

```console
docker compose up -d --scale backend-worker=2 backend-worker
```

Отмена корутины не останавливает уже запущенный синхронный RAG-поток. При общем дедлайне или потере lease worker завершает процесс; Compose перезапускает его. Незавершённый ход восстанавливается после lease. Ожидание остановки внешних вызовов ограничено их собственными таймаутами; при остановке контейнера действует `stop_grace_period`.

## Передача оператору

Без `AGENT_HANDOFF_URL` запрос сохраняется как `unavailable`, сессия переходит в `human_pending`. Ответ явно говорит, что доставки нет. Автоматический ответ на последующие сообщения не формируется; уже принятые задания и новые сообщения остаются в БД. Не включайте такой режим в обслуживающий клиентов интерфейс как якобы действующую связь с оператором.

Чтобы подключить принимающую систему, задайте HTTPS URL и, при необходимости, `AGENT_HANDOFF_TOKEN`. Worker отправляет POST с `Idempotency-Key: <handoff_id>` и JSON `{handoff_id, session_id, reason, question, citations}`. Принимающая сторона должна дедуплицировать ключ и вернуть HTTP 200/201 с `{"ticket_id":"..."}`. Только после этого статус становится `delivered`. Это подтверждение приёма заявки внешней системой, а не подключения человека к чату.

HTTP 429 и временные 5xx, а также сетевые ошибки повторяются с тем же ключом в пределах `AGENT_MAX_ATTEMPTS`. Перенаправления запрещены. Постоянная ошибка или невалидный ответ дают `failed`. Outbox совмещён с таблицей `app.handoffs`; его доставка имеет семантику «как минимум один раз», поэтому дедупликация на стороне оператора обязательна.

Входящие ответы оператора, уведомления о назначении, повторная отправка новых сообщений во внешний ticket и автоматическое возобновление чата пока не реализованы. Пока доступна ручная обработка из административного окружения:

```console
docker compose exec backend-api python -m src.manage handoffs
docker compose exec backend-api python -m src.manage conversation UUID_СЕССИИ
docker compose exec backend-api python -m src.manage close-session UUID_СЕССИИ
```

`conversation` показывает сообщения и ответы для уполномоченного администратора. Закрытие прекращает новые автоматические запуски, отменяет незавершённую доставку статусом `cancelled` и запрещает старому worker фиксировать ответ. Уже отправленный внешний webhook отозвать невозможно. Для нового обращения создайте новый чат.

## Настройки и эксплуатация

| Переменная | По умолчанию / назначение |
| --- | --- |
| `AGENT_DATABASE_URL` | Строка Psycopg; если пуста, используется RAG_DATABASE_URL |
| `AGENT_API_TOKENS` | Обязательный для API JSON с уникальными секретами |
| `AGENT_MODE` | `agent` для полного графа, `rag` для просмотра фрагментов, `demo` для учебных ответов. У API и worker режим должен совпадать |
| `AGENT_LLM_PROVIDER` | gigachat (текущая конфигурация), ollama или api |
| `AGENT_LLM_MODEL` | GigaChat-2-Pro в .env.example |
| `AGENT_LLM_URL` | Адрес для Python вне Docker |
| `AGENT_LLM_DOCKER_URL` | Адрес для api/ollama; GigaChat использует GIGACHAT_BASE_URL |
| `AGENT_LLM_TIMEOUT` / `AGENT_RUN_TIMEOUT` | 120 / 600 секунд |
| `AGENT_LEASE_SECONDS` | 45 секунд, heartbeat каждые lease/3 |
| `AGENT_MAX_ATTEMPTS` | 3, временные ошибки запуска откладываются на 2^attempt секунд |
| `AGENT_POLL_SECONDS` | 1 секунда между проверками пустой очереди |
| `AGENT_QUEUE_LIMIT` | 20 незавершённых/ожидающих оператора сообщений на сессию |
| `AGENT_CONTEXT_TURNS` | 8 завершённых ходов |
| `AGENT_TOP_K` / `AGENT_MIN_SCORE` | 5 / без порога; score не вероятность корректности |
| `AGENT_HANDOFF_URL` / `AGENT_HANDOFF_TOKEN` | Необязательный webhook и секрет |

API и worker не читают `.env` сами. Compose читает его и передаёт переменные контейнерам. Для Python вне Docker экспортируйте их в терминал; используйте `127.0.0.1` вместо `db`/`ollama`. Docker DSN использует параметры `POSTGRES_*` и внутренний адрес; не помещайте пароль с неподготовленными спецсимволами в URL.

```console
docker compose logs --tail 100 backend-init backend-api backend-worker
docker compose stop backend-api backend-worker
docker compose down
```

`down` сохраняет named volumes с БД и моделями. Не добавляйте `-v`, если хотите сохранить данные. В логах worker — идентификатор запуска, исход и безопасный код ошибки; тексты и ключи не печатаются. `invalid_model_response` означает несовместимый JSON или ответ не по схеме, `llm_http_error` — провайдер отклонил запрос, `run_timeout` — общий дедлайн, `database_unavailable` — БД. Тексты ошибок провайдера не возвращаются клиенту.

Очистка истории по сроку хранения, метрики, резервное копирование, схема реальных клиентов и правила применимости нормативных редакций остаются отдельными задачами. Критик и проверки ссылок снижают риск неподтверждённого ответа, но не доказывают юридическую корректность; нужен eval на реальном проверенном корпусе.

## Запуск Python вне Docker

```console
python -m venv .venv
.venv/Scripts/python.exe -m pip install -c backend/constraints.txt -e "backend[dev]"
```

На Linux/macOS вместо `.venv/Scripts/python.exe` используйте `.venv/bin/python`. После экспорта переменных из `.env` и запуска PostgreSQL/Ollama, из каталога `backend`:

```console
python -m src.manage init-all
python -m uvicorn src.app:create_app --factory --host 127.0.0.1 --port 8000
```

Во втором терминале с тем же окружением и активированной `.venv`: `python -m src.worker`. Используйте Python выбранной `.venv`, а не произвольный системный интерпретатор.

## Проверки разработки

Из `backend/` с установленными dev-зависимостями:

```console
python -m pytest -q
python -m ruff check .
```

Юнит-тесты используют синтетические документы и ответы моделей. Интеграционные тесты включаются отдельно через `AGENT_TEST_DATABASE_URL` и `RAG_TEST_DATABASE_URL`: **только отдельная тестовая БД**, поскольку тесты удаляют соответственно схемы `app` и `rag`. Без этих переменных проверки БД явно пропускаются. Не запускайте тестовые suites параллельно на одной тестовой БД.

Пример в PowerShell для специально созданной тестовой БД:

```powershell
$env:AGENT_TEST_DATABASE_URL = 'postgresql://USER:PASSWORD@127.0.0.1:5432/loan_agent_test'
$env:RAG_TEST_DATABASE_URL = $env:AGENT_TEST_DATABASE_URL
python -m pytest -q
```

Проверяются API/авторизация, ссылки и числовые утверждения, ограниченные попытки графа, FIFO, конкурентные повторы POST, потеря lease, единственность публикации, страницы событий и доставка webhook. Это проверки поведения программы, не качества реальной LLM.

## Файлы и техническое решение

- `backend/src/app.py`, `contracts.py`: HTTP и DTO.
- `settings.py`: валидация окружения.
- `agent/graph.py`, `agent/llm.py`: LangGraph и адаптеры структурированной генерации.
- `persistence/repository.py`, `persistence/migrations/001_initial.sql`: очередь, события, история, outbox, lease.
- `worker.py`: исполнение и доставка; `manage.py`: миграции и административные команды.
- `rag/`: существующая загрузка, поиск и eval без изменения интерфейса.
- `constraints.txt`: зафиксированные версии проверяемого окружения; constraints не устанавливают неиспользуемые пакеты.

Для этой реализации выбран FastAPI + LangGraph без отдельного LangChain-агента и без брокера сообщений. Это техническое решение текущей версии. Checkpoints отдельных узлов и двусторонняя интеграция оператора из [проекта архитектуры](../sites/rag-guide/dist/agent.html) остаются следующим этапом.

Использованные интерфейсы: [LangGraph StateGraph](https://docs.langchain.com/oss/python/langgraph/quickstart), [Ollama Chat](https://docs.ollama.com/api/chat), [структурированный вывод Ollama](https://docs.ollama.com/capabilities/structured-outputs). Версии пакетов фиксируются в constraints; изменение API провайдеров проверяйте перед обновлением.

## Контекст и контроль хода

В режиме `agent` до чтения профиля проверяются ограничения доступа и намерение. [Правила диалога](../backend/src/agent/dialog.py) восстанавливают продукт и операцию из последнего сохранённого состояния или из реплик. Внутреннее поле `result.dialog` в существующем JSONB хранит продукт, дату выбранного договора, операцию и ожидаемое уточнение. Если совпало несколько договоров, агент просит уточнение. Ответ записывается только при действующей аренде сессии. Новая миграция не нужна.

[Проверки](../backend/src/agent/rules.py) привязаны к редакции 01.03.2026 и заголовкам пунктов учебных регламентов. При смене редакции пересмотрите правила и тесты. Проверка доступных условий не заменяет решение банка. Для процедуры банкротства, точной даты последнего платежа и среднегодовой выручки за два года нельзя подставлять догадки. Банковские поля, использованные в расчётах, происходят из авторизованного профиля. Условные примеры полного погашения используют 30 дней и базу 365 дней.

У ответов модели проверяются ссылки, числа с учётом единиц, соответствие продукта, запрещённые сведения и заявления о выполненных действиях. Затем вызывается критик. Внутреннее поле `result.checks` хранит только номер попытки и код отклонения, без исходного ответа модели. Правила на регулярных выражениях не гарантируют распознавания всех перефразировок. Регистрация передачи и её доставка остаются разными событиями. См. [контракт и расход](API.md#расход-токенов-на-запрос).

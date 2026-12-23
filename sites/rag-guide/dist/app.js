const flows = {
  ingest: [
    ['Документ', 'load_pages()', 'Извлечь текст и сохранить страницы', 'TXT и MD читаются как UTF-8. PDF обрабатывает pypdf с сохранением номера страницы; пустые страницы пропускаются. Для DOCX python-docx извлекает абзацы и таблицы в порядке документа. Сканы требуют отдельного OCR.', 'documents.py'],
    ['Чанки', 'chunk_pages()', 'Разбить текст на фрагменты', 'По умолчанию окно — 1600 символов, перекрытие — 200. Алгоритм ищет границу абзаца, строки, предложения или слова во второй части окна. Фрагменты не пересекают границы страниц PDF. Нумерация чанков начинается с нуля.', 'documents.py'],
    ['Векторы', 'embed(texts)', 'Превратить фрагменты в векторы', 'RAGService отправляет чанки пакетами по 16. Ollama использует bge-m3 по умолчанию; APIEmbedder дополнительно делит пакет на группы до 10. Векторы проверяются на размерность, конечность значений и ненулевую норму после преобразования в float32.', 'embeddings.py'],
    ['Хранилище', 'replace_document()', 'Атомарно сохранить редакцию', 'Метаданные и чанки записываются в схему rag. Один source соответствует одной текущей редакции. Старые чанки заменяются транзакционно после успешной векторизации. Неизменённый fingerprint позволяет пропустить повторную индексацию ещё до чанкинга.', 'store.py']
  ],
  retrieve: [
    ['Вопрос', 'retrieve(query)', 'Принять поисковый запрос', 'Нужны непустой вопрос и top_k > 0. По умолчанию top_k = 5. Необязательный min_score должен лежать в диапазоне от −1 до 1; подходящее значение нужно определить на размеченных вопросах.', 'service.py'],
    ['Вектор', 'embed([query])', 'Использовать то же пространство', 'Вопрос векторизуется тем же провайдером и моделью, что и документы. RAGService проверяет совместимость embedder с хранилищем, а PgVectorStore — соответствие модели и размерности сохранённым настройкам БД.', 'service.py'],
    ['Поиск', 'store.search()', 'Выбрать ближайшие чанки', 'Точный поиск по косинусному расстоянию в pgvector выбирает top_k чанков. Затем применяется min_score, если он задан. Поэтому результатов может быть меньше k. Дополнительная сортировка по source и chunk_index делает порядок равных расстояний определённым.', 'store.py'],
    ['Контекст', 'list[SearchResult]', 'Вернуть текст и его источник', 'Каждый результат содержит source, title, revision, effective_date, chunk_index, text, page и score. Далее основной агент должен оценить достаточность материала и сформировать ответ. Этот этап генерации пока не реализован в RAG-модуле.', 'store.py']
  ]
};
let currentFlow = 'ingest';
const flowSteps = document.querySelector('#flow-steps');
const flowDetail = document.querySelector('#flow-detail');
function showStep(index) {
  const step = flows[currentFlow][index];
  flowSteps.querySelectorAll('button').forEach((button, i) => button.setAttribute('aria-pressed', String(i === index)));
  flowDetail.replaceChildren();
  const title = document.createElement('h3'); title.textContent = step[2];
  const description = document.createElement('p'); description.textContent = step[3];
  const reference = document.createElement('div'); reference.className = 'source-ref';
  const link = document.createElement('a'); link.href = `sources/backend/src/rag/${step[4]}.txt`; link.target = '_blank'; link.rel = 'noopener'; link.textContent = `Исходник: backend/src/rag/${step[4]}`;
  reference.append(link); flowDetail.append(title, description, reference);
}
function showFlow(name) {
  currentFlow = name;
  document.querySelectorAll('[data-flow]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.flow === name)));
  flowSteps.replaceChildren();
  flows[name].forEach((step, index) => {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'flow-step';
    const caption = document.createElement('small'); caption.textContent = `Этап ${index + 1}`;
    const title = document.createElement('strong'); title.textContent = step[0];
    const method = document.createElement('code'); method.textContent = step[1];
    button.append(caption, title, method); button.addEventListener('click', () => showStep(index)); flowSteps.append(button);
  });
  showStep(0);
}
document.querySelectorAll('[data-flow]').forEach(button => button.addEventListener('click', () => showFlow(button.dataset.flow)));
showFlow('ingest');

const files = [
  ['backend/src/rag/', 'service.py', 'Оркестрация RAG', 'Связывает загрузчик, чанкинг, векторизатор и хранилище. Рассчитывает fingerprint, пропускает неизменённые документы и векторизует новые чанки пакетами.', 'RAGService.ingest(...) → IngestResult\nRAGService.retrieve(...) → list[SearchResult]\nIngestResult: source, chunks, updated'],
  ['backend/src/rag/', 'documents.py', 'Извлечение и чанкинг', 'Читает TXT, MD, PDF и DOCX. Нормализует пробелы и переводы строк, удаляет нулевые символы. Делит каждую страницу на перекрывающиеся фрагменты с предпочтением текстовых границ.', 'Page(text, page)\nChunk(index, text, page)\nload_pages(path)\nchunk_pages(pages, chunk_size=1600, overlap=200)'],
  ['backend/src/rag/', 'embeddings.py', 'Контракт векторизатора и Ollama', 'Определяет протокол Embedder и адаптер Ollama без SDK. POST /api/embed отправляется с truncate: false: слишком длинный текст вызывает ошибку, а не молча обрезается.', 'Embedder: model, dimensions, embed(texts)\nOllamaEmbedder\nvalidate_vectors(vectors, count, dimensions)'],
  ['backend/src/rag/', 'api_embeddings.py', 'Облачные эмбеддинги', 'Совместимый POST /embeddings с Bearer-ключом. HTTPS обязателен, кроме loopback для разработки; перенаправления запрещены. Восстанавливает порядок по data[].index. Для 429 и выбранных временных 5xx — до двух повторов; Retry-After учитывается, слишком долгая задержка приводит к ошибке.', 'APIEmbedder(base_url, api_key, model, ...)\nmodel_name: имя модели для API\nmodel: api:{sha256(base_url)}:{model_name}'],
  ['backend/src/rag/', 'store.py', 'Транзакционное хранилище', 'Psycopg и pgvector: создание схемы, проверка модели, запись редакции, точный косинусный поиск и удаление документа. Данные клиентов не затрагиваются.', 'PgVectorStore.initialize()\nreplace_document(...)\nsearch(vector, top_k=5, min_score=None)\ndelete_document(source)'],
  ['backend/src/rag/', 'config.py', 'Сборка из окружения', 'create_rag() выбирает OllamaEmbedder или APIEmbedder, создаёт PgVectorStore и RAGService. Единственная точка сборки для CLI и будущего агента. Не читает файл .env автоматически.', 'RAG_DATABASE_URL\nRAG_EMBEDDING_PROVIDER=ollama|api\nRAG_CHUNK_SIZE / RAG_CHUNK_OVERLAP'],
  ['backend/src/rag/', '__init__.py', 'Публичный Python-интерфейс', 'Экспортирует фабрику, сервис, результаты, хранилище и адаптеры. Это точка импорта при подключении RAG к основному backend.', 'from src.rag import create_rag\nfrom src.rag import RAGService, SearchResult\nfrom src.rag import OllamaEmbedder, APIEmbedder'],
  ['backend/src/rag/', '__main__.py', 'Командная строка', 'argparse связывает команды с сервисом. Результат печатается в JSON; ошибки приводят к ненулевому коду завершения. Это CLI, а не HTTP-сервер.', 'python -m src.rag init-db\npython -m src.rag ingest ...\npython -m src.rag query ...\npython -m src.rag delete ...\npython -m src.rag eval ...'],
  ['backend/src/rag/', 'evaluation.py', 'Оценка релевантности', 'Вычисляет Recall@k по уникальным ожидаемым source и reciprocal rank первого релевантного чанка. Возвращает средние метрики и подробности каждого вопроса.', 'evaluate(cases, retrieve, top_k=5)\nВход: query, expected_sources\nВыход: recall_at_k, mrr, details'],
  ['backend/', 'tests/', 'Проверки поведения', 'test_documents, test_service, test_embeddings, test_api_embeddings, test_config и test_evaluation проверяют отдельные части. test_postgres содержит интеграционные сценарии БД и CLI. Для них нужна отдельная тестовая БД, схема rag в ней создаётся и удаляется.', 'python -m pytest\nRAG_TEST_DATABASE_URL включает интеграционные тесты\nБез этой переменной они пропускаются.', 'backend/tests/test_postgres.py'],
  ['backend/', 'pyproject.toml', 'Зависимости backend', 'Python ≥ 3.11. Реализованный модуль использует psycopg, pgvector, pypdf и python-docx; dev-зависимости — pytest и ruff. LangChain, LangGraph и FastAPI здесь пока не подключены.', 'psycopg[binary] · pgvector\npypdf · python-docx\nДополнительно для разработки: pytest · ruff'],
  ['backend/', 'Dockerfile.rag', 'Контейнер CLI', 'Образ для запуска RAG-инструментов через Docker Compose. Содержит Python-модуль и его зависимости; нормативные документы подключаются отдельным volume.', 'docker compose run --rm rag <команда>'],
  ['', 'docker-compose.yaml', 'Локальная инфраструктура', 'db использует pgvector/pgvector:pg16; ollama включена в профиль local, rag — в tools. CLI зависит от готовности БД. Постоянные volumes хранят БД и модели, порты БД и Ollama привязаны к localhost.', 'db       PostgreSQL + pgvector\nollama   локальная модель\nrag      CLI по запросу'],
  ['', 'data/regulations/', 'Корпус документов', 'Каталог исходных документов, монтируемый в /documents только для чтения. В репозитории есть .gitkeep, реальные нормативные документы и eval-разметка пока отсутствуют. Содержимое каталога исключено из Git.', 'Документы: .txt / .md / .pdf / .docx\nРазметка оценки: .jsonl', null],
  ['', 'frontend/', 'Будущий чат', 'В каталоге есть Dockerfile-заготовка. Реализованного интерфейса чата нет. Сессия после обновления страницы и очередь сообщений относятся к целевой архитектуре.', 'Статус: план\nКонтракты /api/v1/invoke и /api/v1/get не определены.', null],
  ['docs/', 'RAG.md', 'Руководство по модулю', 'Основная документация запуска, настроек, Python-интерфейса, обновления документов и оценки. Исторические спецификации и планы находятся в docs/superpowers; фактическое поведение определяется кодом.', 'Запуск · настройки · интеграция · eval · проверки'],
  ['', 'README.md', 'Постановка проекта', 'Описывает назначение агента, принятые решения, целевую архитектуру и открытые вопросы. Неопределённые контракты и сценарии не следует считать реализованными требованиями.', 'Поддержка кредитования малого и микробизнеса\nСценарии, очередь, передача оператору: уточняются']
];
const fileButtons = document.querySelector('#file-buttons');
function selectFile(index) {
  document.querySelectorAll('.file-button').forEach((button, i) => button.setAttribute('aria-pressed', String(i === index)));
  const [directory, name, title, description, signature, override] = files[index];
  const detail = document.querySelector('#file-detail'); detail.replaceChildren();
  const path = document.createElement('code'); path.textContent = directory + name;
  const heading = document.createElement('h3'); heading.textContent = title;
  const paragraph = document.createElement('p'); paragraph.textContent = description;
  const pre = document.createElement('pre'); pre.textContent = signature;
  detail.append(path, heading, paragraph, pre);
  if (override !== null) {
    const link = document.createElement('a'); link.href = `sources/${override || directory + name}.txt`; link.textContent = override ? 'Открыть интеграционные тесты' : 'Открыть снимок исходного файла'; link.target = '_blank'; link.rel = 'noopener'; detail.append(link);
  }
}
let previousDirectory;
files.forEach(([directory, name], index) => {
  if (directory !== previousDirectory) {
    const group = document.createElement('div'); group.className = 'file-group'; group.textContent = directory || 'корень проекта/'; fileButtons.append(group); previousDirectory = directory;
  }
  const button = document.createElement('button'); button.type = 'button'; button.className = 'file-button'; button.textContent = name; button.addEventListener('click', () => selectFile(index)); fileButtons.append(button);
});
selectFile(0);

const providers = {
  ollama: {
    description: 'Режим по умолчанию. Эмбеддинги вычисляются локальной Ollama; первое скачивание bge-m3 требует интернета и места на диске. Скопируйте .env.example в .env и оставьте RAG_EMBEDDING_PROVIDER=ollama.',
    code: 'docker compose up -d db ollama\ndocker compose exec ollama ollama pull bge-m3\ndocker compose run --rm rag init-db'
  },
  api: {
    description: 'Скопируйте .env.example в .env и задайте параметры ниже для своего совместимого провайдера. URL и ключ — заменяемые значения. Ollama не требуется. init-db создаёт схему, но не проверяет API-ключ: запрос к провайдеру произойдёт при загрузке или поиске.',
    code: '# В файле .env:\nRAG_EMBEDDING_PROVIDER=api\nRAG_EMBEDDING_API_BASE_URL=https://YOUR_PROVIDER/compatible-mode/v1\nRAG_EMBEDDING_API_KEY=YOUR_API_KEY\nRAG_EMBEDDING_MODEL=YOUR_EMBEDDING_MODEL\nRAG_EMBEDDING_DIMENSIONS=1024\nRAG_EMBEDDING_BATCH_SIZE=10\n\n# Затем в терминале:\ndocker compose up -d db\ndocker compose run --rm rag init-db'
  }
};
function selectProvider(name) {
  document.querySelectorAll('[data-provider]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.provider === name)));
  document.querySelector('#provider-description').textContent = providers[name].description;
  document.querySelector('#run-code').textContent = providers[name].code;
}
document.querySelectorAll('[data-provider]').forEach(button => button.addEventListener('click', () => selectProvider(button.dataset.provider)));
selectProvider('ollama');
let toastTimer;
document.querySelectorAll('[data-copy]').forEach(button => button.addEventListener('click', async () => {
  const toast = document.querySelector('#copy-status');
  try {
    await navigator.clipboard.writeText(document.getElementById(button.dataset.copy).textContent);
    toast.textContent = 'Код скопирован';
  } catch {
    const range = document.createRange(); range.selectNodeContents(document.getElementById(button.dataset.copy));
    const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
    toast.textContent = 'Код выделен. Нажмите Ctrl+C или ⌘C.';
  }
  clearTimeout(toastTimer); toast.classList.add('visible'); toastTimer = setTimeout(() => toast.classList.remove('visible'), 4000);
}));
if ('IntersectionObserver' in window) {
  const links = [...document.querySelectorAll('.sidebar nav a')];
  const observer = new IntersectionObserver(entries => {
    for (const entry of entries) if (entry.isIntersecting) {
      links.forEach(link => { const active = link.hash === `#${entry.target.id}`; link.classList.toggle('active', active); if (active) link.setAttribute('aria-current', 'location'); else link.removeAttribute('aria-current'); });
    }
  }, {rootMargin: '-8% 0px -65% 0px'});
  document.querySelectorAll('main section[id]').forEach(section => observer.observe(section));
}

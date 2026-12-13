# Архитектура и реализация зоны ответственности П. А. Юшковой

Документ описывает фактическую реализацию направления «Архитектура решения, API и приложения `users`, `models`, `validation`, `integration`, `catalog`, развёртывание и DevOps» по исходному коду репозитория.

> В исходниках приложение моделей называется `models_app`, интеграционное приложение — `integrations`. Названия `models`, `integration` и `api` в описании роли обозначают функциональные области: отдельного Django-приложения `api` в проекте нет.

## 1. Назначение и общий контур

Система состоит из React-клиента, Django REST API, PostgreSQL, Redis/RQ и файлового хранилища. Браузерные клиенты входят через Django-сессию. Внешние инженерные системы используют отдельную аутентификацию API-ключом и ограничиваются назначенными scopes.

```text
Браузер
  React/Vite
    ├── регистрация, вход, профиль
    ├── загрузка модели и пользовательские действия
    └── fetch с cookie сессии и CSRF-токеном
          │
          ▼
    Nginx (в Docker)
          ├── /api/*, /admin/*, /health → Django REST API
          └── остальные URL → React-приложение
                    │
                    ▼
              Django / DRF
                ├── users: аккаунты, сессии, роли
                ├── models_app: файлы, версии, результаты проверки
                ├── validation: геометрия и правила STL/OBJ/3MF
                ├── integrations: API-ключи, инженерный API, экспорты
                └── catalog: технологии, материалы, оборудование, совместимость
                    │
                    ├── PostgreSQL: пользователи, заказы, версии, события
                    ├── Redis + django-rq: фоновые задачи
                    └── Django Storage: локальный диск либо S3/MinIO
```

В Django маршруты модулей подключены в [config/urls.py](../backend/config/urls.py). Настройки аутентификации, Redis, RQ и S3 находятся в [config/settings.py](../backend/config/settings.py).

Важное различие: **API — это граница общения между клиентом и сервером, а не отдельная папка `backend/api`**. В браузере есть общий HTTP-клиент, а на сервере Django REST Framework предоставляет URL-маршруты и обработчики внутри профильных приложений.

## 1.1 Точка входа frontend и связь с backend

Здесь важно различать **точку входа приложения** и **точку входа HTTP-запроса**:

- точка входа React запускает браузерное приложение;
- точка входа Django принимает и маршрутизирует HTTP-запросы;
- API-клиент связывает страницы React с URL backend.

### Запуск React-приложения

Файл [frontend/src/main.tsx](../frontend/src/main.tsx) — начальная точка SPA в браузере. Он:

1. Находит HTML-элемент `#root` и создаёт React root.
2. Подключает `BrowserRouter`, чтобы маршруты страниц работали через URL браузера без полной перезагрузки документа.
3. Оборачивает приложение в `ThemeProvider` и `AuthProvider`.
4. Рендерит `App`, где описаны страницы и клиентские проверки доступа.

`AuthProvider` при старте сначала получает CSRF-cookie, затем вызывает `GET /api/auth/me`. Пока ответ не получен, состояние авторизации остаётся `loading`; после ответа интерфейс либо знает текущего пользователя, либо считает его неавторизованным. Этот порядок реализован в [AuthContext.tsx](../frontend/src/auth/AuthContext.tsx).

В [frontend/src/App.tsx](../frontend/src/App.tsx) задаются маршруты. `Guard` показывает spinner во время загрузки профиля, переводит анонимного пользователя на `/login` и скрывает клиентские/менеджерские страницы от неподходящей роли. Это защита навигации и UX, **не замена backend-проверкам**: пользователь может отправить HTTP-запрос самостоятельно, поэтому сервер обязан повторно проверить сессию, роль и владение объектом.

### Frontend API-клиент

Общий транспортный слой находится в [frontend/src/api/client.ts](../frontend/src/api/client.ts). Страницы вызывают функцию `api<T>(path, options)`, а не собирают `fetch` каждый раз вручную.

1. **Базовый адрес.** `API_BASE` берётся из `VITE_API_URL`; если переменная не задана — используется `/api`. Страница вызывает, например, `api('/auth/me')`, а клиент превращает это в `/api/auth/me`.
2. **Query-параметры.** Опция `params` сериализуется через `URLSearchParams`, чтобы корректно сформировать поиск, фильтры и пагинацию.
3. **Тело запроса.** `body` кодируется в JSON с `Content-Type: application/json`. `form` передаётся как `FormData` без ручной установки multipart boundary — браузер формирует его сам.
4. **Сессия.** `credentials: 'include'` позволяет браузеру отправить cookie сессии вместе с запросом.
5. **CSRF.** Для методов, отличных от `GET`, клиент читает `csrftoken` из cookie и передаёт `X-CSRFToken`.
6. **Ответ.** Клиент читает тело ответа, пытается разобрать JSON и возвращает его странице. Для неуспешного HTTP-статуса формируется `ApiError` с `message`, `status` и, если есть, серверным `code`. Ошибка сети получает отдельное понятное сообщение.

`api<T>` использует TypeScript-тип `T` на стороне редактора/сборки; это **не runtime-валидация** ответа сервера. Проверка входных данных на backend остаётся ответственностью Django REST Framework serializer и бизнес-сервисов.

### Как запрос доходит до Django

В dev-режиме запрос браузера обычно идёт на тот же origin, например `http://localhost:5173/api/orders`. Vite видит префикс `/api` и проксирует запрос в backend. Адрес прокси задаётся `VITE_PROXY_TARGET` в [frontend/vite.config.ts](../frontend/vite.config.ts): локально по умолчанию это `http://localhost:8000`, а в Docker — `http://backend:8000`.

В Docker Compose Nginx также разделяет маршруты: `/api`, `/admin`, `/health` направляются на Django, остальные URL — на frontend; это видно в [nginx/nginx.conf](../nginx/nginx.conf). В production SPA раздаётся Nginx-образом frontend, а API проксируется к backend в [nginx-http.conf.template](../frontend/docker/nginx-http.conf.template). Поэтому в обоих вариантах браузер может вызывать относительный URL `/api/...`; ему не нужно знать внутреннее DNS-имя контейнера `backend`.

Такой proxy-маршрут упрощает работу с cookie и помогает избежать необходимости обращаться к отдельному host/port из браузера. Настройки CORS всё равно существуют для окружений, где frontend и backend размещены на разных origin.

### Точка входа Django и обработка запроса

Для разработки команда `manage.py runserver` поднимает Django. В production Gunicorn импортирует WSGI callable `application` из [backend/config/wsgi.py](../backend/config/wsgi.py). Файл [backend/config/asgi.py](../backend/config/asgi.py) также есть, но текущая production-конфигурация запускает Gunicorn/WSGI, а не ASGI-сервер.

После получения запроса Django проходит такой путь:

1. **Middleware.** В [config/settings.py](../backend/config/settings.py) подключены security, сессии, CSRF, аутентификация Django, `django-axes` и прочая инфраструктура. `SessionMiddleware` и `AuthenticationMiddleware` связывают cookie с объектом `request.user`.
2. **URL dispatcher.** [config/urls.py](../backend/config/urls.py) выбирает дочерний модуль: `auth`, `models`, `validation`, `integration`, `orders` и другие.
3. **DRF authentication и permission.** Для обычных браузерных API настроен `SessionAuthentication`, общий default permission — `IsAuthenticated`. Конкретное view может переопределить эти правила: например, регистрация открыта, а интеграционный API использует собственную API-key authentication.
4. **View.** Представление принимает запрос и вызывает нужный сервис. Входные JSON/multipart данные разбираются соответствующими parser/serializer; view не должно быть единственным местом, где живут сложные бизнес-правила.
5. **Сервис и данные.** Сервис применяет доменные правила, обращается к Django ORM, storage или очереди. Для долгой работы задача может быть передана Redis/RQ.
6. **Ответ.** View/serializer формирует JSON или поток файла. DRF отправляет HTTP-статус и тело ответа обратно через Nginx/Vite клиенту.

Пример: `GET /api/auth/me` сначала проходит сессионную аутентификацию и затем вызывает `ProfileView`; профиль берётся из `request.user`. Для `POST /api/orders` диспетчер попадает в `OrderListCreate.post`, view проверяет, что роль — `CLIENT`, читает multipart-файл, вызывает сервисы заказа и возвращает сериализованные данные. URL подключения заказов находится в [orders/urls.py](../backend/orders/urls.py), view — в [orders/views.py](../backend/orders/views.py).

### Запрос, ответ и ошибка: последовательность

```text
Страница React
  │ api('/orders', { method: 'POST', form: FormData })
  ▼
API-клиент
  │ URL=/api/orders, session cookie, X-CSRFToken
  ▼
Vite proxy (dev) или Nginx (Docker/prod)
  │ передаёт HTTP-запрос в backend
  ▼
Django middleware → URL dispatcher → DRF auth/permissions
  │ выбирает view и проверяет доступ
  ▼
View → serializer/input validation → service → ORM/storage/RQ
  │ возвращает JSON/файл либо ошибку
  ▼
API-клиент разбирает ответ → страница обновляет состояние React
```

Для доменных ошибок используется общий обработчик в [orders/exceptions.py](../backend/orders/exceptions.py): `DomainError` преобразуется в HTTP-ответ с `code` и `detail`. Клиент извлекает эти поля и передаёт понятное сообщение компоненту; страница обычно показывает его через `ErrorBox`. Ошибка бизнес-правила поэтому отличается от сетевого сбоя и от ошибки аутентификации/прав.

### Браузерная сессия и интеграционный API — разные каналы

Браузерный канал использует cookie-сессию и CSRF. Внешняя инженерная система не обязана имитировать браузерный login: она отправляет API-ключ в `X-API-Key`, после чего [ApiKeyAuthentication](../backend/integrations/authentication.py) создаёт `ApiClientPrincipal`, а `HasApiScope` проверяет право на конкретный endpoint. Это отдельная схема, не добавляемая автоматически в общий frontend `api()` клиент.

## 2. Архитектура API проекта

Слово API используется в двух связанных, но разных смыслах:

1. **HTTP API для браузера.** В [frontend/src/api/client.ts](../frontend/src/api/client.ts) находится общий вызов `api(path, options)`. Django REST Framework принимает запросы в представлениях приложений (`views.py`), а URL-маршруты связывают адрес с представлением.
2. **Внутренние интерфейсы Python-приложений.** Например, [models_app/api.py](../backend/models_app/api.py), [validation/api.py](../backend/validation/api.py) и [integrations/api.py](../backend/integrations/api.py) объявляют операции и контракты для вызова из Python-кода. Это не HTTP-адреса. Каталог предоставляет такой слой через [catalog/services.py](../backend/catalog/services.py) и структуры [catalog/dto.py](../backend/catalog/dto.py).

Общий путь HTTP-запроса:

```text
URL → корневой config/urls.py → urls.py приложения → view
    → permission/authentication → serializer → service → ORM/storage/очередь
    → serializer/Response → HTTP-ответ
```

`view` отвечает за HTTP-вход и выбор операции; serializer проверяет и преобразует входные данные или формирует ответ; сервис выполняет бизнес-операцию. Это принятая структура, но она не абсолютно одинаковая во всех старых/простых endpoints: конкретный код приложения остаётся источником истины.

В [config/settings.py](../backend/config/settings.py) заданы общие настройки DRF: по умолчанию сессионная аутентификация, `IsAuthenticated` и постраничная выдача по 50 элементов. Отдельные views могут переопределять их: например, регистрацию открывают для неавторизованных пользователей, а интеграционные views используют API-ключ.

Бизнес-ошибки проходят через [orders/exceptions.py](../backend/orders/exceptions.py): `DomainError` превращается в JSON с `code` и `detail`; стандартные ошибки DRF обрабатываются его общим обработчиком. Для описания HTTP-схемы доступны `GET /api/schema/`, Swagger UI `GET /api/docs/` и Redoc `GET /api/redoc/`.

**Пример маршрута каталога:** `GET /api/catalog/materials/` подключён через корневой router, в `catalog/urls.py` попадает в `MaterialViewSet`, проверяет роль, выбирает публичный или расширенный serializer и возвращает активные материалы. Для внутренних вызовов другого приложения HTTP-запрос не нужен: оно вызывает функции каталожного service layer напрямую.

## 3. Приложение `users`

### Модель и роли

Кастомная модель пользователя основана на `AbstractUser`, но идентификатор — UUID, логином является уникальный нормализованный email, поле `username` удалено. Сохраняются роль (`CLIENT`, `MANAGER`, `ADMIN`, `INTEGRATION`), тип клиента, телефон, компания, согласие на обработку персональных данных и признак старшего менеджера. Код модели и менеджера пользователей — [users/models.py](../backend/users/models.py).

Роли применяются серверными permission-классами. Суперпользователь считается администратором; роли менеджера/администратора имеют отдельные права. Наличие проверки роли в React-маршруте улучшает интерфейс, но само по себе не считается защитой API.

### Регистрация и вход

Маршруты объявлены в [users/auth_urls.py](../backend/users/auth_urls.py), обработчики — в [users/views.py](../backend/users/views.py), проверка входных полей — в [users/serializers.py](../backend/users/serializers.py).

- Регистрация требует согласие на обработку персональных данных, проверяет пароль, нормализует email и создаёт аккаунт клиента.
- Вход создаёт Django-сессию. Middleware сессий и `SessionAuthentication` DRF включены в [config/settings.py](../backend/config/settings.py).
- Для изменяющих запросов браузер получает CSRF-токен. Фронтенд отправляет cookie credentials и CSRF-заголовок из [frontend/src/api/client.ts](../frontend/src/api/client.ts).
- Неудачные попытки входа ограничивает `django-axes`; при достижении лимита API сообщает о временной блокировке.
- Сброс пароля выполняется по одноразовому Django-токену. Письмо отправляется задачей `users.tasks.send_password_reset_email` через [users/tasks.py](../backend/users/tasks.py).

Контракт [users/contracts.py](../backend/users/contracts.py) содержит тип `Principal`. В текущем браузерном потоке используется пользователь Django (`request.user`); для API-ключей интеграций определён отдельный principal в [integrations/contracts.py](../backend/integrations/contracts.py).

При успешном входе Django создаёт сессию, браузер сохраняет cookie и отправляет её со следующими запросами. Интеграционный `ApiClient` не является браузерным пользователем с такой сессией: он аутентифицируется отдельно по API-ключу. В роли пользователя при этом есть значение `INTEGRATION`, но сам API-key flow строится на отдельном principal интеграции.

## 4. Приложение моделей `models_app`

### Сущности и версии

В [models_app/models.py](../backend/models_app/models.py) определены:

- `PrintModel` — владелец, исходное имя, формат, размер, статус проверки, ошибки, метрики геометрии и итог проверки;
- `ModelVersion` — отдельная версия файла с ключом хранилища, номером, признаком текущей версии, габаритами и объёмом;
- `ValidationResultRecord` — результат проверки конкретной версии с вердиктом, замечаниями и признаком необходимости поддержек.

Путь объекта в storage формируется как `models/<случайный UUID>.<расширение>`; исходное имя хранится отдельно. Версии имеют ограничения уникальности, включая не более одной текущей версии на модель/заказ.

### Публичный контракт и загрузка

Типы запросов и результатов описаны в [models_app/contracts.py](../backend/models_app/contracts.py): `ModelUploadCommand`, `ModelUploadOutcome`, `ModelReceipt`, `ModelValidationOutcome`. Сервисная поверхность объявлена протоколом `ModelsPublicAPI` в [models_app/api.py](../backend/models_app/api.py); основные операции — `upload_model`, `upload_model_version`, `revalidate_model`.

При загрузке:

1. Проверяются расширение, фактический размер и возможность прочитать файл. Поддерживаются STL, OBJ, 3MF; максимальный размер — 50 МиБ.
2. Оригинальное имя очищается от директорий и ограничивается длиной поля метаданных.
3. Django Storage сохраняет объект; создаются запись модели и первая версия.
4. Модель получает состояние `validating`, а задача ставится в очередь только после коммита транзакции.
5. Результат проверки записывается в `PrintModel`, `ModelVersion` и `ValidationResultRecord`.

Задача определена в [models_app/tasks.py](../backend/models_app/tasks.py); непосредственное хранение и обработка находятся в [models_app/services.py](../backend/models_app/services.py). Контракт фоновой очереди не возвращает фиктивный успех при проблеме Redis: состояние и сообщение об ошибке сохраняются, а ошибка может быть показана вызывающей стороне.

### Доступ к файлам

REST-маршруты моделей указаны в [models_app/urls.py](../backend/models_app/urls.py), проверка владельца и выдача файла — в [models_app/views.py](../backend/models_app/views.py).

- Список и удаление моделей клиента ограничены `owner=request.user`.
- Скачивание выполняется через проверяемое серверное представление, а не через публичный URL бакета.
- Сотрудники с ролью менеджера/администратора могут просматривать/скачивать модели согласно правилам view.
- Для версий заказа, уже не являющегося черновиком, удаление модели блокируется.
- Успешная ссылка на S3 может быть временной подписанной ссылкой, если настроен публичный endpoint; срок задаётся конфигурацией storage. Иначе используется защищённый backend download endpoint.

### Хранилище

В [config/settings.py](../backend/config/settings.py) `USE_S3_STORAGE` переключает default storage между локальным `FileSystemStorage` и `django-storages` S3. Для MinIO/SILO настраиваются endpoint, bucket и ключи окружения; ACL по умолчанию не задаёт публичный доступ, query-string auth включён. Для production бакет MinIO запускается отдельным Compose-профилем `storage`; локальное media-хранилище остаётся томом контейнера по умолчанию.

## 5. Приложение `validation`

### Контракт и обработка

Публичный вход — `validation.api.validate_file(file, filename, context)` в [validation/api.py](../backend/validation/api.py). Структуры контекста и результата — в [validation/contracts.py](../backend/validation/contracts.py): технология, параметры сборки, материал/цвет/качество, постобработка и доступные габариты принтеров; результат содержит findings, габариты, объём и оценку поддержек.

Основная реализация находится в [validation/services.py](../backend/validation/services.py), геометрия загружается через `trimesh`, численные проверки выполняются с `numpy`. Поддерживаются STL, OBJ и 3MF; у 3MF контролируются структура архива, число файлов, общий распакованный размер, степень сжатия, целостность и единицы измерения.

В коде предусмотрены проверки:

| Код | Смысл |
|---|---|
| `E-01` | Неподдерживаемый формат, несовпадение сигнатуры и расширения или файл больше лимита |
| `E-02` | Пустой, повреждённый или нечитаемый файл/архив, невалидные координаты, неподдерживаемые единицы 3MF |
| `E-03` | Вырожденная модель: нет полигональных граней/тел или положительного объёма |
| `E-04` | Габариты не помещаются в доступную область принтера выбранной технологии |
| `E-05` | Несовместимость технологии, материала, качества, цвета, постобработки или режима сборки |
| `E-06` | Не найден принтер, проходящий жёсткие условия производства |
| `W-01` | Незамкнутая сетка; выполняется попытка заполнения отверстий в памяти |
| `W-02` | Эвристическая оценка минимальной толщины стенки ниже порога технологии |
| `W-03` | Найдены нависания более 45°; могут потребоваться поддержки |
| `W-04` | Несколько несвязанных тел без выбранной сборки |
| `W-05` | Подозрительные единицы по экстремальному габариту (<1 мм или >1000 мм) |

Это автоматизированный предварительный анализ, а не гарантия печатаемости. В частности, толщину оценивают по ограниченной выборке до 2048 граней; проверка габаритов допускает перестановку осей, но не полный поиск произвольного положения; ремонт отверстий выполняется только в памяти и не переписывает оригинальный файл. Эвристика поддержек основана на углах граней относительно платформы.

HTTP endpoints для отдельной загрузки и проверки сохранённой модели находятся в [validation/urls.py](../backend/validation/urls.py) и [validation/views.py](../backend/validation/views.py). Для сценариев заказа модуль `orders` также использует контекстные проверки по параметрам заказа и каталога.

## 6. Приложение `integrations`

### Аутентификация и scopes

Интеграционный API не использует клиентскую Django-сессию. Для него применяется API-ключ в `X-API-Key` (также поддерживается схема `Api-Key`). Генерация, хранение и область прав ключа описаны в [integrations/models.py](../backend/integrations/models.py), проверка — в [integrations/authentication.py](../backend/integrations/authentication.py).

Сохраняется SHA-256-хеш, а не исходный ключ; исходное значение показывается при выдаче/ротации только один раз. Ключ можно отключить/отозвать, фиксируется последнее использование. Доступ ограничивают scopes:

- `engineering:read` — чтение инженерной очереди и файла модели;
- `engineering:write` — обновление статуса/фактических производственных данных;
- `export:read` — экспорт данных.

Проверка scope выполняется классом `HasApiScope` из [integrations/permissions.py](../backend/integrations/permissions.py).

### API и данные

Контракты команд, ответов и фильтров определены в [integrations/contracts.py](../backend/integrations/contracts.py), интерфейс сервиса — в [integrations/api.py](../backend/integrations/api.py), HTTP-представления — в [integrations/views.py](../backend/integrations/views.py), маршруты — в [integrations/urls.py](../backend/integrations/urls.py).

Инженерный API предоставляет:

- список заказов производственного контура в статусах от `PAID` до `READY`;
- защищённое скачивание файла модели;
- допустимый переход производственного статуса с проверкой FSM;
- запись фактического материала, массы, времени печати, принтера и комментария;
- выгрузки заказов, событий и производственной загрузки в JSON или CSV.

Фактические данные и события интеграционного контура хранятся в `IntegrationOrderFacts` и `IntegrationStatusEvent`. Изменение статуса проходит через `orders.services.transition`, чтобы сохранялись правила FSM и события заказа. CSV-ячейки, начинающиеся с символов формул (`=`, `+`, `-`, `@` и др.), экранируются в `render_csv`.

Управление API-клиентами доступно через Django Admin в [integrations/admin.py](../backend/integrations/admin.py): создание, назначение scopes, ротация и отзыв ключа.

## 7. Приложение `catalog`

### Зачем нужен каталог

`catalog` хранит справочные данные, которыми пользуются оформление заказа, оценка совместимости и производственные модули. В [catalog/models.py](../backend/catalog/models.py) описаны технологии печати, профили качества, материалы и их цвета, постобработка, способы доставки и пункты выдачи, цеха, принтеры, версии тарифных параметров и журнал аудита.

Каталог отделяет **редко меняющиеся настройки предметной области** от алгоритмов и UI. Например, допустимые технологии и цвета материала задаются справочными связями в БД, а решение о допустимости конкретного набора параметров принимает правило совместимости.

### Чтение через HTTP API и управление через Admin

Корневой адрес каталога `/api/catalog/` подключён в [config/urls.py](../backend/config/urls.py). В [catalog/urls.py](../backend/catalog/urls.py) router связывает GET endpoints со справочниками:

| Endpoint | Что отдаёт |
|---|---|
| `/api/catalog/technologies/` | Технологии печати |
| `/api/catalog/quality-profiles/` | Профили качества |
| `/api/catalog/materials/` | Материалы и доступные для них технологии/цвета |
| `/api/catalog/colors/` | Цвета |
| `/api/catalog/post-processing/` | Варианты постобработки |
| `/api/catalog/delivery-methods/` | Способы получения заказа |
| `/api/catalog/pickup-points/` | Пункты выдачи |
| `/api/catalog/compatibility/` | Матрица связей/ограничений для интерфейса |

Эти API-представления только для чтения: используются `ReadOnlyModelViewSet` и read-only serializers. Клиенту доступны активные справочные записи. Список `IsAnyRole` допускает клиентскую, менеджерскую и административную роли; пользователь без входа не получает этот API. Для клиента serializers скрывают внутренние тарифные коэффициенты и себестоимостные поля, а менеджер и администратор получают расширенные поля там, где предусмотрен detail serializer.

Справочники и производственные настройки меняются через Django Admin, а не через публичные POST/PATCH endpoints каталога. Административные изменения записываются с состояниями «до» и «после» в `AuditLog`; записи аудита нельзя редактировать или удалять. Неактивные записи можно скрыть из выбора, сохраняя историю ссылок. Ограничения БД и `PROTECT` не позволяют удалить некоторые записи, на которые уже ссылаются другие сущности.

Отдельные endpoints оборудования подключены из [catalog/equipment_urls.py](../backend/catalog/equipment_urls.py) непосредственно под `/api/`: `/api/workshops/` и `/api/printers/`. Их чтение ограничено ролями менеджера и администратора.

### Проверка совместимости и тарифы

Правила в [catalog/rules.py](../backend/catalog/rules.py) — чистая функция без запросов к БД. Она проверяет соответствие материала технологии, профиля качества технологии, цвета материалу, ограничения постобработки, условие «сборка — только для многотельной 3MF-модели» и наличие активного пункта выдачи при самовывозе. Результат — список структур `CompatibilityIssue`; пустой список означает, что сочетание допустимо.

[catalog/services.py](../backend/catalog/services.py) служит границей между Django ORM и остальным кодом: извлекает из БД данные и отдаёт их как простые структуры из `catalog/dto.py` (например, `MaterialSpec`, `PrinterSpec`, `PostProcessingRule`). Там же `build_compatibility_matrix()` готовит для UI список доступных связей. Правило можно проверять отдельно от БД — поэтому для него есть узкие тесты в [catalog/test_rules.py](../backend/catalog/test_rules.py).

Матрица помогает интерфейсу показывать допустимые варианты, но сама по себе не заменяет серверную проверку при создании/изменении заказа. Принимающая серверная операция должна проверять выбранные параметры снова, потому что клиентское состояние можно изменить.

`TariffVersion` хранит параметры расчётов как версионируемый JSON-набор: включённой может быть только одна версия. Функция `get_tariff_params()` берёт значения по умолчанию и накладывает активную версию. Администратор создаёт новую версию тарифов через Admin; это позволяет менять настройки расчёта без изменения исходного кода.

## 8. Взаимодействие приложений и текущие границы

```text
users ── Django user/session ──► DRF permissions
models_app ── ValidationContext ──► validation.api.validate_file
models_app ── FileField/storage ──► local disk или S3
integrations ── API key + scope ──► engineering operations
integrations ── transition() ──► orders FSM + OrderEvent
catalog ── services.py / DTO ──► проверка совместимости, pricing, scheduling
frontend ── HTTP API ──► Django URL dispatcher → app views
```

Публичные интерфейсы и dataclass-контракты дают понятные точки вызова, но в исходниках есть ещё не полностью развязанные участки:

1. `models_app.services` вызывает `validation.api.validate_file` для сохранённой модели, но для немедленного анализа геометрии также импортирует `validation.services.analyze_mesh_bytes`.
2. `integrations.services` напрямую использует ORM-модели `Order`, `ModelVersion`, `Quote` и `Assignment`; публичный `IntegrationPublicAPI` описан, но внутренняя реализация интеграции пока зависит от моделей нескольких модулей.
3. В `users/contracts.py` определён `Principal`, но браузерная сессионная аутентификация использует объект пользователя Django; интеграции формируют собственный `ApiClientPrincipal`.
4. Каталожные `services.py` и DTO дают более узкую границу для ряда потребителей, однако HTTP serializer/view каталога — отдельный адаптер для браузерного API.

Эти пункты описывают текущее устройство и важны при развитии архитектуры: контрактные интерфейсы уже есть, но не все межмодульные зависимости переведены на них.

## 9. Развёртывание и DevOps

### Локальная разработка

В [docker-compose.yml](../docker-compose.yml) определены PostgreSQL, Redis, MinIO/SILO, Mailpit, Django backend, RQ worker, worker уведомлений, Vite frontend и Nginx. Backend в dev запускается через Django `runserver`; отдельный `worker` запускает `python manage.py rqworker default`. Nginx направляет `/api`, `/admin`, `/health` в backend, остальные пути — в frontend; конфигурация — [nginx/nginx.conf](../nginx/nginx.conf).

Пример переменных среды расположен в [.env.example](../.env.example). Он настроен для локального MinIO и `USE_S3_STORAGE=True`; фактическое использование S3 определяется именно Django-настройкой, а не наличием контейнера MinIO само по себе.

```powershell
Copy-Item .env.example .env
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f backend worker
```

### Production

В [docker-compose.prod.yml](../docker-compose.prod.yml) используются PostgreSQL, Redis с persistent volume, backend на Gunicorn, RQ worker, worker уведомлений и web-образ (собранная SPA + Nginx). MinIO объявлен в профиле `storage`, поэтому в обычном production compose он не запускается автоматически; для него нужны включённый профиль и соответствующие S3-переменные.

Backend собирается многостадийным [Dockerfile](../backend/Dockerfile): `prod` использует Gunicorn, `dev` — `runserver`. Стартовый [entrypoint.sh](../backend/docker/entrypoint.sh) выполняет миграции, сбор статики и по настройке начальные данные/создание администратора. Frontend собирается в Node и отдаётся Nginx из [frontend/Dockerfile](../frontend/Dockerfile). Файлы production-настроек описаны в [.env.prod.example](../.env.prod.example); секреты нужно задавать вне репозитория.

```powershell
Copy-Item .env.prod.example .env.prod
# Заполнить .env.prod реальными секретами и параметрами окружения
docker compose --env-file .env.prod -f docker-compose.prod.yml config
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d --build
docker compose --env-file .env.prod -f docker-compose.prod.yml ps
```

Если включается S3/MinIO в production, включить профиль `storage` при запуске и выставить `USE_S3_STORAGE=true`, endpoint, bucket и учётные данные. Для начальной локальной настройки бакета имеется [scripts/init_s3.py](../scripts/init_s3.py).

Пример запуска с этим профилем:

```powershell
docker compose --profile storage --env-file .env.prod -f docker-compose.prod.yml up -d --build
```

### Health checks и CI/CD

`GET /health` проверяет доступность БД и Redis и используется Compose как healthcheck; реализация — [config/health.py](../backend/config/health.py).

- [CI workflow](../.github/workflows/ci.yml) устанавливает backend/frontend зависимости, запускает flake8, pytest, frontend tests/build, проверку миграций, OpenAPI и production-конфигурации Compose, а также собирает release Docker targets.
- [Release workflow](../.github/workflows/release.yml) запускается по тегам `v*.*.*`, собирает и публикует образы в GHCR и может выполнять деплой по SSH, если включена переменная `DEPLOY_ENABLED`.
- Основные runtime-зависимости Python (Django, DRF, django-rq, django-storages, boto3, numpy, trimesh, Gunicorn) перечислены в [backend/requirements.txt](../backend/requirements.txt); инструменты тестирования — в [backend/requirements-dev.txt](../backend/requirements-dev.txt).

## 10. Проверки реализации

Для локальной проверки backend из каталога `backend`:

```powershell
..\.venv\Scripts\python.exe manage.py check
..\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
..\.venv\Scripts\python.exe -m pytest users/tests.py models_app/tests.py validation/tests.py integrations/tests.py catalog/tests.py catalog/test_rules.py
```

Покрытие тестами:

- [users/tests.py](../backend/users/tests.py): регистрация и согласие, сессия/CSRF/logout, блокировка входа, сброс пароля, права администратора;
- [models_app/tests.py](../backend/models_app/tests.py): загрузка, версии, приватное скачивание, очередь валидации, ошибки Redis/storage;
- [validation/tests.py](../backend/validation/tests.py): STL/OBJ/3MF, единицы 3MF, ошибки и предупреждения геометрии, совместимость и benchmark-примеры;
- [integrations/tests.py](../backend/integrations/tests.py): хеширование/ротация/отзыв ключей, scopes, инженерные статусы, скачивание модели, экспорты.
- [catalog/tests.py](../backend/catalog/tests.py) и [catalog/test_rules.py](../backend/catalog/test_rules.py): доступ и видимость полей по ролям, read-only API, аудит, ограничения справочников и правила совместимости.

Проверка конфигурации и состояния dev Compose:

```powershell
docker compose config
docker compose ps
docker compose exec backend python manage.py check
docker compose exec backend python manage.py showmigrations
```

## 11. Уточнение по существующей документации

Некоторые старые описания в репозитории могут не совпадать с текущими исходниками. Например, [PROJECT_ANALYSIS.md](../PROJECT_ANALYSIS.md) утверждает, что используется JWT и описывает старую структуру frontend, тогда как текущий backend настроен на `SessionAuthentication`, а Compose собирает приложение из каталога `frontend`. При расхождении приоритет следует отдавать настройкам, исходникам и Compose-конфигурации, а не устаревшему тексту.

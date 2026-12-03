# Инструкция по запуску и проверке «3DPrint» для тестировщика

Руководство описывает оба способа запуска системы (через Docker Compose и локально без Docker), подготовку тестовых данных, запуск автотестов и основные сценарии приёмки.

---

## 1. Запуск через Docker Compose (основной способ)

### Предварительные требования
- Docker Desktop / Docker Engine с `docker compose`

### Шаги запуска
1. Создайте `.env` из шаблона (если ещё не создан):
   ```powershell
   copy .env.example .env
   ```
2. Поднимите все сервисы:
   ```powershell
   docker compose up -d --build
   ```
3. Примените миграции, загрузите справочники и создайте администратора:
   ```powershell
   docker compose exec backend python manage.py migrate
   docker compose exec backend python manage.py loaddata initial_catalog
   docker compose exec backend python manage.py createsuperuser
   ```

### Доступные адреса (Docker)
| Сервис | URL | Назначение |
|---|---|---|
| Единая точка входа (Nginx) | http://localhost | Проксирование Frontend + API + Admin + `/health` |
| Клиентский портал / АРМ (Vite) | http://localhost:5173 | React SPA |
| Backend API | http://localhost:8000 | Django REST Framework |
| Swagger UI (OpenAPI 3) | http://localhost:8000/api/docs | Интерактивная документация API |
| ReDoc | http://localhost:8000/api/redoc | Документация API |
| Django Admin | http://localhost:8000/admin/ | Справочники, тарифы, пользователи, `ApiClient` |
| Health-check | http://localhost:8000/health | Проверка БД и Redis |
| Mailpit (тестовая почта) | http://localhost:8025 | Перехват писем (сброс пароля, уведомления) |
| MinIO / Silo (S3-хранилище) | http://localhost:9001 | Консоль хранилища 3D-моделей |

---

## 2. Локальный запуск без Docker (SQLite)

Подходит для быстрой проверки backend API, админки и автотестов без PostgreSQL, Redis и MinIO.

### Предварительные требования
- Python 3.12+
- Node.js 20+ / 22+ (только если нужно запускать `frontend/`)

### Запуск Backend (PowerShell)
```powershell
cd C:\Users\user\Desktop\3DPrint
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
pip install pytest pytest-django flake8

$env:USE_SQLITE = "True"
$env:DEBUG = "True"
$env:SECRET_KEY = "local-dev-secret-key-for-testing"
$env:SYNC_VALIDATION_FALLBACK = "True"

cd backend
python manage.py migrate
python manage.py loaddata initial_catalog
python manage.py runserver 127.0.0.1:8000
```

> **Примечание:** при `SYNC_VALIDATION_FALLBACK=True` и `DEBUG=True` проверка 3D-моделей через `trimesh` выполняется синхронно, даже если Redis не запущен. Письма восстановления пароля и уведомлений при отсутствии `EMAIL_HOST` выводятся в консоль сервера.

### Запуск Frontend (в отдельном терминале, при наличии Node.js)
```powershell
cd C:\Users\user\Desktop\3DPrint\frontend
npm ci
npm run dev
```

---

## 3. Подготовка тестовых пользователей и API-ключа

### Создание пользователей разных ролей (`CLIENT`, `MANAGER`, `ADMIN`)
```powershell
cd backend
python manage.py shell -c "
from users.models import User
User.objects.create_user(email='client@test.local', password='Strong-pass-123', role='CLIENT', first_name='Иван', last_name='Клиентов')
User.objects.create_user(email='manager@test.local', password='Strong-pass-123', role='MANAGER', first_name='Мария', last_name='Менеджер')
User.objects.create_superuser(email='admin@test.local', password='Admin3DPrint2026!')
"
```

### Выпуск API-ключа для интеграционного API (`/api/integration/*`)
Через Django Admin (`http://127.0.0.1:8000/admin/integrations/apiclient/`) создайте клиента и выберите scopes (`engineering:read`, `engineering:write`, `export:read`) — сырой ключ отобразится **один раз** в сообщении сверху.

Либо через CLI:
```powershell
python manage.py shell -c "
from integrations.api import issue_api_client
from integrations.contracts import ALL_SCOPES
issued = issue_api_client('QA Integration Client', ALL_SCOPES)
print('API KEY:', issued.raw_api_key)
"
```

---

## 4. Запуск автотестов и проверок

Из папки `backend/` (с `USE_SQLITE=True`, `DEBUG=True`, `SECRET_KEY=test-secret`):
```powershell
# Полный набор тестов (все модули + 30 эталонных заказов Приложения 7)
pytest -v

# Только эталонные проверки и геометрия 3D-моделей (T-01..T-24, P-01..P-06)
pytest validation/tests.py -v

# Только аутентификация, блокировка django-axes, /health, OpenAPI
pytest users/tests.py -v

# Только версионирование моделей и validation_result
pytest models_app/tests.py -v

# Только интеграционный API (F-INT-01, F-INT-02)
pytest integrations/tests.py -v

# Проверка миграций, конфигурации и линтер
python manage.py check
python manage.py makemigrations --check --dry-run
flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics
```

---

## 5. Чек-лист ручной проверки в Swagger UI / браузере

1. **Доступность и документация:**
   - `GET /health` возвращает `200 OK` (`{"status": "ok", "db": "ok", ...}`).
   - `GET /api/docs` открывает Swagger UI со всеми эндпоинтами.
2. **Регистрация, вход и безопасность (`users`, `S-SEC-12`):**
   - `POST /api/auth/register` без `consent: true` отклоняется (`400`), с `consent: true` создаёт клиента.
   - После **5 неудачных попыток** `POST /api/auth/login` следующая попытка блокируется (`429 ACCOUNT_LOCKED`).
   - `POST /api/auth/password-reset` отправляет письмо со ссылкой `http://localhost:5173/reset-password/<uid>/<token>` (в консоль или Mailpit `:8025`).
3. **Модели и валидация (`models_app`, `validation`):**
   - `POST /api/models/` принимает `.stl`, `.obj`, `.3mf` до 50 МБ; отклоняет `.step` (`E-01`) и битые/пустые файлы (`E-02`).
   - `POST /api/models/<id>/versions/` создаёт новую версию (`is_current=True`, у старой `is_current=False`), обе версии скачиваются через `/api/models/<id>/versions/<v>/file/`.
4. **Интеграционный API (`F-INT-01`, `F-INT-02`):**
   - Без заголовка `X-API-Key` возвращается `401`; с недостаточным scope — `403`.
   - `GET /api/integration/orders` возвращает только заказы в статусах `PAID…READY`.
   - `POST /api/integration/orders/<id>/status` разрешает переходы `DISTRIBUTED → PRINTING → POST_PROCESSING / READY` (по таблице 17) и сохраняет фактические расход материала и время печати.
   - `GET /api/integration/export/orders?format=csv` (и `events`, `load`) выгружает CSV с экранированием формул (`=`, `+`, `-`, `@`).
5. **Разграничение прав в Admin (`F-MGR-11`):**
   - Под `MANAGER` вход в `/admin/` запрещён (`403` / отказ доступа), под `ADMIN` открывается; удаление пользователей в админке отключено (используется блокировка `block_users`).

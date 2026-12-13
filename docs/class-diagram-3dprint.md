# Диаграмма классов проекта 3DPrint

Диаграмма показывает выбранные части проекта: пользователей, 3D-модели, проверку файлов, интеграции, каталог и API.

## Как читать

- `<<model>>` — Django-модель, запись которой хранится в базе данных.
- `<<dataclass>>` — структура данных Python, обычно передаваемая между модулями.
- `<<module>>` — файл или группа функций. Это **не отдельный класс Python**.
- `Order` и `AbstractUser` показаны как внешние для этой диаграммы классы, чтобы было видно связи с ними.
- Числа у связей показывают количество объектов: `1`, `0..1` — ноль или один, `0..*` — любое количество.

## 1. Данные и связи между классами

```mermaid
classDiagram
direction LR

class AbstractUser {
  <<external>>
}
class BaseModel {
  <<abstract>>
  +id: UUID
  +created_at: datetime
  +updated_at: datetime
}
class User {
  <<model>>
  +email: unique
  +role: CLIENT, MANAGER, ADMIN, INTEGRATION
  +phone: string
  +client_type: string
}
AbstractUser <|-- User

class PrintModel {
  <<model>>
  +owner: User
  +original_name: string
  +format: stl, obj, 3mf
  +status: uploaded, validating, validated, rejected
}
class ModelVersion {
  <<model>>
  +version: integer
  +file_name: string
  +is_current: boolean
  +order: optional Order
}
class ValidationResultRecord {
  <<model>>
  +verdict: OK, WARNING, ERROR
  +issues: JSON
}
BaseModel <|-- PrintModel
BaseModel <|-- ModelVersion
BaseModel <|-- ValidationResultRecord
User "1" --> "0..*" PrintModel : владелец
PrintModel "1" --> "0..*" ModelVersion : версии файла
ModelVersion "1" --> "0..*" ValidationResultRecord : результаты проверки

class Order {
  <<external>>
}
Order "0..1" <-- "0..*" ModelVersion : привязка версии к заказу

class ValidationContext {
  <<dataclass>>
  +technology: optional string
  +assembly_selected: boolean
  +material: optional string
  +color: optional string
}
class ValidationFinding {
  <<dataclass>>
  +code: optional string
  +severity: error, warning
  +message: string
}
class ValidationResult {
  <<dataclass>>
  +valid: boolean
  +dimensions_mm: optional tuple
  +needs_support: boolean
  +volume_cm3: optional number
}
ValidationResult "1" --> "0..*" ValidationFinding : findings

class ApiClient {
  <<model>>
  +name: string
  +api_key_hash: string
  +scopes: JSON
  +is_active: boolean
}
class ApiClientPrincipal {
  <<dataclass>>
  +client_id: UUID
  +name: string
  +scopes: frozenset
}
class IntegrationOrderFacts {
  <<model>>
  +actual_material_name: string
  +actual_material_g: decimal
  +actual_print_hours: decimal
  +printer_name: string
}
class IntegrationStatusEvent {
  <<model>>
  +event_type: string
  +from_status: string
  +to_status: string
}
BaseModel <|-- ApiClient
BaseModel <|-- IntegrationOrderFacts
BaseModel <|-- IntegrationStatusEvent
Order "1" <-- "0..1" IntegrationOrderFacts : фактические данные
Order "1" <-- "0..*" IntegrationStatusEvent : история событий
ApiClient "0..1" <-- "0..*" IntegrationOrderFacts : кто обновил
ApiClient "0..1" <-- "0..*" IntegrationStatusEvent : кто выполнил действие

class CatalogModel {
  <<abstract>>
  +is_active: boolean
}
class Workshop {
  <<model>>
  +name: string
  +is_main: boolean
}
class Technology {
  <<model>>
  +code: string
  +name: string
}
class QualityProfile {
  <<model>>
  +name: string
  +layer_height_mm: number
}
class Material {
  <<model>>
  +name: string
  +density: number
  +price_per_gram: decimal
}
class Color {
  <<model>>
  +name: string
  +is_transparent: boolean
}
class PostProcessing {
  <<model>>
  +code: string
  +name: string
}
class DeliveryMethod {
  <<model>>
  +type: PICKUP, COURIER
}
class PickupPoint {
  <<model>>
  +name: string
  +address: string
}
class Printer {
  <<model>>
  +name: string
  +status: ACTIVE, MAINTENANCE, RETIRED
  +max_x: integer
  +max_y: integer
  +max_z: integer
}
class TariffVersion {
  <<model>>
  +params: JSON
  +is_active: boolean
}
class AuditLog {
  <<model>>
  +entity_type: string
  +entity_id: UUID
  +action: CREATE, UPDATE, DELETE
  +before: JSON
  +after: JSON
}

BaseModel <|-- CatalogModel
CatalogModel <|-- Workshop
CatalogModel <|-- Technology
CatalogModel <|-- QualityProfile
CatalogModel <|-- Material
CatalogModel <|-- Color
CatalogModel <|-- PostProcessing
CatalogModel <|-- DeliveryMethod
CatalogModel <|-- PickupPoint
BaseModel <|-- Printer
BaseModel <|-- TariffVersion
BaseModel <|-- AuditLog

Technology "1" --> "0..*" QualityProfile : профили качества
Technology "0..*" -- "0..*" Material : допустимые технологии
Material "0..*" -- "0..*" Color : доступные цвета
PostProcessing "0..*" -- "0..*" Technology : несовместимые технологии
DeliveryMethod "1" --> "0..*" PickupPoint : пункты выдачи
Workshop "1" <-- "0..*" Printer : размещение
Technology "1" <-- "0..*" Printer : технология печати
Material "0..*" -- "0..*" Printer : поддерживаемые материалы
User "0..1" <-- "0..*" TariffVersion : кто создал
User "0..1" <-- "0..*" AuditLog : кто изменил
```

### Что здесь важно

- У пользователя может быть несколько загруженных моделей. У модели хранятся версии файла, а у версии — результаты проверок.
- `ValidationResult` — результат вычисления в Python; `ValidationResultRecord` — запись результата, сохранённая в базе.
- Модель может относиться к заказу. Заказ показан как внешний класс, потому что его обработка находится в отдельном приложении `orders`.
- У `ApiClient` хранится хеш ключа, а не его исходное значение. `ApiClientPrincipal` — объект, который создаётся после проверки ключа на время обработки запроса.
- Каталожные сущности наследуют общий `CatalogModel` с признаком активности. Принтеры, тарифы и аудит используют базовую модель `BaseModel`.
- Связи материала с технологией и цветом, принтера с материалами, а также постобработки с несовместимыми технологиями — связи «многие ко многим».

## 2. Слой API: как запрос связан с кодом

На этой диаграмме реальные файлы и группы функций помечены `<<module>>`. Например, `FrontendApiClient` — это файл с функцией `api()`, а не объявленный в коде класс.

```mermaid
classDiagram
direction LR

class FrontendApiClient {
  <<module>>
  +api(path, options)
  +ensureCsrf()
}
class DjangoRootUrls {
  <<module>>
}
class UsersUrls {
  <<module>>
}
class ModelsUrls {
  <<module>>
}
class ValidationUrls {
  <<module>>
}
class IntegrationsUrls {
  <<module>>
}
class CatalogUrls {
  <<module>>
}
class EquipmentUrls {
  <<module>>
}

class UsersViews {
  <<module>>
}
class ModelsViews {
  <<module>>
}
class ValidationViews {
  <<module>>
}
class IntegrationsViews {
  <<module>>
}
class CatalogViews {
  <<module>>
}
class UsersSerializers {
  <<module>>
  +validate_input()
  +prepare_response()
}
class ModelsSerializers {
  <<module>>
  +validate_file_upload()
  +prepare_model_response()
}
class ValidationSerializers {
  <<module>>
  +validate_request()
}
class IntegrationsSerializers {
  <<module>>
  +validate_status_and_export_filters()
}
class CatalogSerializers {
  <<module>>
  +prepare_catalog_response()
}
class ModelsPublicAPI {
  <<protocol>>
  +upload_model(command)
  +upload_model_version(model_id, command)
  +revalidate_model(model_id, owner_id)
}
class ModelsTasks {
  <<module>>
  +validate_model_task(model_id, owner_id)
}
class ModelsServices {
  <<module>>
  +validate_stored_model(model_id, owner_id)
}
class ValidationPublicAPI {
  <<protocol>>
  +validate_file(file, filename, context)
}
class IntegrationPublicAPI {
  <<protocol>>
  +list_engineering_orders(status_filter)
  +update_engineering_order_status(command)
}
class CatalogServices {
  <<module>>
  +get_material_spec(material_id)
  +get_printer_specs()
  +check_compatibility(...)
}
class ApiKeyAuthentication {
  <<class>>
  +authenticate(request)
}
class HasApiScope {
  <<class>>
  +has_permission(request, view)
}
class ApiClientPrincipal {
  <<dataclass>>
  +client_id
  +scopes
}
class ApiClient {
  <<model>>
  +api_key_hash
  +scopes
}
class ModelUploadCommand {
  <<dataclass>>
  +owner_id
  +filename
  +file
}
class ModelUploadOutcome {
  <<dataclass>>
  +model
  +findings
  +queue_error
}
class DRFSessionAuthentication {
  <<framework>>
}
class ValidationContext {
  <<dataclass>>
}
class ValidationResult {
  <<dataclass>>
}

FrontendApiClient ..> DjangoRootUrls : HTTP-запрос /api/...
DjangoRootUrls --> UsersUrls : подключает auth
DjangoRootUrls --> ModelsUrls : подключает models
DjangoRootUrls --> ValidationUrls : подключает validation
DjangoRootUrls --> IntegrationsUrls : подключает integration
DjangoRootUrls --> CatalogUrls : подключает catalog
DjangoRootUrls --> EquipmentUrls : подключает оборудование

UsersUrls --> UsersViews : URL выбирает view
ModelsUrls --> ModelsViews : URL выбирает view
ValidationUrls --> ValidationViews : URL выбирает view
IntegrationsUrls --> IntegrationsViews : URL выбирает view
CatalogUrls --> CatalogViews : URL выбирает view
EquipmentUrls --> CatalogViews : PrinterViewSet и WorkshopViewSet

UsersViews ..> UsersSerializers : проверяет и выдаёт данные
ModelsViews ..> ModelsSerializers : проверяет и выдаёт данные
ValidationViews ..> ValidationSerializers : проверяет вход
IntegrationsViews ..> IntegrationsSerializers : проверяет вход
CatalogViews ..> CatalogSerializers : формирует ответ

ModelsSerializers ..> ModelsPublicAPI : операции с файлами моделей
ValidationViews ..> ValidationPublicAPI : проверка загруженного файла
ValidationViews ..> ModelsPublicAPI : повторная проверка сохранённой модели
ModelsPublicAPI ..> ModelsTasks : ставит проверку в очередь
ModelsTasks ..> ModelsServices : выполняет фоновую задачу
ModelsServices ..> ValidationPublicAPI : проверяет сохранённый файл
IntegrationsViews ..> IntegrationPublicAPI : инженерные операции
CatalogViews ..> CatalogServices : справочники и совместимость

UsersViews ..> DRFSessionAuthentication : браузерная сессия
ModelsViews ..> DRFSessionAuthentication : браузерная сессия
ValidationViews ..> DRFSessionAuthentication : браузерная сессия
CatalogViews ..> DRFSessionAuthentication : браузерная сессия
IntegrationsViews ..> ApiKeyAuthentication : проверка ключа
IntegrationsViews ..> HasApiScope : проверка разрешённого действия
ApiKeyAuthentication ..> ApiClient : находит хеш ключа
ApiKeyAuthentication ..> ApiClientPrincipal : создаёт principal
HasApiScope ..> ApiClientPrincipal : проверяет scope

ModelsPublicAPI ..> ModelUploadCommand : принимает команду
ModelsPublicAPI ..> ModelUploadOutcome : возвращает результат
ValidationPublicAPI ..> ValidationContext : получает параметры проверки
ValidationPublicAPI ..> ValidationResult : возвращает findings и метрики
```

## Где найти эти элементы в коде

- **React API-клиент:** [frontend/src/api/client.ts](../frontend/src/api/client.ts)
- **Корневые Django URL:** [backend/config/urls.py](../backend/config/urls.py)
- **Пользователи:** [backend/users/models.py](../backend/users/models.py), [backend/users/views.py](../backend/users/views.py)
- **3D-модели:** [backend/models_app/models.py](../backend/models_app/models.py), [backend/models_app/api.py](../backend/models_app/api.py)
- **Проверка файлов:** [backend/validation/contracts.py](../backend/validation/contracts.py), [backend/validation/api.py](../backend/validation/api.py)
- **Интеграции:** [backend/integrations/models.py](../backend/integrations/models.py), [backend/integrations/authentication.py](../backend/integrations/authentication.py), [backend/integrations/permissions.py](../backend/integrations/permissions.py)
- **Каталог:** [backend/catalog/models.py](../backend/catalog/models.py), [backend/catalog/services.py](../backend/catalog/services.py), [backend/catalog/rules.py](../backend/catalog/rules.py)

Чтобы увидеть рисунок в VS Code, откройте этот Markdown-файл и выберите **Open Preview** / **Открыть предварительный просмотр**.

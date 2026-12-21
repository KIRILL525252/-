# ER-диаграмма базы данных

Диаграмма отражает сущности и связи текущей схемы приложения.

```mermaid
erDiagram
    POSITION ||--o{ EMPLOYEE : "должность"
    AUDIT_LOG }o..o| EMPLOYEE : "фиксирует изменения"
    AUDIT_LOG }o..o| SHIFT : "фиксирует изменения"
    AUDIT_LOG }o..o| POSITION : "фиксирует изменения"
    USER ||--o| EMPLOYEE : "связанная учётная запись"
    USER ||--o{ NOTIFICATION : "получает уведомления"
    IMPORT_BATCH {\n        int id PK\n        varchar file_hash UK\n        varchar filename\n        datetime imported_at\n        int record_count\n    }
    POSITION ||--o{ SHIFT : "требуемая должность"
    EMPLOYEE o|--o{ SHIFT : "назначен на"
    EMPLOYEE ||--o{ ABSENCE : "периоды отсутствия"
    EMPLOYEE ||--o{ DAY_OFF : "выходные"
    EMPLOYEE ||--o| WORK_LIMIT : "индивидуальный лимит"

    POSITION {
        int id PK
        varchar title UK
        varchar description
    }
    EMPLOYEE {
        int id PK
        varchar full_name
        varchar email UK
        int position_id FK
        boolean is_active
    }
    SHIFT {
        int id PK
        datetime start_at
        datetime end_at
        int required_position_id FK
        int employee_id FK
        varchar status
    }
    ABSENCE {
        int id PK
        int employee_id FK
        date start_date
        date end_date
        varchar absence_type
    }
    DAY_OFF {
        int id PK
        int employee_id FK
        date day_date
        varchar note
    }
    USER {
        int id PK
        varchar username UK
        varchar password_hash
        varchar full_name
        varchar role
        boolean is_active
        int employee_id FK
        datetime created_at
    }
    NOTIFICATION {
        int id PK
        int user_id FK
        varchar event_type
        varchar title
        varchar message
        boolean is_read
        datetime created_at
    }
    AUDIT_LOG {\n        int id PK\n        datetime occurred_at\n        varchar action\n        varchar object_type\n        int object_id\n        varchar result\n        varchar actor\n        text before_values\n        text after_values\n    }\n    WORK_LIMIT {
        int id PK
        int employee_id FK "NULL means global default"
        float max_hours
        varchar period_type
    }
```

## Примечания
- AuditLog хранит события создания, изменения и удаления доменных объектов; object_type + object_id указывают на изменённую запись. Поля before_values и after_values содержат JSON-снимки.
- Один сотрудник имеет одну должность; должность может быть у многих сотрудников.
- Смена всегда требует одну должность и может быть назначена не более чем одному сотруднику.
- Отсутствия и выходные принадлежат конкретному сотруднику.
- WorkLimit с employee_id задает индивидуальный недельный лимит. Запись с employee_id = NULL задает общий лимит для сотрудников без индивидуальной настройки. Если общей записи нет, применяется 40 часов.
- Для каждой области лимита допускается одна запись на неделю: уникальные частичные индексы разделяют индивидуальные и общие настройки.

## Учётные записи и уведомления
- Роли: admin, manager, employee. Допустимые значения ограничены CHECK.
- users.employee_id — необязательная уникальная связь с сотрудником для персонализации смен.
- notifications.user_id ограничивает уведомления владельцем; удаление пользователя удаляет его уведомления.
- Пароль хранится в виде стойкого хеша password_hash, не в открытом виде.\n- ImportBatch хранит SHA-256 успешно импортированного файла; запись не имеет внешних связей и обеспечивает идемпотентность повторной загрузки.

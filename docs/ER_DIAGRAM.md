# ER-диаграмма базы данных

Диаграмма отражает сущности и связи текущей схемы приложения.

```mermaid
erDiagram
    POSITION ||--o{ EMPLOYEE : "должность"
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
    WORK_LIMIT {
        int id PK
        int employee_id FK "NULL means global default"
        float max_hours
        varchar period_type
    }
```

## Примечания
- Один сотрудник имеет одну должность; должность может быть у многих сотрудников.
- Смена всегда требует одну должность и может быть назначена не более чем одному сотруднику.
- Отсутствия и выходные принадлежат конкретному сотруднику.
- WorkLimit с employee_id задает индивидуальный недельный лимит. Запись с employee_id = NULL задает общий лимит для сотрудников без индивидуальной настройки. Если общей записи нет, применяется 40 часов.
- Для каждой области лимита допускается одна запись на неделю: уникальные частичные индексы разделяют индивидуальные и общие настройки.

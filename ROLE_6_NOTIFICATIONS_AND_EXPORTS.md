# Роль 6: Notifications & Export Service — Інструкція з інтеграції

Цей документ описує інтеграцію сервісу поштових сповіщень (через фонову чергу з повторними спробами) та асинхронної генерації звітів у форматах **CSV** і **PDF** (з використанням шаблонізатора **Mako**).

---

## 1. Залежності та конфігурація (`.env` і `requirements.txt`)

### Нові залежності у `requirements.txt`
Додайте до `requirements.txt` бібліотеки для шаблонізації та генерації PDF:
```text
Mako>=1.3.0
xhtml2pdf>=0.2.15
```
*(Примітка: `xhtml2pdf` обрано як кросплатформне рішення, яке працює на Windows та Linux без необхідності встановлювати системні бібліотеки GTK/Pango, на відміну від WeasyPrint).*

### Змінні оточення у `.env`
Додайте налаштування SMTP-сервера (наприклад, для Gmail з App Password) та параметри черги:
```env
# SMTP налаштування для відправки email
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your_email@gmail.com
SMTP_PASSWORD=your_16_char_app_password
MAIL_FROM=your_email@gmail.com

# Налаштування черги сповіщень
EMAIL_MAX_ITER=5
EMAIL_RETRY_MINUTES=10

# Інтервал опитування черг планувальником (у секундах)
ROLE6_SCHEDULER_INTERVAL=15
```

---

## 2. База даних та міграції (Alembic)

Для роботи Ролі 6 створюються дві таблиці в PostgreSQL:
1. **`notification_queue`** — черга email-сповіщень про небезпечні інциденти (`recipient_email`, `subject`, `body`, `attempts`, `max_iter`, `next_attempt_at`, `status`, `last_error`).
2. **`export_jobs`** — черга задач на генерацію звітів за період (`station_id`, `report_format`, `date_from`, `date_to`, `status`, `file_path`, `attempts`, `max_iter`).

### Як застосувати міграцію
1. Переконайтеся, що моделі `NotificationQueueItem` та `ExportJob` імпортовані в `app/models/__init__.py` (щоб Alembic бачив їх у `Base.metadata`).
2. Перевірте `down_revision` у файлі міграції — він має вказувати на останню ревізію в гілці (`e9f61a177730` або новішу після злиття інших ролей).
3. Застосуйте міграцію з кореня проєкту:
   ```bash
   alembic upgrade head
   ```

---

## 3. Кирилиця в PDF-звітах (`xhtml2pdf`)

За замовчуванням стандартні шрифти PDF не підтримують кирилицю (замість українського тексту відображатимуться квадрати `¦¦¦`).
1. Покладіть файл шрифту з підтримкою кирилиці (наприклад, `DejaVuSans.ttf`, який можна взяти з системних шрифтів або пакета `matplotlib`/`reportlab`) у папку `app/templates/fonts/DejaVuSans.ttf`.
2. У шаблоні `app/templates/city_report.html.mako` підключіть цей шрифт через `@font-face` із шляхом до `.ttf`-файлу.

---

## 4. Інтеграція з Роллю 4 (Планувальник) та Роллю 5 (Інциденти)

Сервіс інцидентів (`app/services/incident_service.py`) за архітектурою проєкту **сам не відправляє листи**. Щоб не створювати конфліктів злиття з гілкою `feature/role-5-incidents`, використано функцію-обгортку `detect_incidents_and_enqueue()` у модулі `app/services/incident_notification_hook.py`.

### Де підключати у планувальнику (Роль 4)
Там, де планувалося викликати `detect_incidents()` після збереження погодинних даних:

```python
# Було (варіант з інструкції Ролі 5):
# from app.services.incident_service import detect_incidents
# incident_result = detect_incidents()

# Стало (інтеграція Ролі 5 + Ролі 6):
from app.services.incident_notification_hook import detect_incidents_and_enqueue

incident_result = detect_incidents_and_enqueue()
logger.info("Результат аналізу інцидентів та черги сповіщень: %s", incident_result)
```

### Як працює стикування:
1. Виконується стандартний `detect_incidents()`.
2. Знаходяться щойно створені або активні небезпечні інциденти (`pollutant == "smog"` або перевищення критичного/попереджувального порогу).
3. Для кожного підписаного користувача (`user_station_subscriptions.email_enabled == True`) рендериться HTML-лист через Mako і додається запис у `notification_queue` (із захистом від дублікатів за парою `incident_id + recipient_email`).

---

## 5. Інтеграція з Вебчастиною (Роль 7 — Експорт звітів)

Вебчастина не генерує PDF/CSV синхронно під час HTTP-запиту, а ставить задачу в чергу та перевіряє її готовність:

1. **Постановка задачі в чергу:**
   ```python
   from datetime import date
   from app.database import SessionLocal
   from app.services.export_service import enqueue_export

   with SessionLocal() as session:
       job = enqueue_export(
           session=session,
           station_id=1,
           date_from=date(2026, 11, 1),
           date_to=date(2026, 11, 30),
           report_format="pdf",  # або "csv"
           user_id=current_user_id,
       )
       session.commit()
       job_id = job.id
   ```
2. **Перевірка статусу та завантаження:**
   Вебконтролер опитує таблицю `export_jobs` за `job_id`. Коли `job.status == "completed"`, файл доступний за відносним шляхом `job.file_path` (у директорії `exports/`).
3. **Gitignore:** Додайте папку `exports/` до `.gitignore`, щоб згенеровані звіти не потрапляли в репозиторій.

---

## 6. Запуск фонового воркера (Scheduler Ролі 6)

Фоновий процес обробляє обидві черги (`notification_queue` та `export_jobs`), виконує ретраї через `+10 хвилин` при збоях SMTP і контролює ліміт `max_iter`.

Запуск із кореня репозиторію:
```bash
python -m app.services.role6_scheduler
```
Для продакшену або Docker-збірки (`docker-compose.yml`) цей скрипт запускається як окремий фоновий сервіс/контейнер поряд із вебзастосунком та планувальником Ролі 4.
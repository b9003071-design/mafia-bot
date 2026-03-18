# 🎭 Мафия Бот

Telegram бот для командного турнира Мафия.

## Структура

```
mafia_bot/
├── bot.py                   ← главный файл, запускать отсюда
├── config.py                ← настройки (заполнить!)
├── db.py                    ← работа с PostgreSQL
├── requirements.txt
└── handlers/
    ├── mafia.py             ← набор, ночь, день, голосование
    ├── mafia_game.py        ← анимации, победа, отмена
    ├── mafia_roles.py       ← все роли, distribute_roles()
    └── broadcast.py         ← /allchat рассылка
```

## Установка

```bash
pip install -r requirements.txt
```

## Настройка config.py

```python
BOT_TOKEN   = "1234567890:ABC..."   # от @BotFather
ADMIN_ID    = 123456789             # ваш Telegram ID
CARD_NUMBER = "8600 1234 5678 9012" # карта для приёма оплаты
CARD_HOLDER = "FULL NAME"
DB_HOST     = "localhost"
DB_NAME     = "mafia_bot"
DB_USER     = "postgres"
DB_PASS     = "password"
```

## База данных

```sql
-- Создать БД в PostgreSQL:
CREATE DATABASE mafia_bot;
```
Таблицы создаются автоматически при первом запуске.

## Запуск

```bash
cd mafia_bot
python3 bot.py
```

## Команды

### В группе
| Команда | Действие |
|---|---|
| `/grouptur` | Запустить набор игроков |
| `/start_mafia` | Принудительно начать игру |
| `/stop_mafia` | Остановить турнир |
| `/extend_mafia` | Продлить набор на 2 мин |
| `/stat_mafia` | Статистика убийств |

### В личке
| Команда | Действие |
|---|---|
| `/start` | Главное меню |
| `/rules` | Правила |

### Только для ADMIN_ID
| Команда | Действие |
|---|---|
| `/allchat` | Рассылка всем пользователям |

## Требования
- Python 3.10+
- PostgreSQL
- Бот должен быть **администратором** в группе

# config.py — настройки Мафия бота

# ── Telegram ──────────────────────────────────────────────────
BOT_TOKEN  = "8526612120:AAFDGHHoyybHkNQS-Fb1jaAWAIWqet_ysdo"     # получить у @BotFather
ADMIN_ID   = 123456789             # ваш Telegram ID (числом)

# ── Платёжные данные ──────────────────────────────────────────
CARD_NUMBER = "8600 0000 0000 0000"
CARD_HOLDER = "FULL NAME"

# ── База данных (PostgreSQL) ───────────────────────────────────
DB_HOST = "localhost"
DB_PORT = 5432
DB_NAME = "mafia_bot"
DB_USER = "postgres"
DB_PASS = "your_password"

# ── Мафия ─────────────────────────────────────────────────────
MAFIA_ENTRY_FEE   = 0        # вход бесплатный
MAFIA_PREMIUM_FEE = 10000    # стоимость премиум роли (сум)
MAFIA_TEAM_SIZE   = 4        # игроков в команде
MAFIA_MIN_TEAMS   = 2        # минимум команд для старта
MAFIA_MAX_TEAMS   = 10       # максимум команд

NIGHT_DURATION       = 60    # секунд на ночь
DAY_DURATION         = 45    # секунд на день
VOTE_DURATION        = 45    # секунд на голосование
REGISTRATION_TIMEOUT = 120   # секунд на набор игроков

# Роли для премиум игроков
MAFIA_PREMIUM_ROLES = [
    "don", "commissioner", "angel", "bombardier",
    "ninja", "maniac", "hunter", "fallen_angel",
]


def get_mafia_prize_and_commission(team_count: int):
    """Вход бесплатный — призовой фонд = 0."""
    return 0, 0, 0

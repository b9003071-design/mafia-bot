# ============================================================
# mafia_roles.py — все роли мафии включая Бомбардира
# ============================================================
import random

EVIL_ROLES = [
    "don", "mafia", "killer", "fallen_angel", "maniac",
    "kamikaze", "ninja", "lawyer", "saboteur", "mafia_blocker", "traitor",
]
GOOD_ROLES = [
    "bob", "doctor", "commissioner", "mashuqa", "angel", "angel2",
    "taxi", "bum", "bodyguard", "detective", "judge", "spy",
    "seer", "oracle", "priest", "paranoid", "hunter", "tracker",
    "bombardier",
]
NEUTRAL_ROLES = ["shadow"]

TEAM_COLORS = [
    {"name": "red",    "emoji": "🔴", "ru": "🔴 Красные",     "uz": "🔴 Qizillar"},
    {"name": "blue",   "emoji": "🔵", "ru": "🔵 Синие",       "uz": "🔵 Ko'klar"},
    {"name": "green",  "emoji": "🟢", "ru": "🟢 Зелёные",     "uz": "🟢 Yashillar"},
    {"name": "yellow", "emoji": "🟡", "ru": "🟡 Жёлтые",      "uz": "🟡 Sariqlar"},
    {"name": "purple", "emoji": "🟣", "ru": "🟣 Фиолетовые",  "uz": "🟣 Binafshalar"},
    {"name": "black",  "emoji": "⚫", "ru": "⚫ Чёрные",      "uz": "⚫ Qoralar"},
    {"name": "white",  "emoji": "⚪", "ru": "⚪ Белые",       "uz": "⚪ Oqlar"},
    {"name": "orange", "emoji": "🟠", "ru": "🟠 Оранжевые",   "uz": "🟠 To'q sariq"},
    {"name": "brown",  "emoji": "🟤", "ru": "🟤 Коричневые",  "uz": "🟤 Jigarrang"},
    {"name": "pink",   "emoji": "🩷", "ru": "🩷 Розовые",     "uz": "🩷 Pushtilar"},
]

ROLES = {
    # ─── ЗЛО ───────────────────────────────────────────────
    "don": {
        "side": "evil",
        "name": {"ru": "👑 Дон", "uz": "👑 Don"},
        "desc": {
            "ru": "Главарь мафии. Видит весь состав зла. Каждую ночь выбирает жертву.",
            "uz": "Mafiya boshlig'i. Barcha yovuzlarni ko'radi. Har kecha qurbon tanlaydi.",
        },
        "action": "kill", "can_chat": True,
    },
    "mafia": {
        "side": "evil",
        "name": {"ru": "😈 Мафия", "uz": "😈 Mafiya"},
        "desc": {
            "ru": "Каждую ночь вместе с Доном убивает одного игрока.",
            "uz": "Har kecha Don bilan birga bir o'yinchini o'ldiradi.",
        },
        "action": "kill", "can_chat": True,
    },
    "killer": {
        "side": "evil",
        "name": {"ru": "🗡 Убийца", "uz": "🗡 Qotil"},
        "desc": {
            "ru": "Независимый убийца. Действует в одиночку, состав мафии не знает.",
            "uz": "Mustaqil qotil. Yolg'iz harakat qiladi.",
        },
        "action": "kill", "can_chat": False,
    },
    "fallen_angel": {
        "side": "evil",
        "name": {"ru": "💔 Павший Ангел", "uz": "💔 Tushgan Farishta"},
        "desc": {
            "ru": (
                "Таинственный злодей со скрытой личностью.\n\n"
                "🎭 <b>Маскировка:</b> Каждую ночь может притвориться любым злодеем — "
                "мафией, ниндзей, убийцей. Разведчики видят его как скопированную роль!\n\n"
                "☠️ <b>Проклятие смерти:</b> Если его убьют — все кто атаковал его "
                "получают проклятие и умирают следующей ночью.\n\n"
                "🛡 Спастись от проклятия может только Священник."
            ),
            "uz": (
                "Yashirin shaxsiyatli sirli yovuz.\n\n"
                "🎭 <b>Niqob:</b> Har kecha istalgan yovuzga — mafiya, ninja, qotilga "
                "aylanishi mumkin. Razvedkachilar uni nusxalangan rol sifatida ko'radi!\n\n"
                "☠️ <b>La'nat:</b> Uni o'ldirsalar — hujum qilganlar "
                "keyingi kechada o'ladi.\n\n"
                "🛡 Faqat Ruhoniy la'natdan qutqara oladi."
            ),
        },
        "action": "disguise", "can_chat": True, "on_death_revenge": True,
    },
    "maniac": {
        "side": "evil",
        "name": {"ru": "🪓 Маньяк", "uz": "🪓 Maniyak"},
        "desc": {
            "ru": "Убивает каждую ночь. Побеждает, если выживет последним.",
            "uz": "Har kecha o'ldiradi. Oxirgi qolsa — g'olib.",
        },
        "action": "kill", "can_chat": False, "solo_win": True,
    },
    "kamikaze": {
        "side": "evil",
        "name": {"ru": "💣 Камикадзе", "uz": "💣 Kamikadze"},
        "desc": {
            "ru": "При казни взрывается и забирает с собой случайного игрока.",
            "uz": "Qatl etilganda tasodifiy bir o'yinchini olib ketadi.",
        },
        "action": None, "can_chat": True, "on_hang_explode": True,
    },
    "ninja": {
        "side": "evil",
        "name": {"ru": "🥷 Ниндзя", "uz": "🥷 Ninja"},
        "desc": {
            "ru": "Убивает скрытно — роль жертвы в новостях дня не раскрывается.",
            "uz": "Yashirin o'ldiradi — qurbon roli kundalik xabarlarda ko'rinmaydi.",
        },
        "action": "ninja_kill", "can_chat": True,
    },
    "lawyer": {
        "side": "evil",
        "name": {"ru": "⚖️ Адвокат", "uz": "⚖️ Advokat"},
        "desc": {
            "ru": "Защищает 1 мафиози от проверки Комиссара за ночь.",
            "uz": "1 mafiyachini Komissar tekshirishidan himoya qiladi.",
        },
        "action": "protect_check", "can_chat": True,
    },
    "saboteur": {
        "side": "evil",
        "name": {"ru": "🔧 Саботёр", "uz": "🔧 Sabotyor"},
        "desc": {
            "ru": "Ломает способность 1 игрока на одну ночь.",
            "uz": "1 o'yinchining kecha qobiliyatini buzadi.",
        },
        "action": "sabotage", "can_chat": True,
    },
    "mafia_blocker": {
        "side": "evil",
        "name": {"ru": "🚫 Блокёр", "uz": "🚫 Blokchi"},
        "desc": {
            "ru": "Блокирует действие любого мирного специалиста за ночь.",
            "uz": "Maxsus tinch aholi harakatini bloklaydi.",
        },
        "action": "block", "can_chat": True,
    },
    "traitor": {
        "side": "evil",
        "name": {"ru": "🕵️ Предатель", "uz": "🕵️ Xoin"},
        "desc": {
            "ru": "При проверке Комиссаром показывается как «мирный».",
            "uz": "Komissar tekshirganda 'tinch aholi' ko'rsatadi.",
        },
        "action": None, "can_chat": True,
    },

    # ─── ДОБРО ─────────────────────────────────────────────
    "bombardier": {
        "side": "good",
        "name": {"ru": "💥 Бомбардир", "uz": "💥 Bombardir"},
        "desc": {
            "ru": (
                "Пассивная роль.\n\n"
                "💥 <b>Если ночью к нему пришли убивать ИЛИ блокировать</b> — "
                "он мгновенно взрывается и убивает ВСЕХ, кто пришёл к нему этой ночью!\n\n"
                "⚠️ Слабость: двух Ангелов он убить <b>НЕ МОЖЕТ</b>."
            ),
            "uz": (
                "Passiv rol.\n\n"
                "💥 <b>Kechasi uni o'ldirish yoki bloklash uchun kelsa</b> — "
                "u portlab kelganlarning barchasini o'ldiradi!\n\n"
                "⚠️ Zaiflik: ikkita Farishtani <b>o'ldira olmaydi</b>."
            ),
        },
        "action": None, "passive": "counter_attack",
    },
    "bob": {
        "side": "good",
        "name": {"ru": "🔫 Боб", "uz": "🔫 Bob"},
        "desc": {
            "ru": "Ночью стреляет в 1 игрока. Убивает только злых. Если попал в мирного — сам умирает.",
            "uz": "Kechasi 1 o'yinchiga otadi. Faqat yovuzlarni o'ldiradi. Yaxshiga otsa — o'zi o'ladi.",
        },
        "action": "shoot",
    },
    "doctor": {
        "side": "good",
        "name": {"ru": "💊 Доктор", "uz": "💊 Doktor"},
        "desc": {
            "ru": "Лечит 1 игрока ночью. Себя нельзя лечить 2 раза подряд.",
            "uz": "Kechasi 1 o'yinchini davolaydi. O'zini ketma-ket 2 marta davolay olmaydi.",
        },
        "action": "heal",
    },
    "commissioner": {
        "side": "good",
        "name": {"ru": "🔍 Комиссар", "uz": "🔍 Komissar"},
        "desc": {
            "ru": "Проверяет точную роль игрока. Осторожно с Параноиком! (2 раза за игру)",
            "uz": "O'yinchi rolini aniq tekshiradi. Paranoyakdan ehtiyot bo'ling! (2 marta)",
        },
        "action": "check", "uses": 2,
    },
    "mashuqa": {
        "side": "good",
        "name": {"ru": "💃 Тёлка", "uz": "💃 Mashuqa"},
        "desc": {
            "ru": "Блокирует все ночные действия 1 игрока. Цель не знает об этом.",
            "uz": "1 o'yinchining barcha kecha harakatlarini bloklaydi.",
        },
        "action": "block",
    },
    "angel": {
        "side": "good",
        "name": {"ru": "👼 Ангел", "uz": "👼 Farishta"},
        "desc": {
            "ru": "1 раз за игру: вылечить / забрать убийцу при смерти / воскресить (до 4 раунда).\n🛡 Неуязвим для Бомбардира.",
            "uz": "O'yin davomida 1 marta: davolash / qotilni olib ketish / tiriltirish (4-raundgacha).\n🛡 Bombardirdan himoyali.",
        },
        "action": "angel", "uses": 1, "immune_bombardier": True,
    },
    "angel2": {
        "side": "good",
        "name": {"ru": "👼 Ангел II", "uz": "👼 Farishta II"},
        "desc": {
            "ru": "Второй Ангел. Так же неуязвим для Бомбардира.",
            "uz": "Ikkinchi Farishta. Bombardirdan himoyali.",
        },
        "action": "angel", "uses": 1, "immune_bombardier": True,
    },
    "taxi": {
        "side": "good",
        "name": {"ru": "🚕 Таксист", "uz": "🚕 Taksist"},
        "desc": {
            "ru": "Меняет цели двух игроков местами. Видит убийцу если увёз жертву.",
            "uz": "Ikki o'yinchi nishonlarini almashtiradi.",
        },
        "action": "swap",
    },
    "bum": {
        "side": "good",
        "name": {"ru": "🏚 Бомж", "uz": "🏚 Gadoy"},
        "desc": {
            "ru": "Подслушивает или узнаёт роль 1 игрока ночью.",
            "uz": "Suhbatni tinglaydi yoki 1 o'yinchi rolini biladi.",
        },
        "action": "eavesdrop",
    },
    "bodyguard": {
        "side": "good",
        "name": {"ru": "🛡 Телохранитель", "uz": "🛡 Qo'riqchi"},
        "desc": {
            "ru": "Умирает вместо защищаемого игрока при атаке.",
            "uz": "Himoya qilgan o'yinchi o'rniga o'ladi.",
        },
        "action": "guard",
    },
    "detective": {
        "side": "good",
        "name": {"ru": "🕵️ Детектив", "uz": "🕵️ Detektiv"},
        "desc": {
            "ru": "Видит список всех игроков, совершавших ночные действия.",
            "uz": "Kecha harakat qilgan barcha o'yinchilarni ko'radi.",
        },
        "action": "detect",
    },
    "judge": {
        "side": "good",
        "name": {"ru": "⚖️ Судья", "uz": "⚖️ Sudya"},
        "desc": {
            "ru": "Может отменить 1 голосование за всю игру.",
            "uz": "Butun o'yin davomida 1 marta ovoz berishni bekor qiladi.",
        },
        "action": None, "uses": 1, "vote_cancel": True,
    },
    "spy": {
        "side": "good",
        "name": {"ru": "🔭 Шпион", "uz": "🔭 Josus"},
        "desc": {
            "ru": "Узнаёт, какое действие совершил конкретный игрок этой ночью.",
            "uz": "Muayyan o'yinchi bu kecha qanday harakat qilganini biladi.",
        },
        "action": "spy",
    },
    "seer": {
        "side": "good",
        "name": {"ru": "🔮 Провидец", "uz": "🔮 Bashoratchi"},
        "desc": {
            "ru": "Видит сторону игрока (зло/добро) каждую ночь.",
            "uz": "Har kecha o'yinchi tomonini ko'radi.",
        },
        "action": "see",
    },
    "oracle": {
        "side": "good",
        "name": {"ru": "🌟 Оракул", "uz": "🌟 Avliyo"},
        "desc": {
            "ru": "Получает случайную правдивую информацию о роли случайного игрока.",
            "uz": "Tasodifiy o'yinchi roli haqida to'g'ri ma'lumot oladi.",
        },
        "action": "oracle",
    },
    "priest": {
        "side": "good",
        "name": {"ru": "✝️ Священник", "uz": "✝️ Ruhoniy"},
        "desc": {
            "ru": "Защищает 1 игрока от проклятия Павшего Ангела.",
            "uz": "1 o'yinchini Tushgan Farishta la'natidan himoya qiladi.",
        },
        "action": "bless",
    },
    "paranoid": {
        "side": "good",
        "name": {"ru": "😰 Параноик", "uz": "😰 Paranoyak"},
        "desc": {
            "ru": "Автоматически убивает любого, кто проверяет его ночью (даже Комиссара!).",
            "uz": "Kechasi uni tekshirishga uringanni avtomatik o'ldiradi.",
        },
        "action": None, "passive": "paranoid_counter",
    },
    "hunter": {
        "side": "good",
        "name": {"ru": "🏹 Охотник", "uz": "🏹 Ovchi"},
        "desc": {
            "ru": "При смерти мгновенно стреляет в 1 выбранного игрока.",
            "uz": "O'limida 1 tanlangan o'yinchiga darhol otadi.",
        },
        "action": None, "on_death_shoot": True,
    },
    "tracker": {
        "side": "good",
        "name": {"ru": "👣 Следопыт", "uz": "👣 Izchi"},
        "desc": {
            "ru": "Видит все перемещения: кто к кому ходил этой ночью.",
            "uz": "Barcha ko'chishlarni ko'radi.",
        },
        "action": "track",
    },
    "shadow": {
        "side": "neutral",
        "name": {"ru": "👤 Тень", "uz": "👤 Soya"},
        "desc": {
            "ru": "Анонимная роль. 1 раз копирует способность живого игрока.",
            "uz": "Anonim rol. 1 marta tirik o'yinchi qobiliyatini nusxalaydi.",
        },
        "action": "copy", "uses": 1,
    },
}


def role_name(key, lang='ru'):
    return ROLES.get(key, {}).get("name", {}).get(lang, key)

# alias for imports that use get_role_name
get_role_name = role_name


def role_desc(key, lang='ru'):
    return ROLES.get(key, {}).get("desc", {}).get(lang, "")

get_role_desc = role_desc


def role_side(key):
    return ROLES.get(key, {}).get("side", "neutral")

get_role_side = role_side


def is_evil_role(key):
    return role_side(key) == "evil"

is_evil = is_evil_role


def can_mafia_chat(key):
    return ROLES.get(key, {}).get("can_chat", False)


def is_immune_to_bombardier(key):
    return ROLES.get(key, {}).get("immune_bombardier", False)

immune_to_bomb = is_immune_to_bombardier


def distribute_roles(count: int) -> list:
    """
    Баланс ролей: строго 1 злой на 3 мирных.
    Всегда есть хотя бы 1 злодей — иначе игра бессмысленна.

      4  → 1 злой,  3 мирных
      5  → 1 злой,  4 мирных
      6  → 2 злых,  4 мирных
      7  → 2 злых,  5 мирных
      8  → 2 злых,  6 мирных
      9  → 3 злых,  6 мирных
      10 → 3 злых,  7 мирных
      11 → 3 злых,  8 мирных
      12 → 4 злых,  8 мирных
      13 → 4 злых,  9 мирных
      16 → 5 злых, 11 мирных
      20 → 6 злых, 14 мирных
    """
    if count < 4:
        return ["shadow"] * count

    # 1 злодей на каждые 3 игрока, минимум 1
    n_evil = max(1, count // 3)

    # ── Набираем злых ────────────────────────────────────
    evil_roles = ["don"]

    if n_evil >= 2:
        evil_roles.append("mafia")
    if n_evil >= 3:
        evil_roles.append("ninja")
    if n_evil >= 4:
        evil_roles.append("killer")
    if n_evil >= 5:
        evil_roles.append("mafia_blocker")

    # Остаток злых
    extra_evil = ["saboteur", "mafia", "kamikaze", "mafia"]
    for r in extra_evil:
        if len(evil_roles) >= n_evil:
            break
        evil_roles.append(r)

    while len(evil_roles) < n_evil:
        evil_roles.append("mafia")

    evil_roles = evil_roles[:n_evil]

    # ── Обязательные мирные ──────────────────────────────
    # Только реально полезные в маленьких играх
    if count <= 6:
        good_roles = ["doctor", "commissioner", "bombardier"]
    elif count <= 8:
        good_roles = ["doctor", "commissioner", "bombardier", "angel"]
    else:
        good_roles = ["doctor", "commissioner", "bombardier", "angel"]

    # Дополнительные по нарастающей
    extra_good_pool = [
        "bodyguard", "seer", "bob", "mashuqa", "detective",
        "spy", "tracker", "hunter", "judge", "bum",
        "oracle", "taxi", "priest", "shadow",
    ]

    remaining = count - len(evil_roles) - len(good_roles)
    pool = list(extra_good_pool)
    for _ in range(max(0, remaining)):
        if pool:
            good_roles.append(pool.pop(0))
        else:
            good_roles.append("shadow")

    roles = evil_roles + good_roles
    while len(roles) < count:
        roles.append("shadow")

    random.shuffle(roles)
    return roles[:count]

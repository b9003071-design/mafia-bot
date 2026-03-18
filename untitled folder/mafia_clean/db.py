# db.py — работа с PostgreSQL
import psycopg2
import psycopg2.extras
import logging
from config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASS

_conn = None


def get_conn():
    global _conn
    try:
        if _conn is None or _conn.closed:
            _conn = psycopg2.connect(
                host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
                user=DB_USER, password=DB_PASS,
                cursor_factory=psycopg2.extras.RealDictCursor
            )
        return _conn
    except Exception as e:
        logging.error(f"DB connect error: {e}")
        raise


def db_query(sql: str, params=None, fetchone=False, commit=False):
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params or ())
            if commit:
                conn.commit()
                return True
            if fetchone:
                return cur.fetchone()
            return cur.fetchall()
    except Exception as e:
        conn.rollback()
        logging.error(f"DB error: {e}\nSQL: {sql}")
        return None


def init_db():
    """Создаёт все таблицы если их нет."""
    queries = [
        """CREATE TABLE IF NOT EXISTS users (
            id               BIGINT PRIMARY KEY,
            username         TEXT,
            full_name        TEXT,
            lang             TEXT DEFAULT 'ru',
            balance          BIGINT DEFAULT 0,
            bonus_balance    BIGINT DEFAULT 0,
            bonus_received   BOOLEAN DEFAULT FALSE,
            referrer_id      BIGINT,
            pending_amount   BIGINT,
            pending_created_at BIGINT
        )""",
        """CREATE TABLE IF NOT EXISTS groups (
            id    BIGINT PRIMARY KEY,
            lang  TEXT DEFAULT 'ru'
        )""",
        """CREATE TABLE IF NOT EXISTS payments (
            id         SERIAL PRIMARY KEY,
            user_id    BIGINT,
            amount     BIGINT,
            created_at BIGINT,
            status     TEXT DEFAULT 'pending'
        )""",
        """CREATE TABLE IF NOT EXISTS coin_transactions (
            id          SERIAL PRIMARY KEY,
            user_id     BIGINT,
            amount      BIGINT,
            type        TEXT,
            description TEXT,
            created_at  TIMESTAMP DEFAULT NOW()
        )""",
        """CREATE TABLE IF NOT EXISTS mafia_tournament (
            id              SERIAL PRIMARY KEY,
            group_id        BIGINT,
            status          TEXT DEFAULT 'waiting',
            phase           TEXT DEFAULT 'night',
            round           INT  DEFAULT 0,
            team_count      INT  DEFAULT 0,
            prize_pool      BIGINT DEFAULT 0,
            commission      BIGINT DEFAULT 0,
            winner_side     TEXT,
            exec_confirmed  BOOLEAN DEFAULT FALSE,
            reg_msg_id      BIGINT,
            lang            TEXT DEFAULT 'ru',
            created_at      TIMESTAMP DEFAULT NOW()
        )""",
        """CREATE TABLE IF NOT EXISTS mafia_teams (
            team_id       SERIAL PRIMARY KEY,
            tournament_id INT,
            group_id      BIGINT,
            color_name    TEXT,
            color_ru      TEXT,
            color_uz      TEXT,
            color_emoji   TEXT,
            creator_id    BIGINT
        )""",
        """CREATE TABLE IF NOT EXISTS mafia_players (
            id                SERIAL PRIMARY KEY,
            tournament_id     INT,
            user_id           BIGINT,
            team_id           INT,
            full_name         TEXT,
            username          TEXT,
            role              TEXT,
            is_alive          BOOLEAN DEFAULT TRUE,
            night_done        BOOLEAN DEFAULT FALSE,
            angel_used        BOOLEAN DEFAULT FALSE,
            disguise_role     TEXT,
            commissioner_uses INT DEFAULT 2,
            judge_used        BOOLEAN DEFAULT FALSE,
            death_note        TEXT,
            inactive_nights   INT DEFAULT 0
        )""",
        """CREATE TABLE IF NOT EXISTS mafia_night_actions (
            id              SERIAL PRIMARY KEY,
            tournament_id   INT,
            user_id         BIGINT,
            action          TEXT,
            target_uid      BIGINT,
            round           INT,
            processed       BOOLEAN DEFAULT FALSE
        )""",
        """CREATE TABLE IF NOT EXISTS mafia_votes (
            id              SERIAL PRIMARY KEY,
            tournament_id   INT,
            user_id         BIGINT,
            target_uid      BIGINT,
            round           INT
        )""",
        """CREATE TABLE IF NOT EXISTS mafia_kill_stats (
            id              SERIAL PRIMARY KEY,
            tournament_id   INT,
            killer_uid      BIGINT,
            victim_uid      BIGINT,
            killer_role     TEXT,
            victim_role     TEXT,
            round_num       INT,
            method          TEXT,
            created_at      TIMESTAMP DEFAULT NOW()
        )""",
    ]
    for q in queries:
        db_query(q, commit=True)
    _run_migrations()
    logging.info("DB initialized.")


def _run_migrations():
    migrations = [
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS angel_used BOOLEAN DEFAULT FALSE",
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS disguise_role TEXT",
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS commissioner_uses INT DEFAULT 2",
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS judge_used BOOLEAN DEFAULT FALSE",
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS death_note TEXT",
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS inactive_nights INT DEFAULT 0",
        "ALTER TABLE mafia_tournament ADD COLUMN IF NOT EXISTS exec_confirmed BOOLEAN DEFAULT FALSE",
        "ALTER TABLE mafia_tournament ADD COLUMN IF NOT EXISTS reg_msg_id BIGINT",
        "ALTER TABLE mafia_tournament ADD COLUMN IF NOT EXISTS lang TEXT DEFAULT 'ru'",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS pending_created_at BIGINT",
    ]
    for m in migrations:
        try:
            db_query(m, commit=True)
        except:
            pass


# ── Users ─────────────────────────────────────────────────────
def register_user(uid, username, full_name, lang='ru', referrer_id=None):
    db_query(
        "INSERT INTO users (id, username, full_name, lang, referrer_id) "
        "VALUES (%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING",
        (uid, username, full_name, lang, referrer_id), commit=True
    )


def get_lang(uid: int) -> str:
    res = db_query("SELECT lang FROM users WHERE id=%s", (uid,), fetchone=True)
    if res:
        return res['lang'] or 'ru'
    res2 = db_query("SELECT lang FROM groups WHERE id=%s", (uid,), fetchone=True)
    if res2:
        return res2['lang'] or 'ru'
    return 'ru'


def get_group_lang(cid: int) -> str:
    res = db_query("SELECT lang FROM groups WHERE id=%s", (cid,), fetchone=True)
    return res['lang'] if res else 'ru'


def deduct_balance(uid: int, amount: int, tx_type: str, description: str = '') -> bool:
    if amount == 0:
        return True
    res = db_query("SELECT balance, bonus_balance FROM users WHERE id=%s", (uid,), fetchone=True)
    if not res:
        return False
    bal   = int(res['balance'] or 0)
    bonus = int(res['bonus_balance'] or 0)
    if bal + bonus < amount:
        return False
    if bonus >= amount:
        db_query("UPDATE users SET bonus_balance=bonus_balance-%s WHERE id=%s",
                 (amount, uid), commit=True)
    elif bal >= amount:
        db_query("UPDATE users SET balance=balance-%s WHERE id=%s",
                 (amount, uid), commit=True)
    else:
        from_bal = amount - bonus
        db_query("UPDATE users SET balance=balance-%s, bonus_balance=0 WHERE id=%s",
                 (from_bal, uid), commit=True)
    db_query(
        "INSERT INTO coin_transactions (user_id, amount, type, description) VALUES (%s,%s,%s,%s)",
        (uid, -amount, tx_type, description), commit=True
    )
    return True


def add_balance(uid: int, amount: int, tx_type: str, description: str = ''):
    db_query("UPDATE users SET balance=balance+%s WHERE id=%s", (amount, uid), commit=True)
    db_query(
        "INSERT INTO coin_transactions (user_id, amount, type, description) VALUES (%s,%s,%s,%s)",
        (uid, amount, tx_type, description), commit=True
    )


# ── Mafia tournament ──────────────────────────────────────────
def get_active_tournament(group_id: int):
    return db_query(
        "SELECT * FROM mafia_tournament WHERE group_id=%s AND status IN ('waiting','active') "
        "ORDER BY id DESC LIMIT 1",
        (group_id,), fetchone=True
    )


def create_tournament(group_id: int, lang: str = 'ru'):
    db_query(
        "INSERT INTO mafia_tournament (group_id, status, lang) VALUES (%s,'waiting',%s)",
        (group_id, lang), commit=True
    )
    res = db_query(
        "SELECT id FROM mafia_tournament WHERE group_id=%s ORDER BY id DESC LIMIT 1",
        (group_id,), fetchone=True
    )
    return res['id'] if res else None


def update_tournament(tid: int, **kwargs):
    if not kwargs:
        return
    sets   = ", ".join(f"{k}=%s" for k in kwargs)
    values = list(kwargs.values()) + [tid]
    db_query(f"UPDATE mafia_tournament SET {sets} WHERE id=%s", values, commit=True)


def reset_mafia_tournament(tid: int):
    db_query("UPDATE mafia_tournament SET status='finished' WHERE id=%s", (tid,), commit=True)


# ── Teams ─────────────────────────────────────────────────────
def get_all_teams(tid: int):
    return db_query(
        "SELECT * FROM mafia_teams WHERE tournament_id=%s", (tid,), fetchone=False
    ) or []


def create_team(tid, gid, color_ru, color_name, color_uz, color_emoji, name, creator_id):
    db_query(
        "INSERT INTO mafia_teams "
        "(tournament_id,group_id,color_ru,color_name,color_uz,color_emoji,creator_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (tid, gid, color_ru, name, color_uz, color_emoji, creator_id), commit=True
    )
    res = db_query(
        "SELECT team_id FROM mafia_teams WHERE tournament_id=%s AND color_name=%s "
        "ORDER BY team_id DESC LIMIT 1",
        (tid, name), fetchone=True
    )
    return res['team_id'] if res else None


def count_team_members(team_id: int, tid: int) -> int:
    res = db_query(
        "SELECT COUNT(*) as c FROM mafia_players WHERE tournament_id=%s AND team_id=%s",
        (tid, team_id), fetchone=True
    )
    return res['c'] if res else 0


# ── Players ───────────────────────────────────────────────────
def get_mafia_player(tid: int, uid: int):
    return db_query(
        "SELECT * FROM mafia_players WHERE tournament_id=%s AND user_id=%s",
        (tid, uid), fetchone=True
    )


def get_all_players(tid: int):
    return db_query(
        "SELECT * FROM mafia_players WHERE tournament_id=%s", (tid,), fetchone=False
    ) or []


def get_alive_players(tid: int):
    return db_query(
        "SELECT * FROM mafia_players WHERE tournament_id=%s AND is_alive=TRUE",
        (tid,), fetchone=False
    ) or []


def add_player(tid: int, uid: int, full_name: str, username: str):
    db_query(
        "INSERT INTO mafia_players (tournament_id,user_id,full_name,username,is_alive) "
        "VALUES (%s,%s,%s,%s,TRUE) ON CONFLICT DO NOTHING",
        (tid, uid, full_name, username), commit=True
    )


def join_mafia_team(tid: int, uid: int, team_id: int):
    db_query(
        "UPDATE mafia_players SET team_id=%s WHERE tournament_id=%s AND user_id=%s",
        (team_id, tid, uid), commit=True
    )


def kill_mafia_player(tid: int, uid: int):
    db_query(
        "UPDATE mafia_players SET is_alive=FALSE WHERE tournament_id=%s AND user_id=%s",
        (tid, uid), commit=True
    )


def revive_mafia_player(tid: int, uid: int):
    db_query(
        "UPDATE mafia_players SET is_alive=TRUE WHERE tournament_id=%s AND user_id=%s",
        (tid, uid), commit=True
    )


def reset_night_done(tid: int):
    db_query(
        "UPDATE mafia_players SET night_done=FALSE WHERE tournament_id=%s",
        (tid,), commit=True
    )


def set_night_done(tid: int, uid: int):
    db_query(
        "UPDATE mafia_players SET night_done=TRUE WHERE tournament_id=%s AND user_id=%s",
        (tid, uid), commit=True
    )


def reset_angel_used(tid: int):
    db_query(
        "UPDATE mafia_players SET angel_used=FALSE WHERE tournament_id=%s",
        (tid,), commit=True
    )


# ── Night actions ─────────────────────────────────────────────
def save_night_action(tid: int, uid: int, action: str, target_uid: int, round_num: int):
    db_query(
        "INSERT INTO mafia_night_actions (tournament_id,user_id,action,target_uid,round) "
        "VALUES (%s,%s,%s,%s,%s)",
        (tid, uid, action, target_uid, round_num), commit=True
    )


def get_night_actions(tid: int, round_num: int):
    return db_query(
        "SELECT * FROM mafia_night_actions WHERE tournament_id=%s AND round=%s",
        (tid, round_num), fetchone=False
    ) or []


def clear_night_actions(tid: int, round_num: int):
    db_query(
        "DELETE FROM mafia_night_actions WHERE tournament_id=%s AND round=%s",
        (tid, round_num), commit=True
    )


# ── Votes ─────────────────────────────────────────────────────
def save_vote(tid: int, uid: int, target_uid: int, round_num: int):
    db_query(
        "INSERT INTO mafia_votes (tournament_id,user_id,target_uid,round) "
        "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (tid, uid, target_uid, round_num), commit=True
    )


def get_votes(tid: int, round_num: int):
    return db_query(
        "SELECT * FROM mafia_votes WHERE tournament_id=%s AND round=%s",
        (tid, round_num), fetchone=False
    ) or []


def clear_votes(tid: int, round_num: int):
    db_query(
        "DELETE FROM mafia_votes WHERE tournament_id=%s AND round=%s",
        (tid, round_num), commit=True
    )


# ── Kill stats ────────────────────────────────────────────────
def save_kill_stat(tid, killer_uid, victim_uid, killer_role, victim_role, round_num, method):
    db_query(
        "INSERT INTO mafia_kill_stats "
        "(tournament_id,killer_uid,victim_uid,killer_role,victim_role,round_num,method) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (tid, killer_uid, victim_uid, killer_role, victim_role, round_num, method),
        commit=True
    )


def get_kill_stats(tid: int):
    return db_query(
        "SELECT * FROM mafia_kill_stats WHERE tournament_id=%s ORDER BY id",
        (tid,), fetchone=False
    ) or []


# ── НЕДОСТАЮЩИЕ ФУНКЦИИ (добавлены) ──────────────────────────

def ensure_group(cid: int):
    """Создаёт запись группы если её нет."""
    db_query(
        "INSERT INTO groups (id) VALUES (%s) ON CONFLICT(id) DO NOTHING",
        (cid,), commit=True
    )


def get_team_members(team_id: int, tid: int):
    """Возвращает список игроков команды."""
    return db_query(
        "SELECT * FROM mafia_players WHERE tournament_id=%s AND team_id=%s",
        (tid, team_id), fetchone=False
    ) or []


def get_team(team_id: int):
    """Возвращает команду по team_id."""
    return db_query(
        "SELECT * FROM mafia_teams WHERE team_id=%s",
        (team_id,), fetchone=True
    )


def get_tournament(tid: int):
    """Возвращает турнир по id."""
    return db_query(
        "SELECT * FROM mafia_tournament WHERE id=%s",
        (tid,), fetchone=True
    )


def get_all_alive_players(tid: int):
    """Возвращает всех живых игроков турнира."""
    return db_query(
        "SELECT * FROM mafia_players WHERE tournament_id=%s AND is_alive=TRUE",
        (tid,), fetchone=False
    ) or []


def set_player_role(tid: int, uid: int, role: str):
    """Устанавливает роль игрока."""
    db_query(
        "UPDATE mafia_players SET role=%s WHERE tournament_id=%s AND user_id=%s",
        (role, tid, uid), commit=True
    )


def save_mafia_vote(tid: int, uid: int, target_uid: int, round_num: int):
    """Сохраняет голос игрока."""
    db_query(
        "INSERT INTO mafia_votes (tournament_id,user_id,target_uid,round) "
        "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (tid, uid, target_uid, round_num), commit=True
    )


def get_mafia_votes(tid: int, round_num: int):
    """Возвращает все голоса раунда."""
    return db_query(
        "SELECT * FROM mafia_votes WHERE tournament_id=%s AND round=%s",
        (tid, round_num), fetchone=False
    ) or []


def mark_actions_processed(tid: int, round_num: int):
    """Помечает все ночные действия как обработанные."""
    db_query(
        "UPDATE mafia_night_actions SET processed=TRUE "
        "WHERE tournament_id=%s AND round=%s",
        (tid, round_num), commit=True
    )

import sqlite3
from pathlib import Path

from services.identity import (
    BOS_ALGI_IDS,
    DAILY_LIMIT_USER,
    is_bos_algi,
    role_db_untuk,
)


DATABASE_PATH = Path(__file__).parent / "algi.db"


def get_connection():

    # timeout/busy_timeout: kalau database sedang dipakai koneksi
    # lain (chat, penjadwal, dll), tunggu sampai 30 detik dulu
    # sebelum error "database is locked".
    #
    # WAL: pembaca dan penulis tidak saling memblokir, jadi lebih
    # aman dipakai bersamaan oleh banyak thread. Mode ini tersimpan
    # di file database, dan akan muncul file tambahan algi.db-wal
    # dan algi.db-shm di folder database (normal, jangan dihapus
    # saat bot menyala).

    connection = sqlite3.connect(DATABASE_PATH, timeout=30)
    connection.row_factory = sqlite3.Row

    connection.execute("PRAGMA foreign_keys = ON")

    try:
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
    except sqlite3.OperationalError as error:
        print(f"[DATABASE] Gagal mengatur PRAGMA: {error}")

    return connection


def _id(discord_id):
    # discord_id disimpan sebagai TEXT di database.
    # Selalu dinormalisasi ke str supaya int/str tidak
    # menyebabkan data "tidak ketemu" atau terpecah.
    return str(discord_id).strip()


# ==========================================
# SINKRONISASI ROLE DATABASE <-> IDENTITY
# ==========================================
#
# Kolom `role` hanya cermin dari services/identity.py.
# Privilege Bos TIDAK PERNAH dibaca dari kolom ini.

def _sinkronkan_semua_role(cursor):

    ids = sorted(str(i) for i in BOS_ALGI_IDS)
    placeholder = ",".join("?" for _ in ids)

    cursor.execute(
        f"""
        UPDATE users
        SET role = 'boss'
        WHERE discord_id IN ({placeholder})
          AND role != 'boss'
        """,
        ids
    )

    cursor.execute(
        f"""
        UPDATE users
        SET role = 'user'
        WHERE discord_id NOT IN ({placeholder})
          AND role != 'user'
        """,
        ids
    )


# ==========================================
# INITIALIZE DATABASE
# ==========================================

def initialize_database():

    connection = get_connection()
    cursor = connection.cursor()

    # USER
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nama TEXT NOT NULL,
            password_hash TEXT,
            discord_id TEXT UNIQUE NOT NULL,
            verified INTEGER DEFAULT 0,
            role TEXT NOT NULL DEFAULT 'user',
            daily_chat_count INTEGER NOT NULL DEFAULT 0,
            daily_chat_date TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ==========================================
    # MIGRASI: tambahkan kolom baru untuk database
    # lama yang dibuat sebelum ada sistem role &
    # limit chat harian.
    # ==========================================

    cursor.execute("PRAGMA table_info(users)")
    kolom_ada = {baris["name"] for baris in cursor.fetchall()}

    if "role" not in kolom_ada:
        cursor.execute(
            "ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'"
        )

        # Grandfather lama (verified -> boss). Langsung dikoreksi
        # oleh sinkronisasi identity di bawah, jadi akun yang bukan
        # Discord ID resmi Bos tetap menjadi 'user'.
        cursor.execute("""
            UPDATE users
            SET role = 'boss'
            WHERE verified = 1
        """)

    if "daily_chat_count" not in kolom_ada:
        cursor.execute(
            "ALTER TABLE users ADD COLUMN daily_chat_count "
            "INTEGER NOT NULL DEFAULT 0"
        )

    if "daily_chat_date" not in kolom_ada:
        cursor.execute(
            "ALTER TABLE users ADD COLUMN daily_chat_date TEXT"
        )

    # ==========================================
    # MIGRASI IDENTITAS: Discord ID = sumber kebenaran.
    # - ID resmi Bos          -> role 'boss'
    # - semua ID lain         -> role 'user'
    # Tidak menghapus data apa pun (verified, riwayat,
    # memory, counter tetap utuh).
    # ==========================================

    _sinkronkan_semua_role(cursor)

    # CONVERSATIONS
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (user_id)
                REFERENCES users(id)
        )
    """)

    # MEMORIES
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            memory TEXT NOT NULL,
            category TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (user_id)
                REFERENCES users(id)
        )
    """)

    # Index supaya query per user cepat
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_conversations_user
        ON conversations (user_id, id)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_memories_user
        ON memories (user_id, id)
    """)

    # PROFIL BOS ALGI (link Instagram, WhatsApp,
    # Discord, Website, dll)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS profil_bos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT UNIQUE NOT NULL,
            link TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    connection.commit()
    connection.close()

    print("Database ALGI ASISTEN berhasil diinisialisasi.")


# ==========================================
# USER
# ==========================================

def create_user(nama, discord_id, password_hash=None):

    discord_id = _id(discord_id)

    connection = get_connection()
    cursor = connection.cursor()

    # Role awal langsung mengikuti identity (Discord ID).
    cursor.execute("""
        INSERT OR IGNORE INTO users (
            nama,
            discord_id,
            password_hash,
            verified,
            role
        )
        VALUES (?, ?, ?, 0, ?)
    """, (
        nama,
        discord_id,
        password_hash,
        role_db_untuk(discord_id)
    ))

    connection.commit()

    cursor.execute("""
        SELECT *
        FROM users
        WHERE discord_id = ?
    """, (discord_id,))

    user = cursor.fetchone()

    connection.close()

    return user


def get_user_by_discord_id(discord_id):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM users
        WHERE discord_id = ?
    """, (_id(discord_id),))

    user = cursor.fetchone()

    connection.close()

    return user


def set_user_verified(discord_id, verified=True):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        UPDATE users
        SET verified = ?
        WHERE discord_id = ?
    """, (
        1 if verified else 0,
        _id(discord_id)
    ))

    connection.commit()
    connection.close()


def set_user_role(discord_id, role=None):

    # ==========================================
    # SINKRONKAN KOLOM role DENGAN IDENTITY.
    # ==========================================
    #
    # Parameter `role` DIABAIKAN. Nilai role selalu
    # ditentukan oleh services/identity.py berdasarkan
    # Discord ID, jadi tidak ada jalur (password, DM,
    # klaim user) yang bisa memberi role "boss" ke ID
    # yang tidak terdaftar sebagai Bos Algi.

    discord_id = _id(discord_id)

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        UPDATE users
        SET role = ?
        WHERE discord_id = ?
    """, (
        role_db_untuk(discord_id),
        discord_id
    ))

    connection.commit()
    connection.close()


# ==========================================
# DAILY CHAT LIMIT
# ==========================================
#
# Limit berbasis TANGGAL KALENDER WIB (tanggal dikirim
# dari services/waktu.py). Persistent di SQLite.
# Keputusan "unlimited atau tidak" HANYA dari
# services/identity.py (Discord ID), bukan kolom role.

def _pastikan_quota_hari_ini(cursor, discord_id, tanggal_hari_ini):

    cursor.execute("""
        SELECT daily_chat_count, daily_chat_date
        FROM users
        WHERE discord_id = ?
    """, (discord_id,))

    row = cursor.fetchone()

    if row is None:
        return 0

    if row["daily_chat_date"] != tanggal_hari_ini:

        cursor.execute("""
            UPDATE users
            SET daily_chat_count = 0,
                daily_chat_date = ?
            WHERE discord_id = ?
        """, (
            tanggal_hari_ini,
            discord_id
        ))

        return 0

    return row["daily_chat_count"] or 0


def get_daily_chat_count(discord_id, tanggal_hari_ini):

    # Ambil jumlah chat hari ini. Kalau tanggal sudah
    # berganti, otomatis di-reset ke 0.

    discord_id = _id(discord_id)

    connection = get_connection()
    cursor = connection.cursor()

    count = _pastikan_quota_hari_ini(
        cursor,
        discord_id,
        tanggal_hari_ini
    )

    connection.commit()
    connection.close()

    return count


def get_quota_status(discord_id, tanggal_hari_ini):

    # ==========================================
    # STATUS QUOTA BERDASARKAN DISCORD ID
    # ==========================================
    #
    # BOS_ALGI   -> unlimited
    # USER_BIASA -> maksimal DAILY_LIMIT_USER per hari

    if is_bos_algi(discord_id):

        return {
            "unlimited": True,
            "limit": None,
            "terpakai": 0,
            "sisa": None,
            "boleh": True,
        }

    terpakai = get_daily_chat_count(discord_id, tanggal_hari_ini)

    return {
        "unlimited": False,
        "limit": DAILY_LIMIT_USER,
        "terpakai": terpakai,
        "sisa": max(0, DAILY_LIMIT_USER - terpakai),
        "boleh": terpakai < DAILY_LIMIT_USER,
    }


def increment_daily_chat_count(discord_id, tanggal_hari_ini):

    # Tambah 1 ke counter chat hari ini. Dipanggil HANYA
    # setelah AI berhasil menjawab. Untuk BOS_ALGI tidak
    # melakukan apa-apa (unlimited, tidak perlu dihitung).

    if is_bos_algi(discord_id):
        return

    discord_id = _id(discord_id)

    connection = get_connection()
    cursor = connection.cursor()

    _pastikan_quota_hari_ini(
        cursor,
        discord_id,
        tanggal_hari_ini
    )

    cursor.execute("""
        UPDATE users
        SET daily_chat_count = daily_chat_count + 1,
            daily_chat_date = ?
        WHERE discord_id = ?
    """, (
        tanggal_hari_ini,
        discord_id
    ))

    connection.commit()
    connection.close()


# ==========================================
# CONVERSATIONS
# ==========================================
#
# Versi *_by_discord_id adalah jalur utama (identitas
# = Discord ID). Versi lama berbasis users.id tetap ada
# supaya kode lain yang masih memakainya tidak rusak;
# keduanya hanya membaca/menulis data milik SATU user.

def save_conversation(user_id, role, message):

    connection = get_connection()
    try:
        cursor = connection.cursor()

        cursor.execute("""
            INSERT INTO conversations (
                user_id,
                role,
                message
            )
            VALUES (?, ?, ?)
        """, (
            user_id,
            role,
            message
        ))

        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def save_conversation_by_discord_id(discord_id, role, message):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        INSERT INTO conversations (
            user_id,
            role,
            message
        )
        SELECT id, ?, ?
        FROM users
        WHERE discord_id = ?
    """, (
        role,
        message,
        _id(discord_id)
    ))

    tersimpan = cursor.rowcount

    connection.commit()
    connection.close()

    if tersimpan == 0:
        raise ValueError(
            f"User dengan discord_id {discord_id} tidak ditemukan; "
            "percakapan tidak disimpan."
        )


def get_conversations(user_id, limit=20):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT role, message, created_at
        FROM conversations
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT ?
    """, (
        user_id,
        limit
    ))

    rows = cursor.fetchall()

    connection.close()

    # Balik urutan agar percakapan lama -> baru
    return list(reversed(rows))


def get_conversations_by_discord_id(discord_id, limit=20):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT c.role, c.message, c.created_at
        FROM conversations c
        JOIN users u ON u.id = c.user_id
        WHERE u.discord_id = ?
        ORDER BY c.id DESC
        LIMIT ?
    """, (
        _id(discord_id),
        limit
    ))

    rows = cursor.fetchall()

    connection.close()

    return list(reversed(rows))


# ==========================================
# MEMORY
# ==========================================

def save_memory(user_id, memory, category=None):

    connection = get_connection()
    try:
        cursor = connection.cursor()

        cursor.execute("""
            INSERT INTO memories (
                user_id,
                memory,
                category
            )
            VALUES (?, ?, ?)
        """, (
            user_id,
            memory,
            category
        ))

        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def save_memory_by_discord_id(discord_id, memory, category=None):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        INSERT INTO memories (
            user_id,
            memory,
            category
        )
        SELECT id, ?, ?
        FROM users
        WHERE discord_id = ?
    """, (
        memory,
        category,
        _id(discord_id)
    ))

    tersimpan = cursor.rowcount

    connection.commit()
    connection.close()

    if tersimpan == 0:
        raise ValueError(
            f"User dengan discord_id {discord_id} tidak ditemukan; "
            "memory tidak disimpan."
        )


def get_memories(user_id, limit=20):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT memory, category, created_at
        FROM memories
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT ?
    """, (
        user_id,
        limit
    ))

    rows = cursor.fetchall()

    connection.close()

    return list(reversed(rows))


def get_memories_by_discord_id(discord_id, limit=20):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT m.memory, m.category, m.created_at
        FROM memories m
        JOIN users u ON u.id = m.user_id
        WHERE u.discord_id = ?
        ORDER BY m.id DESC
        LIMIT ?
    """, (
        _id(discord_id),
        limit
    ))

    rows = cursor.fetchall()

    connection.close()

    return list(reversed(rows))


def list_memories_by_discord_id(discord_id):

    # Semua memory milik user, urut dari yang terlama.
    # Mengembalikan baris dengan kolom: id, memory, created_at.

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT m.id, m.memory, m.created_at
        FROM memories m
        JOIN users u ON u.id = m.user_id
        WHERE u.discord_id = ?
        ORDER BY m.id ASC
    """, (
        _id(discord_id),
    ))

    rows = cursor.fetchall()

    connection.close()

    return rows


def delete_memory_by_discord_id(discord_id, memory_id):

    # Hapus SATU memory, hanya kalau memang milik user ini.
    # Return True kalau ada yang terhapus.

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        DELETE FROM memories
        WHERE id = ?
        AND user_id = (
            SELECT id FROM users WHERE discord_id = ?
        )
    """, (
        memory_id,
        _id(discord_id)
    ))

    terhapus = cursor.rowcount

    connection.commit()
    connection.close()

    return terhapus > 0


def delete_all_memories_by_discord_id(discord_id):

    # Hapus SEMUA memory milik user ini. Return jumlah yang terhapus.

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        DELETE FROM memories
        WHERE user_id = (
            SELECT id FROM users WHERE discord_id = ?
        )
    """, (
        _id(discord_id),
    ))

    terhapus = cursor.rowcount

    connection.commit()
    connection.close()

    return terhapus


# ==========================================
# PROFIL BOS ALGI
# ==========================================

def set_profil_bos(platform, link):

    # Simpan / update link. Kalau platform sudah ada,
    # link di-update (bukan baris duplikat) karena kolom
    # "platform" bersifat UNIQUE.

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        INSERT INTO profil_bos (platform, link)
        VALUES (?, ?)
        ON CONFLICT(platform) DO UPDATE SET
            link = excluded.link,
            updated_at = CURRENT_TIMESTAMP
    """, (
        platform.strip().lower(),
        link.strip()
    ))

    connection.commit()
    connection.close()


def get_profil_bos():

    # Ambil semua link sebagai dict
    # {"instagram": "...", "whatsapp": "...", ...}

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT platform, link
        FROM profil_bos
    """)

    rows = cursor.fetchall()

    connection.close()

    return {row["platform"]: row["link"] for row in rows}


def delete_profil_bos(platform):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        DELETE FROM profil_bos
        WHERE platform = ?
    """, (platform.strip().lower(),))

    connection.commit()
    connection.close()


# ==========================================
# TEST
# ==========================================

if __name__ == "__main__":
    initialize_database()
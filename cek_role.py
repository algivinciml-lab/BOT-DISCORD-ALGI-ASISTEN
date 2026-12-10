from database.database import get_connection

conn = get_connection()

rows = conn.execute(
    "SELECT discord_id, nama, verified, role, "
    "daily_chat_count, daily_chat_date FROM users"
).fetchall()

for row in rows:
    print(dict(row))

conn.close()
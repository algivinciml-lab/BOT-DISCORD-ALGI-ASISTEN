from datetime import datetime
from zoneinfo import ZoneInfo


WIB = ZoneInfo("Asia/Jakarta")

HARI = [
    "Senin", "Selasa", "Rabu", "Kamis",
    "Jumat", "Sabtu", "Minggu"
]

BULAN = [
    "", "Januari", "Februari", "Maret", "April",
    "Mei", "Juni", "Juli", "Agustus", "September",
    "Oktober", "November", "Desember"
]

def waktu_sekarang_str():

    now = datetime.now(WIB)

    hari = HARI[now.weekday()]
    bulan = BULAN[now.month]

    return (
        f"{hari}, {now.day} {bulan} {now.year} "
        f"pukul {now.strftime('%H:%M')} WIB"
    )

def tanggal_hari_ini_str():


    now = datetime.now(WIB)

    return now.strftime("%Y-%m-%d")
"""
ALGI ASISTEN
Kamus Bahasa (DATA)

File:
services/kamus_data.py

Ini file DATA. Tinggal tambah baris baru di KAMUS di bawah, tidak perlu
mengubah kode lain. Logika pencocokan ada di services/kamus.py.

FORMAT SATU BARIS:

    ("istilah", "arti", "kategori"),
    ("istilah", "arti", "kategori", "catatan opsional"),

- "istilah" boleh punya beberapa variasi tulisan, pisahkan dengan "|":
      ("dosbing|dospem", "dosen pembimbing", "akademik"),
- Huruf besar/kecil tidak berpengaruh ("UNIMUS" = "unimus").
- Boleh lebih dari satu kata: ("matur nuwun", "terima kasih", "jawa").
- Pakai "catatan" kalau istilahnya punya arti ganda / perlu konteks.

KATEGORI yang artinya DIPERLUAS otomatis saat mencari di web dan saat
memilih jalur AI (lihat EXPAND_KATEGORI di kamus.py):
    kampus, daerah, akademik, instansi
Kategori lain (slang, singkatan, jawa, dll) hanya diberikan ke AI sebagai
referensi arti, tidak mengubah teks pertanyaan.

TIPS: masukkan istilah yang biasanya TIDAK dipahami AI (nama kampus/tempat
lokal, singkatan khusus, slang baru, bahasa daerah). Kata yang sudah
umum (yang, gak, udah, dll) tidak perlu, supaya tidak membuang token.
"""

KAMUS = [

    # ==================================================
    # KAMPUS (Semarang & sekitarnya)
    # ==================================================
    ("unimus", "Universitas Muhammadiyah Semarang", "kampus"),
    ("undip", "Universitas Diponegoro (Semarang)", "kampus"),
    ("unnes", "Universitas Negeri Semarang", "kampus"),
    ("udinus", "Universitas Dian Nuswantoro (Semarang)", "kampus"),
    ("unissula", "Universitas Islam Sultan Agung (Semarang)", "kampus"),
    ("uin walisongo", "UIN Walisongo Semarang", "kampus"),
    ("unika|unika soegijapranata", "Universitas Katolik Soegijapranata (Semarang)", "kampus",
     "di konteks Semarang biasanya merujuk ke Soegijapranata"),
    ("usm", "Universitas Semarang", "kampus"),
    ("upgris", "Universitas PGRI Semarang", "kampus"),
    ("polines", "Politeknik Negeri Semarang", "kampus"),
    ("unwahas", "Universitas Wahid Hasyim (Semarang)", "kampus"),
    ("unisbank|stikubank", "Universitas Stikubank (Semarang)", "kampus"),
    ("untag semarang", "Universitas 17 Agustus 1945 Semarang", "kampus"),

    # ==================================================
    # KAMPUS (nasional)
    # ==================================================
    ("ugm", "Universitas Gadjah Mada (Yogyakarta)", "kampus"),
    ("itb", "Institut Teknologi Bandung", "kampus"),
    ("ipb", "Institut Pertanian Bogor (IPB University)", "kampus"),
    ("unair", "Universitas Airlangga (Surabaya)", "kampus"),
    ("unpad", "Universitas Padjadjaran (Bandung)", "kampus"),
    ("uns", "Universitas Sebelas Maret (Surakarta)", "kampus"),
    ("uny", "Universitas Negeri Yogyakarta", "kampus"),
    ("umy", "Universitas Muhammadiyah Yogyakarta", "kampus"),
    ("ump", "Universitas Muhammadiyah Purwokerto", "kampus"),
    ("umk", "Universitas Muria Kudus", "kampus"),
    ("binus", "Bina Nusantara University", "kampus"),

    # ==================================================
    # DAERAH
    # ==================================================
    ("smg", "Semarang", "daerah"),
    ("jateng", "Jawa Tengah", "daerah"),
    ("jatim", "Jawa Timur", "daerah"),
    ("jabar", "Jawa Barat", "daerah"),
    ("diy", "Daerah Istimewa Yogyakarta", "daerah"),
    ("jogja", "Yogyakarta", "daerah"),
    ("jkt", "Jakarta", "daerah"),
    ("jaksel", "Jakarta Selatan", "daerah"),
    ("jakbar", "Jakarta Barat", "daerah"),
    ("jakut", "Jakarta Utara", "daerah"),
    ("jakpus", "Jakarta Pusat", "daerah"),
    ("jaktim", "Jakarta Timur", "daerah"),
    ("tangsel", "Tangerang Selatan", "daerah"),
    ("sby", "Surabaya", "daerah"),
    ("bdg", "Bandung", "daerah"),

    # ==================================================
    # INSTANSI
    # ==================================================
    ("pemkot", "pemerintah kota", "instansi"),
    ("pemprov", "pemerintah provinsi", "instansi"),
    ("dishub", "Dinas Perhubungan", "instansi"),
    ("disdik", "Dinas Pendidikan", "instansi"),
    ("kemenag", "Kementerian Agama", "instansi"),

    # ==================================================
    # AKADEMIK / KAMPUS
    # ==================================================
    ("krs", "Kartu Rencana Studi", "akademik"),
    ("khs", "Kartu Hasil Studi", "akademik"),
    ("ipk", "Indeks Prestasi Kumulatif", "akademik"),
    ("ips", "Indeks Prestasi Semester", "akademik"),
    ("sks", "Satuan Kredit Semester", "akademik"),
    ("kkn", "Kuliah Kerja Nyata", "akademik"),
    ("pkl", "Praktik Kerja Lapangan", "akademik"),
    ("dosbing|dospem", "dosen pembimbing", "akademik"),
    ("dpa", "dosen pembimbing akademik", "akademik"),
    ("maba", "mahasiswa baru", "akademik"),
    ("matkul", "mata kuliah", "akademik"),
    ("uts", "Ujian Tengah Semester", "akademik"),
    ("uas", "Ujian Akhir Semester", "akademik"),
    ("ukt", "Uang Kuliah Tunggal", "akademik"),
    ("pmb", "Penerimaan Mahasiswa Baru", "akademik"),
    ("bem", "Badan Eksekutif Mahasiswa", "akademik"),
    ("hima", "Himpunan Mahasiswa", "akademik"),
    ("ormawa", "organisasi kemahasiswaan", "akademik"),
    ("ukm", "Unit Kegiatan Mahasiswa", "akademik",
     "bisa juga Usaha Kecil dan Menengah, tergantung konteks"),
    ("proker", "program kerja", "akademik"),
    ("lpj", "laporan pertanggungjawaban", "akademik"),
    ("sempro", "seminar proposal", "akademik"),
    ("semhas", "seminar hasil", "akademik"),
    ("yudisium", "penetapan kelulusan mahasiswa sebelum wisuda", "akademik"),
    ("pddikti", "Pangkalan Data Pendidikan Tinggi", "akademik"),
    ("utbk", "Ujian Tulis Berbasis Komputer", "akademik"),
    ("snbt", "Seleksi Nasional Berdasarkan Tes", "akademik"),
    ("snbp", "Seleksi Nasional Berdasarkan Prestasi", "akademik"),

    # ==================================================
    # SLANG ANAK MUDA
    # ==================================================
    ("gabut", "tidak ada kegiatan / bosan", "slang"),
    ("mager", "malas gerak", "slang"),
    ("baper", "bawa perasaan (mudah tersentuh/terbawa emosi)", "slang"),
    ("santuy", "santai", "slang"),
    ("gercep", "gerak cepat", "slang"),
    ("kepo", "ingin tahu urusan orang lain", "slang"),
    ("bucin", "budak cinta (terlalu menuruti pasangan)", "slang"),
    ("gaje", "tidak jelas", "slang"),
    ("mantul", "mantap betul", "slang"),
    ("nolep", "no life (jarang keluar rumah / kurang bersosialisasi)", "slang"),
    ("mabar", "main bareng (game)", "slang"),
    ("kuy|skuy", "ayo / yuk", "slang"),
    ("gas|gaskeun", "ayo, lanjut", "slang",
     "kalau konteksnya kendaraan/memasak, bisa berarti gas sungguhan"),
    ("receh", "humor/lelucon sederhana", "slang"),
    ("halu", "berkhayal / berhalusinasi", "slang"),
    ("gokil", "luar biasa / gila (konotasi positif)", "slang"),
    ("salting", "salah tingkah", "slang"),
    ("pansos", "panjat sosial (cari popularitas lewat orang terkenal)", "slang"),
    ("pdkt", "pendekatan (ke gebetan)", "slang"),
    ("gebetan", "orang yang sedang ditaksir", "slang"),
    ("doi", "dia / pacar", "slang"),
    ("bokap", "ayah", "slang"),
    ("nyokap", "ibu", "slang"),
    ("cuan", "untung / uang", "slang"),
    ("bokek", "tidak punya uang", "slang"),
    ("sultan", "orang yang sangat kaya", "slang"),
    ("ngab", "panggilan akrab (seperti bro/bang)", "slang"),
    ("ambyar", "hancur / patah hati", "slang"),
    ("rungkad", "ambruk / hancur / bangkrut", "slang"),
    ("gacor", "sedang bagus / performa tinggi", "slang",
     "hati-hati: sering dipakai di konteks judi online ('slot gacor')"),
    ("wibu", "penggemar berat budaya Jepang (anime/manga)", "slang"),
    ("spill", "membocorkan / menceritakan", "slang"),
    ("healing", "liburan / menenangkan diri", "slang"),
    ("flexing|flex", "pamer", "slang"),
    ("fomo", "takut ketinggalan tren/momen", "slang"),
    ("red flag", "tanda bahaya pada sifat/hubungan", "slang"),
    ("green flag", "tanda positif pada sifat/hubungan", "slang"),
    ("slay", "tampil keren/memukau", "slang"),
    ("cringe", "memalukan / bikin ngilu", "slang"),
    ("bestie", "sahabat", "slang"),
    ("anjir|njir|bjir", "ekspresi kaget/kesal (kasar ringan)", "slang"),

    # ==================================================
    # SINGKATAN CHAT / MEDSOS
    # ==================================================
    ("gws", "get well soon (semoga cepat sembuh)", "singkatan"),
    ("otw", "on the way (sedang di jalan)", "singkatan"),
    ("btw", "by the way", "singkatan"),
    ("fyi", "for your information", "singkatan"),
    ("asap", "as soon as possible (secepatnya)", "singkatan"),
    ("wfh", "work from home", "singkatan"),
    ("wfo", "work from office", "singkatan"),
    ("ootd", "outfit of the day", "singkatan"),
    ("fyp", "for you page (beranda rekomendasi TikTok)", "singkatan"),
    ("pov", "point of view", "singkatan"),
    ("irl", "in real life", "singkatan"),
    ("tbh", "to be honest", "singkatan"),
    ("idk", "I don't know", "singkatan"),
    ("brb", "be right back", "singkatan"),
    ("afk", "away from keyboard", "singkatan"),
    ("gg", "good game", "singkatan"),
    ("pap", "post a picture (kirim foto)", "singkatan"),
    ("dm", "direct message (pesan pribadi)", "singkatan"),
    ("gc", "group chat", "singkatan"),
    ("ig", "Instagram", "singkatan"),
    ("wa", "WhatsApp", "singkatan"),

    # ==================================================
    # BAHASA JAWA SEHARI-HARI
    # ==================================================
    ("piye", "bagaimana", "jawa"),
    ("ora|ndak", "tidak", "jawa"),
    ("wes", "sudah", "jawa"),
    ("durung", "belum", "jawa"),
    ("opo", "apa", "jawa"),
    ("kowe|sampeyan", "kamu / Anda", "jawa"),
    ("mboh", "tidak tahu", "jawa"),
    ("tenan", "sungguh / benar-benar", "jawa"),
    ("rodo", "agak", "jawa"),
    ("suwi", "lama", "jawa"),
    ("wae", "saja", "jawa"),
    ("gawe", "untuk / membuat", "jawa"),
    ("cah", "anak / teman", "jawa"),
    ("mangan", "makan", "jawa"),
    ("turu", "tidur", "jawa"),
    ("mlaku", "berjalan", "jawa"),
    ("ndang", "cepat / segera", "jawa"),
    ("nggih|inggih", "iya (halus)", "jawa"),
    ("monggo", "silakan", "jawa"),
    ("matur nuwun", "terima kasih", "jawa"),
    ("ngapunten", "maaf", "jawa"),
]
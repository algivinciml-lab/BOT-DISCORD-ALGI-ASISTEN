import asyncio
import audioop
import base64
import hashlib
import io
import json
import logging
import os
import random
import re
import struct
import time
import wave
from collections import deque
from dataclasses import dataclass, field
from threading import Event, Lock

import discord
import edge_tts
import imageio_ffmpeg
from discord.ext import voice_recv
from discord.gateway import DiscordVoiceWebSocket
from discord.voice_state import ConnectionFlowState, VoiceConnectionState
from discord.utils import MISSING
from discord.ext.voice_recv.gateway import hook as voice_recv_gateway_hook

from database.database import (
    get_conversations_by_discord_id,
    get_memories_by_discord_id,
    get_quota_status,
    get_user_by_discord_id,
    increment_daily_chat_count,
    save_conversation_by_discord_id,
)
from services.groq_client import client as groq_client
from services.identity import get_identity_info
from services.profil_bos import get_profil_bos
from services.voice_agent import KonteksAgen, jalankan_agen
from services.waktu import tanggal_hari_ini_str


SAMPLE_RATE = 48_000
CHANNELS = 2
SAMPLE_WIDTH = 2
BYTES_PER_DETIK = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH

# --- Deteksi ucapan (VAD) ---
SILENCE_SECONDS = float(os.getenv("VOICE_SILENCE", "0.55"))           # diam segini lama = giliran user selesai
MAX_UTTERANCE_SECONDS = 15
MIN_VOICED_BYTES = int(BYTES_PER_DETIK * 0.35)   # minimal 0,35 dtk suara asli
SPEECH_RMS_MIN = 250            # batas bawah ambang suara
NOISE_FACTOR = 3.0              # ambang = noise latar x ini (adaptif per orang)
NOISE_MAX = 700
PRE_ROLL_FRAMES = 12            # ~0,25 dtk sebelum bicara ikut direkam
CEK_DIAM_DETIK = 0.2

# --- Menyela (barge-in): user bicara saat Algi bicara -> Algi berhenti ---
BARGE_IN = os.getenv("VOICE_BARGE_IN", "1") != "0"
BARGE_RMS = 900
BARGE_FRAMES = 18               # ~0,36 dtk suara keras berturut-turut
BARGE_PRE_ROLL = 40

# --- Speech to text ---
STT_MODEL = os.getenv("VOICE_STT_MODEL", "whisper-large-v3")   # lebih akurat utk bahasa Indonesia; turbo = lebih cepat
STT_SAMPLE_RATE = 16_000
STT_PROMPT = "Obrolan santai bahasa Indonesia dengan asisten AI bernama Algi."
MAX_NO_SPEECH = 0.6             # segmen dengan peluang "bukan ucapan" > ini dibuang
MIN_LOGPROB_BUANG = -1.3        # terlalu tidak yakin -> dibuang
MIN_LOGPROB_YAKIN = -0.9        # di bawah ini -> Algi minta diulang
MAX_COMPRESSION = 2.4           # teks berulang-ulang = tanda halusinasi
JEDA_MINTA_ULANG = 6            # detik, supaya tidak minta ulang terus-menerus

# --- Akses & sesi ---
TOLAK_DETIK = 30                # member belum verifikasi: audionya diabaikan selama ini
SEPI_MAKS_DETIK = int(os.getenv("VOICE_SEPI_DETIK", "180"))   # tanpa manusia di channel selama ini -> sesi berhenti
CEK_SEPI_DETIK = 10

# --- Text to speech ---
# VOICE_TTS = auto (Gemini dulu, otomatis turun ke Edge kalau gagal/kuota habis)
#           | gemini | edge
TTS_MODE = os.getenv("VOICE_TTS", "auto").lower()
GEMINI_TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")   # cepat: gemini-3.8-flash-lite-tts
GEMINI_TTS_VOICE = os.getenv("GEMINI_TTS_VOICE", "Puck")                  # coba: Achird, Fenrir, Zubenelgenubi, Charon
GEMINI_TTS_TIMEOUT = float(os.getenv("GEMINI_TTS_TIMEOUT", "12"))     # detik per potongan
VOICE_NAME = os.getenv("VOICE_NAME", "id-ID-ArdiNeural")                  # suara cadangan (Edge)
FOLDER_CACHE_SUARA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "voice_cache"
)
TTS_RATE = "+5%"
MAX_TTS_CHARACTERS = 700
PANJANG_AWAL = 110              # potongan pertama pendek -> suara cepat mulai
PANJANG_LANJUT = 220

# --- Agen suara ---
# Konteks yang dikirim ke AI untuk voice dibuat kecil: hemat token Groq
# (batas gratis 8000 token/menit) dan jawaban lebih cepat.
RIWAYAT_VOICE = int(os.getenv("VOICE_RIWAYAT", "6"))
MEMORI_VOICE = int(os.getenv("VOICE_MEMORI", "8"))
AI_TIMEOUT = 45                 # batas tunggu AI (detik)

_EMOSI = "santai senang tertawa heran marah sedih antusias semangat"

log = logging.getLogger(__name__)

# Library voice_recv sangat cerewet (INFO tiap detik soal paket RTCP).
logging.getLogger("discord.ext.voice_recv.reader").setLevel(logging.WARNING)
logging.getLogger("discord.ext.voice_recv.opus").setLevel(logging.ERROR)


class _SaringCryptoError(logging.Filter):
    """Paket DAVE yang gagal didekripsi muncul beruntun; tampilkan sekali per 30 detik."""

    def __init__(self):
        super().__init__()
        self._terakhir = 0.0

    def filter(self, record):
        if "CryptoError" in record.getMessage():
            sekarang = time.monotonic()
            if sekarang - self._terakhir < 30:
                return False
            self._terakhir = sekarang
        return True


logging.getLogger("discord.ext.voice_recv.reader").addFilter(_SaringCryptoError())


class DaveAwareVoiceWebSocket(DiscordVoiceWebSocket):
    async def received_message(self, msg) -> None:
        op = msg.get("op")
        data = msg.get("d") or {}
        state = self._connection
        session = state.dave_session

        if op == self.DAVE_PREPARE_TRANSITION and session is not None:
            transition_id = data["transition_id"]
            protocol_version = data["protocol_version"]
            try:
                session.prepare_transition(transition_id, protocol_version)
            except Exception:
                log.exception(
                    "[VOICE] Gagal mempersiapkan transisi DAVE %s.",
                    transition_id,
                )
                return

            log.info(
                "[VOICE] DAVE transition %s prepared (protocol %s).",
                transition_id,
                protocol_version,
            )
            await super().received_message(msg)
            if transition_id == 0:
                try:
                    executed = session.execute_transition(transition_id)
                except Exception:
                    log.exception(
                        "[VOICE] Gagal menjalankan transisi DAVE awal."
                    )
                    return
                log.info(
                    "[VOICE] Initial DAVE transition executed=%s, ready=%s.",
                    executed,
                    session.ready,
                )
            return

        if op == self.DAVE_EXECUTE_TRANSITION and session is not None:
            transition_id = data["transition_id"]
            await super().received_message(msg)
            try:
                executed = session.execute_transition(transition_id)
            except Exception:
                log.exception(
                    "[VOICE] Gagal menjalankan transisi DAVE %s.",
                    transition_id,
                )
                return

            log.info(
                "[VOICE] DAVE transition %s executed=%s, ready=%s.",
                transition_id,
                executed,
                session.ready,
            )
            return

        await super().received_message(msg)

    async def received_binary_message(self, msg: bytes) -> None:
        state = self._connection
        session = state.dave_session
        op = msg[2] if len(msg) >= 3 else None

        if session is None or op not in (
            self.MLS_ANNOUNCE_COMMIT_TRANSITION,
            self.MLS_WELCOME,
        ):
            await super().received_binary_message(msg)
            return

        if len(msg) < 5:
            log.warning("[VOICE] Paket transisi MLS terlalu pendek; dilewati.")
            return

        transition_id = struct.unpack_from(">H", msg, 3)[0]
        protocol_version = state.dave_protocol_version
        try:
            if op == self.MLS_ANNOUNCE_COMMIT_TRANSITION:
                should_prepare = session.process_commit(msg[5:])
                if should_prepare:
                    session.prepare_transition(transition_id, protocol_version)
            else:
                session.process_welcome(msg[5:])
                session.prepare_transition(transition_id, protocol_version)

            if transition_id != 0:
                state.dave_pending_transitions[transition_id] = protocol_version
                await self.send_transition_ready(transition_id)
        except Exception:
            log.exception(
                "[VOICE] Gagal memproses transisi MLS %s; meminta sinkronisasi ulang.",
                transition_id,
            )
            await state._recover_from_invalid_commit(transition_id)
            return

        log.info(
            "[VOICE] MLS transition %s prepared, protocol=%s, ready=%s.",
            transition_id,
            protocol_version,
            session.ready,
        )


class DaveAwareVoiceConnectionState(VoiceConnectionState):
    async def _connect_websocket(self, resume: bool) -> DiscordVoiceWebSocket:
        seq_ack = -1
        if self.ws is not MISSING:
            seq_ack = self.ws.seq_ack
        websocket = await DaveAwareVoiceWebSocket.from_connection_state(
            self,
            resume=resume,
            hook=self.hook,
            seq_ack=seq_ack,
        )
        self.state = ConnectionFlowState.websocket_connected
        return websocket


class DaveAwareVoiceRecvClient(voice_recv.VoiceRecvClient):
    def create_connection_state(self) -> VoiceConnectionState:
        return DaveAwareVoiceConnectionState(
            self,
            hook=voice_recv_gateway_hook,
        )


def _wav_bytes(pcm: bytes) -> bytes:
    """PCM 48 kHz stereo -> WAV mono 16 kHz (ukuran file ~6x lebih kecil)."""
    usable = len(pcm) - len(pcm) % (CHANNELS * SAMPLE_WIDTH)
    mono = audioop.tomono(pcm[:usable], SAMPLE_WIDTH, 0.5, 0.5)
    kecil, _ = audioop.ratecv(
        mono, SAMPLE_WIDTH, 1, SAMPLE_RATE, STT_SAMPLE_RATE, None
    )
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(SAMPLE_WIDTH)
        wav_file.setframerate(STT_SAMPLE_RATE)
        wav_file.writeframes(kecil)
    return output.getvalue()


def _pcm_rms(pcm: bytes) -> float:
    usable_bytes = len(pcm) - len(pcm) % SAMPLE_WIDTH
    if not usable_bytes:
        return 0
    return audioop.rms(pcm[:usable_bytes], SAMPLE_WIDTH)


class SpeechSink(voice_recv.AudioSink):
    """
    Menangkap suara per orang.
    - Ambang suara ADAPTIF (mengikuti noise mic masing-masing orang).
    - Pre-roll: sepotong suara sebelum bicara ikut direkam, jadi suku kata
      pertama tidak terpotong.
    - write() hanya dipanggil saat ada paket baru, jadi akhir ucapan ditutup
      oleh flush_diam() yang dipanggil timer.
    - Menyela: kalau user bicara keras saat Algi bicara, Algi berhenti.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue):
        super().__init__()
        self.loop = loop
        self.queue = queue
        self.speaking = Event()
        self.lock = Lock()
        self.buffers = {}
        self.preroll = {}
        self.noise = {}
        self.barge = {}
        self.on_barge_in = None
        # Hanya member terverifikasi yang audionya diproses / boleh menyela.
        self.terverifikasi: set[int] = set()
        self.ditolak: dict[int, float] = {}   # user_id -> diabaikan sampai (monotonic)
        self.penanya_id: int | None = None    # member yang sedang dilayani
        self.owner_id: int | None = None
        self._paket_diterima = 0
        self._peringatan_user_none = False

    def wants_opus(self) -> bool:
        return False

    def _ambang(self, user_id: int) -> float:
        return max(SPEECH_RMS_MIN, self.noise.get(user_id, 120.0) * NOISE_FACTOR)

    def _enqueue(self, member: discord.Member, pcm: bytes) -> None:
        if self.queue.full():
            print("[VOICE] Antrian ucapan penuh; satu ucapan dilewati.")
            return
        detik = len(pcm) / BYTES_PER_DETIK
        print(f"[VOICE] Ucapan {member.display_name} ({detik:.1f} dtk) masuk antrean.")
        self.queue.put_nowait((member, pcm))

    def _selesai(self, user_id: int) -> None:
        """Tutup ucapan. Panggil hanya saat memegang self.lock."""
        state = self.buffers.pop(user_id, None)
        if state is None:
            return
        if state["voiced"] >= MIN_VOICED_BYTES:
            self.loop.call_soon_threadsafe(
                self._enqueue, state["member"], bytes(state["pcm"])
            )

    def flush_diam(self) -> None:
        sekarang = time.monotonic()
        with self.lock:
            for user_id, state in list(self.buffers.items()):
                if sekarang - state["last_voice"] >= SILENCE_SECONDS:
                    self._selesai(user_id)

    def kosongkan(self) -> None:
        with self.lock:
            self.buffers.clear()
            self.preroll.clear()
            self.barge.clear()

    def _boleh_menyela(self, user_id: int) -> bool:
        """Hanya member terverifikasi yang sedang dilayani (atau pemilik sesi) yang bisa memotong Algi."""
        if user_id not in self.terverifikasi:
            return False
        return self.penanya_id is None or user_id in (self.penanya_id, self.owner_id)

    def _saat_bot_bicara(self, user, data, rms: float) -> None:
        uid = user.id
        pr = self.preroll.setdefault(uid, deque(maxlen=BARGE_PRE_ROLL))
        pr.append(data.pcm)
        if not BARGE_IN or not self._boleh_menyela(uid):
            return

        n = self.barge.get(uid, 0) + 1 if rms >= BARGE_RMS else 0
        self.barge[uid] = n
        if n < BARGE_FRAMES:
            return

        self.barge[uid] = 0
        awal = b"".join(pr)
        pr.clear()
        now = time.monotonic()
        with self.lock:
            self.buffers[uid] = {
                "member": user, "pcm": bytearray(awal), "started": now,
                "last_voice": now, "voiced": len(awal),
            }
        self.speaking.clear()   # frame berikutnya langsung direkam sebagai ucapan baru
        if self.on_barge_in:
            self.loop.call_soon_threadsafe(self.on_barge_in)

    def write(self, user, data: voice_recv.VoiceData) -> None:
        self._paket_diterima += 1
        if self._paket_diterima == 1:
            print("[VOICE] Paket audio pertama diterima (penerimaan suara berfungsi).")

        if user is None:
            if not self._peringatan_user_none:
                self._peringatan_user_none = True
                print("[VOICE] Ada audio dari pengguna yang belum dikenali (user=None); dilewati.")
            return
        if user.bot or not data.pcm:
            return

        batas = self.ditolak.get(user.id)
        if batas is not None:
            if time.monotonic() < batas:
                return   # belum terverifikasi: audio tidak direkam sama sekali
            self.ditolak.pop(user.id, None)

        rms = _pcm_rms(data.pcm)
        if self.speaking.is_set():
            self._saat_bot_bicara(user, data, rms)
            return

        uid = user.id
        now = time.monotonic()
        with self.lock:
            state = self.buffers.get(uid)

            if rms < self._ambang(uid):
                if state is None:
                    # diam: pelajari noise latar + simpan sebagai pre-roll
                    lama = self.noise.get(uid, 120.0)
                    self.noise[uid] = min(NOISE_MAX, lama * 0.95 + rms * 0.05)
                    self.preroll.setdefault(
                        uid, deque(maxlen=PRE_ROLL_FRAMES)
                    ).append(data.pcm)
                elif now - state["last_voice"] < SILENCE_SECONDS:
                    state["pcm"].extend(data.pcm)   # jeda napas tetap ikut
                return

            if state is None:
                pr = self.preroll.pop(uid, None)
                awal = b"".join(pr) if pr else b""
                state = {
                    "member": user, "pcm": bytearray(awal), "started": now,
                    "last_voice": now, "voiced": 0,
                }
                self.buffers[uid] = state

            state["pcm"].extend(data.pcm)
            state["voiced"] += len(data.pcm)
            state["last_voice"] = now
            if now - state["started"] >= MAX_UTTERANCE_SECONDS:
                self._selesai(uid)

    def cleanup(self) -> None:
        self.kosongkan()


@dataclass
class VoiceSession:
    voice_client: voice_recv.VoiceRecvClient
    text_channel: discord.abc.Messageable
    owner_id: int
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=10))
    sink: SpeechSink | None = None
    worker: asyncio.Task | None = None
    watcher: asyncio.Task | None = None
    sepi: asyncio.Task | None = None
    guild_id: int = 0
    warned_users: set = field(default_factory=set)   # (user_id, jenis)
    last_ulang: dict[int, float] = field(default_factory=dict)
    interrupted: bool = False


SESSIONS: dict[int, VoiceSession] = {}


def voice_runtime_error() -> str | None:
    from discord import voice_client as discord_voice_client
    from discord import voice_state as discord_voice_state

    if not discord_voice_client.has_nacl:
        return "Dependensi PyNaCl untuk koneksi voice belum bisa dimuat."

    if not discord_voice_state.has_dave:
        try:
            import davey  # noqa: F401
        except ImportError as error:
            print(f"[VOICE] Modul davey gagal dimuat: {error}")
            return (
                "Windows memblokir library native `davey` yang dibutuhkan "
                "Discord untuk voice. Minta administrator mengizinkan "
                "komponen `davey` pada virtual environment bot, lalu "
                "restart bot."
            )
        return "Library `davey` belum aktif. Restart bot setelah instalasi."

    return None


def _barge_in(session: VoiceSession) -> None:
    """Dipanggil di event loop saat user menyela Algi."""
    session.interrupted = True
    try:
        session.voice_client.stop()
    except Exception:
        pass
    print("[VOICE] User menyela, Algi berhenti bicara.")


def _anggota_terverifikasi(voice_client, owner_id: int) -> set[int]:
    """Member (bukan bot) di voice channel yang sudah verifikasi; dasar izin menyela."""
    hasil = {owner_id}
    channel = getattr(voice_client, "channel", None)
    for m in getattr(channel, "members", None) or []:
        if m.bot:
            continue
        try:
            user = get_user_by_discord_id(str(m.id))
        except Exception:
            continue
        if user and user["verified"] == 1:
            hasil.add(m.id)
    return hasil


def start_session(
    guild_id: int,
    voice_client: voice_recv.VoiceRecvClient,
    text_channel: discord.abc.Messageable,
    owner_id: int,
) -> VoiceSession:
    session = VoiceSession(
        voice_client=voice_client,
        text_channel=text_channel,
        owner_id=owner_id,
        guild_id=guild_id,
    )
    session.sink = SpeechSink(asyncio.get_running_loop(), session.queue)
    session.sink.on_barge_in = lambda: _barge_in(session)
    session.sink.owner_id = owner_id
    session.sink.terverifikasi = _anggota_terverifikasi(voice_client, owner_id)
    global _filler_tugas
    if not FILLER and (_filler_tugas is None or _filler_tugas.done()):
        _filler_tugas = asyncio.create_task(_siapkan_filler())
    session.worker = asyncio.create_task(_process_queue(session))
    session.watcher = asyncio.create_task(_pantau_diam(session))
    session.sepi = asyncio.create_task(_pantau_sepi(session))
    try:
        voice_client.listen(session.sink)
    except Exception:
        session.worker.cancel()
        session.watcher.cancel()
        session.sepi.cancel()
        raise
    SESSIONS[guild_id] = session
    return session


async def stop_session(guild_id: int) -> bool:
    session = SESSIONS.pop(guild_id, None)
    if session is None:
        return False

    session.voice_client.stop()
    for tugas in (session.watcher, session.sepi, session.worker):
        if tugas:
            tugas.cancel()
            try:
                await tugas
            except asyncio.CancelledError:
                pass
    if session.voice_client.is_connected():
        await session.voice_client.disconnect(force=True)
    return True


# ==========================================
# SPEECH TO TEXT + PENYARING HALUSINASI
# ==========================================

# Kalimat "hantu" yang sering dikarang Whisper dari noise/diam.
_HALUSINASI = (
    "terima kasih telah menonton", "terima kasih sudah menonton",
    "terima kasih atas perhatiannya", "sampai jumpa di video",
    "jangan lupa subscribe", "like dan subscribe", "subtitle", "subtitles",
    "amara.org", "thanks for watching", "thank you for watching",
    "diterjemahkan oleh", "tim penerjemah", "www.", ".com",
    "obrolan santai bahasa indonesia", "asisten ai bernama algi",
)


_GUMAMAN = frozenset("hmm hm hmmm em ehm eh uh um ah oh mm mmm".split())


def _ambil(obj, kunci, default=None):
    if isinstance(obj, dict):
        return obj.get(kunci, default)
    return getattr(obj, kunci, default)


def _saring_teks(teks: str, durasi: float) -> str:
    """Return teks bersih, atau "" kalau terlihat seperti halusinasi/noise."""
    t = re.sub(r"\s+", " ", teks or "").strip()
    rendah = t.lower()

    if len(re.sub(r"\W", "", rendah)) < 3:
        return ""
    if any(p in rendah for p in _HALUSINASI):
        return ""

    kata = re.findall(r"\w+", rendah)
    if len(kata) >= 4 and max(kata.count(k) for k in set(kata)) / len(kata) > 0.6:
        return ""   # "ya ya ya ya ya" / "hmm hmm hmm" = noise
    polos = rendah.strip(" .!?,")
    if polos == "terima kasih" and durasi < 1.2:
        return ""
    if polos in _GUMAMAN:
        return ""   # "hmm", "eh", "em" saja bukan pertanyaan
    return t


async def _transcribe(pcm: bytes) -> tuple[str, str]:
    """
    Return (teks, status):
      "ok"           teks jelas dan yakin
      "ragu"         ada teks tapi Whisper sendiri ragu   -> minta diulang
      "tidak_jelas"  jelas ada orang bicara tapi tidak bisa dipahami -> minta diulang
      "bukan_ucapan" noise/halusinasi (ketikan, klik)      -> abaikan diam-diam
    """
    durasi = len(pcm) / BYTES_PER_DETIK
    hasil = await asyncio.to_thread(
        groq_client.audio.transcriptions.create,
        model=STT_MODEL,
        file=("voice.wav", _wav_bytes(pcm), "audio/wav"),
        language="id",
        response_format="verbose_json",
        temperature=0.0,
        prompt=STT_PROMPT,
        timeout=30,
    )

    segmen = None if isinstance(hasil, str) else _ambil(hasil, "segments")
    if not segmen:
        teks = hasil if isinstance(hasil, str) else (_ambil(hasil, "text", "") or "")
        teks = _saring_teks(teks, durasi)
        return teks, ("ok" if teks else "bukan_ucapan")

    dipakai, terendah, tidak_jelas = [], 0.0, False
    for seg in segmen:
        nsp = _ambil(seg, "no_speech_prob", 0.0) or 0.0
        lp = _ambil(seg, "avg_logprob", 0.0) or 0.0
        cr = _ambil(seg, "compression_ratio", 0.0) or 0.0
        if nsp > MAX_NO_SPEECH:
            print(f"[VOICE] Segmen dibuang: bukan ucapan (nsp={nsp:.2f}).")
            continue
        if lp < MIN_LOGPROB_BUANG or cr > MAX_COMPRESSION:
            print(f"[VOICE] Segmen dibuang: tidak jelas (lp={lp:.2f}, cr={cr:.2f}).")
            tidak_jelas = True
            continue
        dipakai.append((_ambil(seg, "text", "") or "").strip())
        terendah = min(terendah, lp)

    teks = _saring_teks(" ".join(t for t in dipakai if t), durasi)
    if teks:
        return teks, ("ok" if terendah >= MIN_LOGPROB_YAKIN else "ragu")
    return "", ("tidak_jelas" if tidak_jelas else "bukan_ucapan")


# ==========================================
# EMOSI + TEXT TO SPEECH
# ==========================================
# Edge TTS gratis hanya mengizinkan rate/pitch/volume (tanpa SSML emosi), jadi
# "emosi" dibuat dari kombinasi ketiganya per kalimat. Tag [emosi] dari AI
# menentukan nadanya.

EMOSI = {
    #            rate    pitch    volume
    "santai":   ("+4%",  "+0Hz",  "+0%"),
    "senang":   ("+10%", "+8Hz",  "+5%"),
    "antusias": ("+14%", "+12Hz", "+10%"),
    "semangat": ("+14%", "+12Hz", "+10%"),
    "tertawa":  ("+12%", "+14Hz", "+8%"),
    "heran":    ("+2%",  "+18Hz", "+5%"),
    "marah":    ("+12%", "-5Hz",  "+22%"),
    "sedih":    ("-14%", "-9Hz",  "-12%"),
    "ragu":     ("-6%",  "+4Hz",  "-3%"),
}

_POLA_TAG = re.compile(r"\[\s*(" + "|".join(EMOSI) + r")\s*\]", re.IGNORECASE)
_POLA_KODE = re.compile(r"```.*?```", re.DOTALL)
_POLA_URL = re.compile(r"https?://\S+")
_POLA_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF☀-➿️‍]|<a?:\\w+:\\d+>"
)
_POLA_TAWA = re.compile(
    r"\b(?:w+k+(?:w+k*)*|(?:ha){2,}h?|(?:he){2,}h?|(?:hi){2,}h?|(?:wk)+w?)\b",
    re.IGNORECASE,
)


def _buang_tag(teks: str) -> str:
    """Hapus tag emosi supaya tidak ikut tampil di chat / tersimpan."""
    teks = _POLA_TAG.sub("", teks or "")
    teks = re.sub(r"[ \t]{2,}", " ", teks)
    return re.sub(r"[ \t]+\n", "\n", teks).strip()


def _emosi_otomatis(kalimat: str) -> str:
    """Tebakan emosi kalau AI lupa memberi tag."""
    k = kalimat.lower()
    if _POLA_TAWA.search(k):
        return "tertawa"
    if re.search(r"\b(hah|loh|lho|wah|astaga|serius)\b", k) or "?!" in k:
        return "heran"
    if k.rstrip().endswith("!"):
        return "senang"
    return "santai"


def _siap_diucapkan(teks: str) -> str:
    teks = _POLA_URL.sub(" ", _POLA_KODE.sub(" ", teks))
    teks = _POLA_EMOJI.sub("", teks)
    teks = _POLA_TAWA.sub("ha ha ha", teks)   # "wkwk" dibaca huruf per huruf kalau dibiarkan
    teks = re.sub(r"[*_`~>#|\[\]]", "", teks)
    return re.sub(r"\s+", " ", teks).strip()


def _segmen_emosi(raw: str) -> list[tuple[str, str]]:
    """'[heran] Hah? [tertawa] Haha.' -> [('heran','Hah?'), ('tertawa','Haha.')], dipecah per kalimat."""
    raw = _POLA_URL.sub(" ", _POLA_KODE.sub(" ", raw or ""))
    hasil, emosi, total = [], None, 0
    for bagian in _POLA_TAG.split(raw):
        if bagian.lower() in EMOSI:
            emosi = bagian.lower()
            continue
        for kalimat in re.split(r"(?<=[.!?])\s+", bagian):
            bersih = _siap_diucapkan(kalimat)
            if len(re.sub(r"\W", "", bersih)) < 2:
                continue
            if total + len(bersih) > MAX_TTS_CHARACTERS:
                return hasil
            total += len(bersih)
            hasil.append((emosi or _emosi_otomatis(bersih), bersih))
        emosi = None   # tag hanya berlaku untuk teks tepat sesudahnya
    return hasil


def _susun_potongan(segmen: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Gabungkan kalimat berurutan beremosi sama; potongan pertama dibuat pendek agar cepat mulai."""
    hasil: list[tuple[str, str]] = []
    for emosi, teks in segmen:
        batas = PANJANG_AWAL if not hasil else PANJANG_LANJUT
        if hasil and hasil[-1][0] == emosi and len(hasil[-1][1]) + 1 + len(teks) <= batas:
            hasil[-1] = (emosi, f"{hasil[-1][1]} {teks}")
        else:
            hasil.append((emosi, teks))
    return hasil


_gemini_client = None
_gemini_mati_sampai = 0.0   # diisi ulang dari disk di bawah
_gemini_gagal = 0   # gagal beruntun -> jeda makin lama (15, 30, 60, 120 dtk)
_mesin_terakhir = None

# Gaya bicara Gemini per emosi. Sesuai dokumentasi Gemini 3.8 TTS: `style` dibuat
# SINGKAT (tanpa umur/gender/aksen; itu sifat suara, bukan gaya). Identitas suara
# dibawa oleh GEMINI_TTS_VOICE, jadi suara tidak "melayang" antar kalimat.
_GAYA_DASAR = "casual, friendly"
_GAYA_GEMINI = {
    "santai": _GAYA_DASAR, "senang": "cheerful and warm",
    "antusias": "excited and energetic", "semangat": "excited and energetic",
    "tertawa": "amused, laughing softly", "heran": "surprised",
    "marah": "irritated, firm", "sedih": "sad, soft and slow",
    "ragu": "hesitant, apologetic",
}


def _kunci_gemini() -> str | None:
    for nama in ("GEMINI_TTS_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        if os.getenv(nama):
            return os.getenv(nama)
    return None


def _gemini_aktif() -> bool:
    return (
        TTS_MODE in ("auto", "gemini")
        and time.monotonic() >= _gemini_mati_sampai
        and bool(_kunci_gemini())
    )


_FILE_JEDA_GEMINI = os.path.join(FOLDER_CACHE_SUARA, "gemini_jeda.json")
JEDA_GEMINI_MAKS = 6 * 3600   # kuota harian: tunggu sesuai saran Google, tapi maksimal segini


def _sidik_gemini() -> str:
    """Sidik model+API key: jeda yang tersimpan tidak berlaku kalau salah satunya diganti."""
    return hashlib.sha1(f"{GEMINI_TTS_MODEL}|{_kunci_gemini() or ''}".encode()).hexdigest()[:12]


def _muat_jeda_gemini() -> float:
    """Jeda kuota yang tersimpan, supaya restart bot tidak mengulang panggilan yang pasti ditolak."""
    try:
        with open(_FILE_JEDA_GEMINI, encoding="utf-8") as f:
            data = json.load(f)
        sisa = float(data["sampai"]) - time.time()
        if data.get("sidik") != _sidik_gemini() or sisa <= 0:
            return 0.0
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0
    return time.monotonic() + sisa


def _simpan_jeda_gemini(detik: float) -> None:
    try:
        os.makedirs(FOLDER_CACHE_SUARA, exist_ok=True)
        with open(_FILE_JEDA_GEMINI, "w", encoding="utf-8") as f:
            json.dump({"sampai": time.time() + detik, "sidik": _sidik_gemini()}, f)
    except OSError:
        pass


def _hapus_jeda_gemini() -> None:
    try:
        os.remove(_FILE_JEDA_GEMINI)
    except OSError:
        pass


def _jeda_dari_galat(pesan: str) -> float | None:
    """Ambil saran tunggu dari galat 429 Google (retryDelay '29774s' / 'retry in 8h16m14s')."""
    m = re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", pesan)
    if m:
        return float(m.group(1))
    m = re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?(\d+(?:\.\d+)?)s", pesan)
    if m:
        jam, menit, detik = m.groups()
        return int(jam or 0) * 3600 + int(menit or 0) * 60 + float(detik)
    return None


def _durasi(detik: float) -> str:
    detik = int(detik)
    jam, sisa = divmod(detik, 3600)
    menit = sisa // 60
    if jam:
        return f"{jam} jam {menit} menit"
    return f"{menit} menit" if menit else f"{detik} detik"


_gemini_mati_sampai = _muat_jeda_gemini()


def deskripsi_tts() -> str:
    """Kalimat untuk pemberitahuan privasi: ke mana teks jawaban dikirim untuk dijadikan suara."""
    if TTS_MODE == "edge" or not _kunci_gemini():
        return "Teks jawaban dikirim ke Microsoft Edge TTS untuk dijadikan suara."
    if TTS_MODE == "gemini":
        return "Teks jawaban dikirim ke Gemini (Google) untuk dijadikan suara."
    return (
        "Teks jawaban dikirim ke Gemini (Google) untuk dijadikan suara, "
        "dengan Microsoft Edge TTS sebagai cadangan."
    )


GEMINI_SAMPLE_RATE = 24_000   # keluaran PCM Gemini TTS: 24 kHz, mono, 16-bit


def _pastikan_wav(data) -> bytes:
    """Gemini 3.8 TTS mengembalikan WAV utuh; kalau ternyata PCM mentah, dibungkus jadi WAV."""
    if isinstance(data, str):
        data = base64.b64decode(data)
    data = bytes(data or b"")
    if not data or data[:4] == b"RIFF":
        return data
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(SAMPLE_WIDTH)
        wav_file.setframerate(GEMINI_SAMPLE_RATE)
        wav_file.writeframes(data[: len(data) - len(data) % SAMPLE_WIDTH])
    return output.getvalue()


def _synth_gemini_sync(text: str, emosi: str) -> bytes:
    """Gemini 3.8 TTS lewat models.generate_content (sesuai dokumentasi resmi)."""
    global _gemini_client
    from google import genai

    if _gemini_client is None:
        _gemini_client = genai.Client(
            api_key=_kunci_gemini(),
            http_options={"timeout": int(GEMINI_TTS_TIMEOUT * 1000)},
        )

    teks = text.replace("ha ha ha", "<laugh>")   # tawa sungguhan, bukan dieja
    hasil = _gemini_client.models.generate_content(
        model=GEMINI_TTS_MODEL,
        contents=[{
            "role": "user",
            "parts": [{
                "text": teks,
                "speech_metadata": {"style": _GAYA_GEMINI.get(emosi, _GAYA_DASAR)},
            }],
        }],
        config={
            "response_modalities": ["AUDIO"],
            "speech_config": {"voice_config": {"voice": GEMINI_TTS_VOICE}},
        },
    )

    try:
        data = hasil.candidates[0].content.parts[0].inline_data.data
    except (AttributeError, IndexError, TypeError):
        alasan = getattr(getattr(hasil, "prompt_feedback", None), "block_reason", None)
        raise RuntimeError(f"Gemini TTS tidak mengembalikan audio (block_reason={alasan}).") from None

    audio = _pastikan_wav(data)
    if not audio:
        raise RuntimeError("Gemini TTS mengembalikan audio kosong.")
    return audio


async def _synth_edge(text: str, emosi: str) -> bytes:
    rate, pitch, volume = EMOSI.get(emosi, EMOSI["santai"])
    communicator = edge_tts.Communicate(
        text, VOICE_NAME, rate=rate, pitch=pitch, volume=volume
    )
    audio = bytearray()
    async with asyncio.timeout(30):
        async for chunk in communicator.stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
    if not audio:
        raise RuntimeError("Edge TTS tidak menghasilkan audio.")
    return bytes(audio)


async def _synth_mesin(text: str, emosi: str) -> tuple[bytes, str]:
    """Gemini kalau tersedia, otomatis turun ke Edge kalau gagal. Return (audio, nama_mesin)."""
    global _gemini_mati_sampai, _mesin_terakhir, _gemini_gagal

    if _gemini_aktif():
        mulai = time.monotonic()
        try:
            audio = await asyncio.wait_for(
                asyncio.to_thread(_synth_gemini_sync, text, emosi),
                timeout=GEMINI_TTS_TIMEOUT,
            )
            if audio:
                print(f"[VOICE] Gemini TTS {time.monotonic() - mulai:.1f} dtk ({len(text)} huruf).")
                if _mesin_terakhir != "gemini":
                    print(f"[VOICE] Mesin suara: Gemini ({GEMINI_TTS_MODEL}, {GEMINI_TTS_VOICE}).")
                    _hapus_jeda_gemini()
                    _mesin_terakhir = "gemini"
                _gemini_gagal = 0
                return audio, "gemini"
        except Exception as error:
            pesan = str(error)
            _gemini_gagal += 1
            jeda_dasar = min(15 * 2 ** (_gemini_gagal - 1), 120)
            kuota = False
            if isinstance(error, (asyncio.TimeoutError, TimeoutError)):
                jeda, ket = jeda_dasar, f"timeout {GEMINI_TTS_TIMEOUT:.0f} dtk, dicoba lagi {jeda_dasar} dtk lagi"
            elif "429" in pesan or "RESOURCE_EXHAUSTED" in pesan:
                kuota = True
                harian = "PerDay" in pesan or "per day" in pesan.lower()
                saran = _jeda_dari_galat(pesan)
                jeda = min(max(saran, 30), JEDA_GEMINI_MAKS) if saran else 300
                if harian:
                    ket = (
                        f"kuota harian habis (free tier), dicoba lagi {_durasi(jeda)} lagi. "
                        "Aktifkan billing di Google AI Studio atau set VOICE_TTS=edge"
                    )
                else:
                    ket = f"batas kuota/kecepatan tercapai, dicoba lagi {_durasi(jeda)} lagi"
            elif isinstance(error, (AttributeError, ImportError)) or "404" in pesan or "NOT_FOUND" in pesan:
                jeda, ket = 900, "cek GEMINI_TTS_MODEL dan jalankan `pip install -U google-genai`"
            elif "401" in pesan or "403" in pesan or "PERMISSION_DENIED" in pesan or "API key" in pesan:
                jeda, ket = 900, "cek GEMINI_API_KEY dan akses API-nya"
            elif "400" in pesan or "INVALID_ARGUMENT" in pesan or "validation" in pesan.lower():
                jeda, ket = 600, "parameter ditolak; cek GEMINI_TTS_VOICE, GEMINI_TTS_MODEL, dan versi google-genai"
            else:
                jeda, ket = jeda_dasar, f"dicoba lagi {jeda_dasar} dtk lagi"
            _gemini_mati_sampai = time.monotonic() + jeda
            if kuota:
                if jeda >= 600:
                    _simpan_jeda_gemini(jeda)   # restart bot tidak mengulang panggilan yang pasti ditolak
                print(f"[VOICE] Gemini TTS kena batas kuota -> pakai Edge ({ket}).")
            else:
                print(
                    f"[VOICE] Gemini TTS gagal ({type(error).__name__}): "
                    f"{pesan[:400] or '-'} -> pakai Edge sementara ({ket})."
                )
                if _gemini_gagal == 1:
                    log.warning("[VOICE] Detail galat Gemini TTS (pertama):", exc_info=error)
    elif TTS_MODE in ("auto", "gemini") and not _kunci_gemini() and _mesin_terakhir is None:
        print("[VOICE] Kunci Gemini tidak ditemukan (GEMINI_API_KEY / GOOGLE_API_KEY); pakai suara Edge.")

    audio = await _synth_edge(text, emosi)
    if _mesin_terakhir != "edge":
        print("[VOICE] Mesin suara: Edge TTS.")
        _mesin_terakhir = "edge"
    return audio, "edge"


async def _synthesize(text: str, emosi: str = "santai") -> bytes:
    return (await _synth_mesin(text, emosi))[0]


def _jalur_cache(mesin: str, text: str, emosi: str) -> str:
    voice = GEMINI_TTS_VOICE if mesin == "gemini" else VOICE_NAME
    model = GEMINI_TTS_MODEL if mesin == "gemini" else ""
    kunci = hashlib.sha1(f"{mesin}|{model}|{voice}|{emosi}|{text}".encode()).hexdigest()[:20]
    return os.path.join(FOLDER_CACHE_SUARA, f"{mesin}_{kunci}.bin")


async def _synthesize_cache(text: str, emosi: str) -> bytes:
    """Untuk kalimat tetap (suara pengisi): dibuat sekali, disimpan di disk, dipakai selamanya."""
    urutan = (["gemini"] if _gemini_aktif() else []) + ["edge"]
    for mesin in urutan:
        jalur = _jalur_cache(mesin, text, emosi)
        if os.path.exists(jalur):
            with open(jalur, "rb") as f:
                return f.read()

    audio, mesin = await _synth_mesin(text, emosi)
    try:
        os.makedirs(FOLDER_CACHE_SUARA, exist_ok=True)
        with open(_jalur_cache(mesin, text, emosi), "wb") as f:
            f.write(audio)
    except OSError as error:
        print(f"[VOICE] Gagal menyimpan cache suara: {error}")
    return audio


def _opsi_format(audio: bytes) -> dict:
    """Beri tahu FFmpeg format audionya supaya tidak perlu menebak (mulai putar lebih cepat)."""
    if audio[:4] == b"RIFF":
        fmt = "wav"
    elif audio[:3] == b"ID3" or (len(audio) > 1 and audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0):
        fmt = "mp3"
    else:
        return {}
    return {"before_options": f"-f {fmt}"}


async def _putar(session: VoiceSession, audio: bytes) -> None:
    source = discord.FFmpegPCMAudio(
        io.BytesIO(audio),
        executable=imageio_ffmpeg.get_ffmpeg_exe(),
        pipe=True,
        options="-vn",
        **_opsi_format(audio),
    )
    loop = asyncio.get_running_loop()
    selesai = loop.create_future()

    def after_playback(error):
        def tandai():
            if selesai.done():
                return
            if error:
                selesai.set_exception(error)
            else:
                selesai.set_result(None)
        loop.call_soon_threadsafe(tandai)

    if not session.voice_client.is_connected():
        source.cleanup()
        raise RuntimeError("Bot sudah tidak terhubung ke voice channel.")

    session.voice_client.play(source, after=after_playback)
    await asyncio.wait_for(selesai, timeout=60)


async def _speak(session: VoiceSession, text: str) -> None:
    """Bicara per potongan beremosi; potongan berikutnya disiapkan saat yang sekarang diputar."""
    potongan = _susun_potongan(_segmen_emosi(text))
    if not potongan:
        raise RuntimeError("Tidak ada teks yang bisa dibacakan.")

    session.interrupted = False
    antrean: asyncio.Queue = asyncio.Queue(maxsize=2)
    galat: list[Exception] = []

    async def produsen():
        try:
            for emosi, teks in potongan:
                if session.interrupted:
                    break
                await antrean.put(await _synthesize(teks, emosi))
        except Exception as error:
            galat.append(error)
        finally:
            await antrean.put(None)

    tugas = asyncio.create_task(produsen())
    session.sink.speaking.set()
    diputar = 0
    try:
        while True:
            audio = await antrean.get()
            if audio is None:
                break
            if session.interrupted:
                continue
            await _putar(session, audio)
            diputar += 1
    finally:
        tugas.cancel()
        if session.voice_client.is_playing():
            session.voice_client.stop()
        if not session.interrupted:
            session.sink.kosongkan()
        session.sink.speaking.clear()

    if galat and diputar == 0:
        raise galat[0]


async def _speak_aman(session: VoiceSession, text: str) -> None:
    try:
        await _speak(session, text)
    except Exception as error:
        print(f"[VOICE] TTS/playback gagal ({type(error).__name__}): {error}")


# ==========================================
# SUARA PENGISI ("eee...", "oke bos, bentar ya")
# ==========================================
# Dibuat SEKALI di awal lalu dipakai ulang, jadi bisa diputar seketika.

_FILLER_TEKS = {
    "ulang": [
        (
            "ragu",
            "Maaf bro, tadi gue kurang denger. Suara lu kurang jelas, bisa ulangi?",
        ),
        ("santai", "Bentar bro, tadi kurang jelas. Bisa ulangin lagi?"),
        ("heran", "Hah? Maaf bro, suara lu putus-putus tadi. Coba ulangi dong."),
    ],
}
FILLER: dict[str, list[bytes]] = {}
_filler_tugas: asyncio.Task | None = None
_sibuk = 0   # jumlah ucapan yang sedang diproses; pembuatan suara pengisi mengalah


async def _siapkan_filler() -> None:
    for kategori, daftar in _FILLER_TEKS.items():
        audio = []
        for emosi, teks in daftar:
            while _sibuk:                       # jangan rebutan dengan jawaban sungguhan
                await asyncio.sleep(1)
            try:
                audio.append(await _synthesize_cache(teks, emosi))
            except Exception as error:
                print(f"[VOICE] Gagal menyiapkan suara pengisi: {error}")
        if audio:
            FILLER[kategori] = audio
    print(f"[VOICE] Suara pengisi siap ({sum(len(v) for v in FILLER.values())} klip).")


async def _filler(session: VoiceSession, kategori: str) -> None:
    daftar = FILLER.get(kategori)
    if not daftar or session.sink.speaking.is_set():
        return
    session.interrupted = False
    session.sink.speaking.set()
    try:
        await _putar(session, random.choice(daftar))
    except Exception as error:
        print(f"[VOICE] Suara pengisi gagal: {error}")
    finally:
        if session.voice_client.is_playing():
            session.voice_client.stop()
        session.sink.speaking.clear()


# ==========================================
# AGEN SUARA: AI STREAMING + TOOL
# ==========================================
# Kalimat dari AI langsung diubah jadi suara satu per satu (sintesis
# paralel, putar berurutan), jadi Algi mulai bicara sebelum AI selesai
# menulis. Fitur bot (kuis, lirik, link, gambar, ...) dipanggil AI lewat
# tool di services/voice_agent.py.

MAKS_SINTESIS_PARALEL = 3
PANJANG_BILAS = 120     # gabungan kalimat dikirim ke TTS kalau sudah sepanjang ini


class _StreamBicara:
    """Kalimat (streaming) -> suara. Sintesis paralel, pemutaran berurutan."""

    def __init__(self, session: VoiceSession, t0: float):
        self.session = session
        self.t0 = t0
        self.urut: asyncio.Queue = asyncio.Queue()
        self.sem = asyncio.Semaphore(MAKS_SINTESIS_PARALEL)
        self.tugas: list[asyncio.Future] = []
        self.buf_emosi: str | None = None
        self.buf_teks = ""
        self.kirim_pertama = False
        self.total = 0
        self.kalimat = 0
        self.ada_ucapan = False
        self.diputar = 0
        self.pemutar: asyncio.Task | None = None
        self.t_agen = time.monotonic()           # AI mulai bekerja
        self.t_kalimat: float | None = None      # kalimat pertama dari AI tiba
        self.dur_tts_pertama: float | None = None

    def mulai(self) -> None:
        self.pemutar = asyncio.create_task(self._putar_semua())

    async def tambah(self, mentah: str) -> None:
        """Terima satu kalimat mentah dari AI (boleh berisi tag emosi)."""
        for emosi, teks in _segmen_emosi(mentah):
            if self.total + len(teks) > MAX_TTS_CHARACTERS:
                return
            self.total += len(teks)
            self.kalimat += 1
            if self.t_kalimat is None:
                self.t_kalimat = time.monotonic()
            self._masukkan(emosi, teks)

    def _masukkan(self, emosi: str, teks: str) -> None:
        # Kalimat pertama langsung disintesis supaya suara cepat mulai.
        if not self.kirim_pertama:
            self.kirim_pertama = True
            self._kirim(emosi, teks)
            return
        if self.buf_teks and (
            self.buf_emosi != emosi
            or len(self.buf_teks) + 1 + len(teks) > PANJANG_LANJUT
        ):
            self._bilas()
        self.buf_emosi = emosi
        self.buf_teks = f"{self.buf_teks} {teks}".strip()
        if len(self.buf_teks) >= PANJANG_BILAS:
            self._bilas()

    def _bilas(self) -> None:
        if self.buf_teks:
            self._kirim(self.buf_emosi or "santai", self.buf_teks)
        self.buf_emosi, self.buf_teks = None, ""

    def _kirim(self, emosi: str, teks: str) -> None:
        self.ada_ucapan = True

        async def buat() -> bytes:
            async with self.sem:
                mulai = time.monotonic()
                audio = await _synthesize(teks, emosi)
                if self.dur_tts_pertama is None:
                    self.dur_tts_pertama = time.monotonic() - mulai
                return audio

        tugas = asyncio.ensure_future(buat())
        self.tugas.append(tugas)
        self.urut.put_nowait(tugas)

    async def selesai(self) -> None:
        self._bilas()
        self.urut.put_nowait(None)
        if self.pemutar:
            await self.pemutar

    def _basi(self) -> bool:
        s = self.session
        return s.interrupted or not s.queue.empty()   # user menyela / sudah bicara lagi

    async def _putar_semua(self) -> None:
        s = self.session
        mulai = False
        try:
            while True:
                tugas = await self.urut.get()
                if tugas is None:
                    break
                if self._basi():
                    tugas.cancel()
                    continue
                try:
                    audio = await tugas
                except asyncio.CancelledError:
                    continue
                except Exception as error:
                    print(f"[VOICE] Sintesis suara gagal ({type(error).__name__}): {error}")
                    continue
                if self._basi():
                    continue
                if not mulai:
                    mulai = True
                    s.sink.speaking.set()
                    total = time.monotonic() - self.t0
                    stt = self.t_agen - self.t0
                    ai = (self.t_kalimat - self.t_agen) if self.t_kalimat else 0.0
                    tts = self.dur_tts_pertama or 0.0
                    print(
                        f"[VOICE] Suara pertama mulai {total:.1f} dtk setelah ucapan diterima "
                        f"(stt {stt:.1f} + AI->kalimat pertama {ai:.1f} + sintesis {tts:.1f} "
                        f"+ lainnya {max(total - stt - ai - tts, 0):.1f} dtk)."
                    )
                try:
                    await _putar(s, audio)
                    self.diputar += 1
                except Exception as error:
                    print(f"[VOICE] Pemutaran gagal ({type(error).__name__}): {error}")
        finally:
            for tugas in self.tugas:
                if not tugas.done():
                    tugas.cancel()
            if s.voice_client.is_playing():
                s.voice_client.stop()
            if mulai and not s.interrupted:
                s.sink.kosongkan()
            s.sink.speaking.clear()


async def _process_utterance(session: VoiceSession, member, pcm: bytes) -> None:
    global _sibuk
    _sibuk += 1
    try:
        await _process_utterance_inti(session, member, pcm)
    finally:
        _sibuk -= 1
        session.sink.penanya_id = None


async def _process_utterance_inti(session: VoiceSession, member, pcm: bytes) -> None:
    discord_id = str(member.id)
    sink = session.sink
    tanpa_mention = discord.AllowedMentions.none()
    nama_aman = discord.utils.escape_markdown(member.display_name)

    # 1) Cek izin SEBELUM audio dikirim ke layanan luar (Groq): member yang belum
    #    verifikasi tidak ditranskripsi dan tidak memakai kuota STT.
    user = get_user_by_discord_id(discord_id)
    if not (user and user["verified"] == 1):
        sink.terverifikasi.discard(member.id)
        sink.ditolak[member.id] = time.monotonic() + TOLAK_DETIK
        if (member.id, "verifikasi") not in session.warned_users:
            session.warned_users.add((member.id, "verifikasi"))
            await session.text_channel.send(
                f"{nama_aman}, verifikasi dulu lewat DM Algi sebelum memakai "
                "AI di voice. Suaramu tidak diproses dan tidak disimpan.",
                allowed_mentions=tanpa_mention,
            )
        return
    sink.terverifikasi.add(member.id)
    sink.ditolak.pop(member.id, None)
    sink.penanya_id = member.id

    tanggal_hari_ini = tanggal_hari_ini_str()
    identity_info = get_identity_info(discord_id)
    identity_info["nama_discord"] = member.display_name
    if not identity_info["is_bos"]:
        status_quota = get_quota_status(discord_id, tanggal_hari_ini)
        if not status_quota["boleh"]:
            if (member.id, "kuota") not in session.warned_users:
                session.warned_users.add((member.id, "kuota"))
                await session.text_channel.send(
                    f"{nama_aman}, limit chat harian kamu sudah habis. Coba lagi besok.",
                    allowed_mentions=tanpa_mention,
                )
            return

    # 2) Baru sesudah lolos: speech to text.
    t0 = time.monotonic()
    try:
        transcript, status = await _transcribe(pcm)
    except Exception as error:
        print(f"[VOICE] Transkripsi gagal ({type(error).__name__}): {error}")
        return

    t_stt = time.monotonic() - t0
    if status == "bukan_ucapan":
        print(f"[VOICE] Suara dari {member.display_name} dibuang (noise/bukan ucapan).")
        return
    print(
        f"[VOICE] Transkrip {member.display_name}: {transcript!r} "
        f"({status}, stt {t_stt:.1f} dtk)"
    )

    # Ucapan tidak jelas / Whisper ragu: JANGAN diam. Bilang kurang dengar,
    # minta diulang (tanpa memanggil AI, jadi tidak memakai kuota).
    if status in ("ragu", "tidak_jelas"):
        sekarang = time.monotonic()
        if sekarang - session.last_ulang.get(member.id, 0) >= JEDA_MINTA_ULANG:
            session.last_ulang[member.id] = sekarang
            if FILLER.get("ulang"):
                await _filler(session, "ulang")
            else:
                await _speak_aman(
                    session,
                    "[ragu] Maaf bro, tadi gue kurang denger. Suara lu kurang jelas, bisa ulangi?",
                )
        return

    conversations = get_conversations_by_discord_id(discord_id, limit=RIWAYAT_VOICE)
    memories = get_memories_by_discord_id(discord_id, limit=MEMORI_VOICE)
    save_conversation_by_discord_id(discord_id, "user", transcript)

    # Agen mulai bekerja SEKARANG; kalimat pertama langsung jadi suara.
    session.interrupted = False
    stream = _StreamBicara(session, t0)
    stream.mulai()

    ctx = KonteksAgen(
        session=session,
        member=member,
        transcript=transcript,
        identity_info=identity_info,
        conversations=conversations,
        memories=memories,
        profil_bos=get_profil_bos(),
        batal=lambda: session.interrupted or not session.queue.empty(),
        ucapkan=stream.tambah,
    )

    t1 = time.monotonic()
    teks_ai = ""
    try:
        teks_ai = await asyncio.wait_for(
            jalankan_agen(ctx, stream.tambah), timeout=AI_TIMEOUT
        )
    except asyncio.TimeoutError:
        print(f"[VOICE] Agen AI melewati batas {AI_TIMEOUT} dtk.")
        await stream.tambah("[sedih] Maaf bos, kali ini kelamaan. Coba tanya lagi ya.")
    except Exception as error:
        print(f"[VOICE] Agen AI gagal ({type(error).__name__}): {error}")
        await stream.tambah("[sedih] Maaf bos, aku lagi error. Coba lagi sebentar ya.")
    finally:
        await stream.selesai()

    bersih = _buang_tag(teks_ai)
    print(
        f"[VOICE] Agen + pemutaran selesai dalam {time.monotonic() - t1:.1f} dtk "
        f"({stream.kalimat} kalimat, {stream.diputar} potongan suara)."
    )

    if bersih:
        save_conversation_by_discord_id(discord_id, "assistant", bersih)
    if not identity_info["is_bos"] and (bersih or stream.ada_ucapan):
        increment_daily_chat_count(discord_id, tanggal_hari_ini)

    # Suara sama sekali tidak keluar (bukan karena disela): kirim teksnya.
    if bersih and stream.diputar == 0 and not session.interrupted and session.queue.empty():
        try:
            await session.text_channel.send(
                f"🔊 Suara tidak bisa diputar, ini jawaban Algi untuk "
                f"{discord.utils.escape_markdown(member.display_name)}:\n{bersih[:1800]}",
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException as error:
            print(f"[VOICE] Gagal kirim jawaban ke text channel: {error}")


async def _pantau_diam(session: VoiceSession) -> None:
    """Timer: menutup ucapan yang sudah selesai (orangnya sudah diam)."""
    while True:
        await asyncio.sleep(CEK_DIAM_DETIK)
        session.sink.flush_diam()


_TUGAS_HENTI: set = set()


async def _henti_karena_sepi(session: VoiceSession) -> None:
    if SESSIONS.get(session.guild_id) is not session:
        return
    print("[VOICE] Voice channel kosong terlalu lama; sesi dihentikan otomatis.")
    try:
        await stop_session(session.guild_id)
    except Exception as error:
        print(f"[VOICE] Gagal menghentikan sesi otomatis ({type(error).__name__}): {error}")
    try:
        await session.text_channel.send(
            "🎙️ Sesi voice Algi dihentikan otomatis karena voice channel sudah kosong."
        )
    except discord.HTTPException:
        pass


async def _pantau_sepi(session: VoiceSession) -> None:
    """Hentikan sesi kalau tidak ada manusia di voice channel selama SEPI_MAKS_DETIK."""
    kosong_sejak = None
    while True:
        await asyncio.sleep(CEK_SEPI_DETIK)
        channel = getattr(session.voice_client, "channel", None)
        manusia = [m for m in getattr(channel, "members", None) or [] if not m.bot]
        if manusia:
            kosong_sejak = None
            continue
        sekarang = time.monotonic()
        if kosong_sejak is None:
            kosong_sejak = sekarang
            continue
        if sekarang - kosong_sejak >= SEPI_MAKS_DETIK:
            # Task terpisah: stop_session membatalkan watcher ini, jadi tidak boleh dipanggil dari sini.
            tugas = asyncio.create_task(_henti_karena_sepi(session))
            _TUGAS_HENTI.add(tugas)
            tugas.add_done_callback(_TUGAS_HENTI.discard)
            return


async def _process_queue(session: VoiceSession) -> None:
    while True:
        batch = [await session.queue.get()]
        # Kalau user bicara lagi selagi giliran sebelumnya diproses, gabungkan
        # ucapannya jadi satu supaya jawabannya utuh (bukan terpotong-potong).
        while not session.queue.empty():
            batch.append(session.queue.get_nowait())

        gabung: dict[int, list] = {}
        for member, pcm in batch:
            if member.id in gabung:
                gabung[member.id][1] += pcm
            else:
                gabung[member.id] = [member, bytearray(pcm)]

        try:
            for member, pcm in gabung.values():
                try:
                    await _process_utterance(session, member, bytes(pcm))
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    print(
                        f"[VOICE] Gagal memproses ucapan "
                        f"({type(error).__name__}): {error}"
                    )
        finally:
            for _ in batch:
                session.queue.task_done()
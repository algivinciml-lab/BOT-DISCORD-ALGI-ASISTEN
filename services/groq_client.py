import os

from dotenv import load_dotenv
from groq import Groq

from services.identity import build_identity_context, netralkan_klaim_identitas
from services.kamus import blok_kamus
from services.system_prompt import SYSTEM_PROMPT
from services.waktu import waktu_sekarang_str


load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")

if not GROQ_API_KEY:
    raise ValueError(
        "GROQ_API_KEY tidak ditemukan di file .env"
    )

# Model bisa diganti lewat .env (GROQ_MODEL) kalau suatu saat
# Groq deprecate/ganti model lagi, tanpa perlu edit kode.
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")


# Batas waktu satu permintaan ke Groq (detik). Kalau API macet, request
# dihentikan dan error-nya ditangani oleh fallback di router, bukan
# menggantung selamanya. Bisa diganti lewat .env (GROQ_TIMEOUT_DETIK).
GROQ_TIMEOUT_DETIK = float(os.getenv("GROQ_TIMEOUT_DETIK", "45"))


client = Groq(
    api_key=GROQ_API_KEY,
    timeout=GROQ_TIMEOUT_DETIK,
    max_retries=1
)


def _bangun_messages(
    prompt,
    conversations=None,
    memories=None,
    profil_bos=None,
    identity_info=None,
    system_instructions=None,
):

    system_content = SYSTEM_PROMPT

    # ==========================================
    # WAKTU SEKARANG
    # ==========================================
    #
    # Groq tidak punya search/grounding sama sekali,
    # jadi tanpa ini dia benar-benar tidak tahu
    # tanggal/jam saat ini. Disuntikkan ke system
    # message supaya selalu dianggap sebagai fakta.

    system_content += f"""

WAKTU SEKARANG:
{waktu_sekarang_str()}
"""

    # ==========================================
    # IDENTITAS USER YANG SEDANG CHAT
    # ==========================================
    #
    # Ditentukan Python dari Discord ID (services/identity.py).
    # AI tidak boleh menebak identitas user.

    system_content += build_identity_context(identity_info)


    # ==========================================
    # PROFIL BOS ALGI (LINK SOSIAL MEDIA/WEBSITE)
    # ==========================================

    if profil_bos:

        system_content += """

PROFIL BOS ALGI:
"""

        for platform, link in profil_bos.items():

            system_content += f"\n- {platform.capitalize()}: {link}"


    # ==========================================
    # MEMORY DIMASUKKAN KE SYSTEM MESSAGE
    # ==========================================

    if memories:

        system_content += """

MEMORY USER SAAT INI (milik user yang sedang chat saja):
"""

        for memory in memories:

            system_content += f"\n- {memory['memory']}"


    # ==========================================
    # KAMUS BAHASA (singkatan/slang yang muncul di pesan)
    # ==========================================

    system_content += blok_kamus(prompt)

    if system_instructions:
        system_content += f"\n\n{system_instructions}"


    messages = [
        {
            "role": "system",
            "content": system_content
        }
    ]


    # ==========================================
    # RIWAYAT PERCAKAPAN JADI PESAN BER-ROLE
    # ==========================================

    if conversations:

        for conversation in conversations:

            role = conversation["role"]
            message = conversation["message"]

            groq_role = "assistant" if role == "assistant" else "user"

            messages.append({
                "role": groq_role,
                "content": netralkan_klaim_identitas(message)
            })


    # ==========================================
    # PERTANYAAN BARU
    # ==========================================

    messages.append({
        "role": "user",
        "content": netralkan_klaim_identitas(prompt)
    })

    return messages


def ask_groq(
    prompt,
    conversations=None,
    memories=None,
    profil_bos=None,
    identity_info=None,
    system_instructions=None,
):

    messages = _bangun_messages(
        prompt,
        conversations,
        memories,
        profil_bos,
        identity_info,
        system_instructions,
    )

    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=messages
    )

    return response.choices[0].message.content
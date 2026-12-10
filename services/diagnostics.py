def format_status_report(
    discord_ready,
    database_ready,
    scheduler_running,
    gemini_configured,
    gemini_ready,
    groq_configured,
    groq_ready,
):
    def status(ready, good, bad):
        return good if ready else bad

    return "\n".join([
        "**🩺 Status ALGI ASISTEN**",
        f"Discord: {status(discord_ready, 'siap', 'belum siap')}",
        f"SQLite: {status(database_ready, 'normal', 'gagal (lihat log bot)')}",
        f"Scheduler: {status(scheduler_running, 'berjalan', 'berhenti')}",
        "Gemini API: "
        + status(
            gemini_configured and gemini_ready,
            "normal",
            (
                "gagal (lihat log bot)"
                if gemini_configured
                else "API key belum dikonfigurasi"
            ),
        ),
        "Groq API: "
        + status(
            groq_configured and groq_ready,
            "normal",
            (
                "gagal (lihat log bot)"
                if groq_configured
                else "API key belum dikonfigurasi"
            ),
        ),
    ])

def boleh_menggunakan_kick(is_bos_algi, permissions):
    """Kick is restricted to Bos Algi who also has the server permission."""
    return bool(
        is_bos_algi
        and getattr(permissions, "kick_members", False)
    )

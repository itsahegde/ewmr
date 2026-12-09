import io 
import os
from uuid import UUID

import segno

def scan_url(token: UUID) -> str:
    """The link a QR code opens on the phone: <public app address>/m/<token>."""
    base = os.getenv("PUBLIC_APP_URL", "http://localhost:5300").rstrip("/")
    return f"{base}/m/{token}"


def qr_png(url: str, scale: int = 10) -> bytes:
    """Draw the QR code for `url` and return it as PNG bytes."""
    buffer = io.BytesIO()
    segno.make(url, error="m").save(buffer, kind="png", scale=scale, border=3)
    return buffer.getvalue()
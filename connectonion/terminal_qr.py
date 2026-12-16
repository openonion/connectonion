"""Render a scannable link for a terminal, when a QR encoder is available."""

from importlib.util import find_spec
from io import StringIO
from shutil import which
import subprocess


def terminal_qr(link: str, border: int) -> str:
    if find_spec("qrcode") is not None:
        import qrcode

        code = qrcode.QRCode(border=border)
        code.add_data(link)
        out = StringIO()
        code.print_ascii(out=out, invert=True)
        return out.getvalue()

    encoder = which("qrencode")
    if encoder:
        return subprocess.run([encoder, "-t", "UTF8", "-m", str(border), "-o", "-"],
                              input=link, text=True, capture_output=True, check=True).stdout
    return ""

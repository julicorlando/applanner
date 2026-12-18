"""Pix "copia e cola" (BR Code estático com valor) e QR Code em SVG, sem depender de banco ou gateway."""
import re
import unicodedata
from decimal import Decimal


def _plain(text, size, default=""):
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9 .\-]", "", text).strip()[:size] or default


def _field(tag, value):
    return f"{tag}{len(value):02d}{value}"


def crc16(payload):
    crc = 0xFFFF
    for byte in payload.encode():
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"


KEY_KINDS = [("cpf", "CPF"), ("cnpj", "CNPJ"), ("phone", "Celular"), ("email", "E-mail"), ("random", "Chave aleatória")]


def normalize_key(key, kind="random"):
    key = (key or "").strip()
    digits = re.sub(r"\D", "", key)
    if kind in {"cpf", "cnpj"}:
        return digits
    if kind == "phone":
        digits = digits[2:] if digits.startswith("55") and len(digits) > 11 else digits
        return "+55" + digits
    if kind == "email":
        return key.lower()
    return key.lower() if re.fullmatch(r"[0-9a-fA-F-]{36}", key) else key


def validate_key(key, kind):
    value = normalize_key(key, kind)
    digits = re.sub(r"\D", "", value)
    ok = {"cpf": len(digits) == 11, "cnpj": len(digits) == 14, "phone": len(digits) == 13,
          "email": bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value)) and len(value) <= 77,
          "random": bool(re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", value))}.get(kind, False)
    return value if ok else None


def brcode(*, key, name, city, amount, txid="***", description="", kind="random"):
    key = normalize_key(key, kind)
    account = _field("00", "br.gov.bcb.pix") + _field("01", key)
    info = _plain(description, 40)
    if info and len(account) + len(info) + 4 <= 99:
        account += _field("02", info)
    value = f"{Decimal(amount).quantize(Decimal('0.01'))}"
    txid = re.sub(r"[^A-Za-z0-9]", "", txid or "")[:25] or "***"
    payload = (_field("00", "01") + _field("26", account) + _field("52", "0000") + _field("53", "986")
               + _field("54", value) + _field("58", "BR") + _field("59", _plain(name, 25, "CLINICA").upper())
               + _field("60", _plain(city, 15, "BRASIL").upper()) + _field("62", _field("05", txid)) + "6304")
    return payload + crc16(payload)


def qr_svg(text, size=240, border=2):
    from reportlab.graphics.barcode.qr import QrCodeWidget
    widget = QrCodeWidget(text, barLevel="M")
    widget.qr.make()
    modules = widget.qr.modules
    count = len(modules)
    total = count + border * 2
    path = []
    for r, row in enumerate(modules):
        for c, dark in enumerate(row):
            if dark:
                path.append(f"M{c + border} {r + border}h1v1h-1z")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" width="{size}" height="{size}" '
            f'shape-rendering="crispEdges" role="img" aria-label="QR Code Pix"><rect width="100%" height="100%" fill="#fff"/>'
            f'<path fill="#000" d="{"".join(path)}"/></svg>')

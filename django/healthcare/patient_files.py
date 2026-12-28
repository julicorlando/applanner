"""Imagens e exames do prontuário: converte antes de salvar (boa qualidade, arquivo pequeno).

- Fotos e radiografias viram WebP (ou JPEG, o que ficar menor), com a orientação do
  celular corrigida, sem metadados (GPS, aparelho) e com o lado maior limitado.
- PDFs são validados (sem conteúdo ativo) e recomprimidos sem perder páginas.
- Tudo fica criptografado no banco, com uma miniatura para a galeria.
"""
import hashlib
from io import BytesIO
from pathlib import Path

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError

from core.audit import append_audit
from .file_models import PatientFile

MAX_UPLOAD = 30 * 1024 * 1024
MAX_PIXELS = 80_000_000
LONG_EDGE = {"xray": 3000, "exam": 3000, "document": 2600, "photo": 2400}
QUALITY = {"xray": 88, "exam": 86, "document": 84, "photo": 82}
THUMB = 360
UPLOAD_ROLES = {"owner", "tenant-admin", "manager", "professional", "healthcare", "reception"}
MANAGERS = {"owner", "tenant-admin", "manager"}


def _fernet():
    return Fernet(settings.FIELD_ENCRYPTION_KEY.encode())


def can_upload(user):
    from finance.reception_permissions import allowed
    return getattr(user, "role", "") in UPLOAD_ROLES and allowed(user, "exames")


def _to_8bit(picture):
    if picture.mode in {"I;16", "I;16B", "I;16L", "I"}:
        low, high = picture.convert("I").getextrema()
        span = max(1, high - low)
        return picture.convert("I").point(lambda v: (v - low) * 255 / span).convert("L")
    if picture.mode == "F":
        return picture.convert("L")
    return picture


def _flatten(picture):
    picture = _to_8bit(picture)
    if picture.mode in {"L", "RGB"}:
        return picture
    if picture.mode in {"LA", "RGBA", "PA", "P"}:
        rgba = picture.convert("RGBA")
        base = Image.new("RGB", rgba.size, "white")
        base.paste(rgba, mask=rgba.getchannel("A"))
        return base.convert("L") if picture.mode in {"LA"} else base
    if picture.mode == "1":
        return picture.convert("L")
    return picture.convert("RGB")


def _encode(picture, quality):
    """Return the smaller of WebP and JPEG, both without metadata."""
    options = []
    webp = BytesIO()
    picture.save(webp, "WEBP", quality=quality, method=6)
    options.append((webp.getvalue(), "image/webp", ".webp"))
    jpeg = BytesIO()
    picture.save(jpeg, "JPEG", quality=quality, optimize=True, progressive=True)
    options.append((jpeg.getvalue(), "image/jpeg", ".jpg"))
    return min(options, key=lambda item: len(item[0]))


def convert_image(raw, kind="photo"):
    try:
        with Image.open(BytesIO(raw)) as source:
            if source.width * source.height > MAX_PIXELS:
                raise ValidationError("Imagem grande demais. Envie até 80 megapixels.")
            source.seek(0)
            picture = ImageOps.exif_transpose(source)
            picture.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValidationError("Formato não reconhecido. Envie foto (JPG, PNG, WebP, TIFF) ou PDF.") from exc
    picture = _flatten(picture)
    edge = LONG_EDGE.get(kind, 2400)
    if max(picture.size) > edge:
        picture.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    data, mime, suffix = _encode(picture, QUALITY.get(kind, 82))
    thumb = picture.copy()
    thumb.thumbnail((THUMB, THUMB), Image.Resampling.LANCZOS)
    small = BytesIO()
    thumb.save(small, "WEBP", quality=70, method=6)
    return data, mime, suffix, picture.width, picture.height, small.getvalue()


def compress_pdf(raw):
    from pypdf import PdfReader, PdfWriter
    from .clinical import _pdf_content
    raw = _pdf_content(raw)  # recusa PDF criptografado ou com conteúdo ativo
    best = raw
    try:
        writer = PdfWriter(clone_from=PdfReader(BytesIO(raw)))
        for page in writer.pages:
            for image in page.images:
                try:
                    if image.image and max(image.image.size) > 2600:
                        resized = image.image.copy()
                        resized.thumbnail((2600, 2600))
                        image.replace(resized.convert("RGB") if resized.mode not in {"L", "RGB"} else resized, quality=82)
                    elif image.image and image.image.mode in {"L", "RGB"}:
                        image.replace(image.image, quality=82)
                except Exception:
                    continue
            page.compress_content_streams()
        writer.compress_identical_objects(remove_identicals=True, remove_orphans=True)
        out = BytesIO()
        writer.write(out)
        if len(out.getvalue()) < len(raw):
            best = _pdf_content(out.getvalue())
    except ValidationError:
        best = raw
    except Exception:
        best = raw
    return best


def convert(upload, kind):
    raw = upload.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise ValidationError("Arquivo acima de 30 MB.")
    if not raw:
        raise ValidationError("Arquivo vazio.")
    stem = Path(upload.name or "arquivo").stem[:100] or "arquivo"
    if raw.startswith(b"%PDF-"):
        data = compress_pdf(raw)
        return {"data": data, "mime": "application/pdf", "filename": stem + ".pdf", "width": 0, "height": 0,
                "thumb": b"", "original_size": len(raw)}
    data, mime, suffix, width, height, thumb = convert_image(raw, kind)
    return {"data": data, "mime": mime, "filename": stem + suffix, "width": width, "height": height,
            "thumb": thumb, "original_size": len(raw)}


@transaction.atomic
def save_files(*, tenant, patient, user, uploads, kind, title="", taken_on=None, request=None):
    if not can_upload(user):
        raise PermissionDenied("Seu perfil não envia imagens e exames.")
    if kind not in PatientFile.Kind.values:
        raise ValidationError("Tipo inválido.")
    if not uploads:
        raise ValidationError("Escolha ao menos um arquivo.")
    if len(uploads) > 20:
        raise ValidationError("Envie até 20 arquivos por vez.")
    rows = []
    for upload in uploads:
        result = convert(upload, kind)
        row = PatientFile.objects.create(
            tenant=tenant, customer=patient, kind=kind, title=(title or "")[:120], taken_on=taken_on or timezone.localdate(),
            filename=result["filename"][:140], mime_type=result["mime"],
            content_encrypted=_fernet().encrypt(result["data"]),
            thumbnail_encrypted=_fernet().encrypt(result["thumb"]) if result["thumb"] else b"",
            size=len(result["data"]), original_size=result["original_size"], width=result["width"], height=result["height"],
            sha256=hashlib.sha256(result["data"]).hexdigest(), uploaded_by=user)
        rows.append(row)
        append_audit(tenant=tenant, user=user, request=request, action="clinical.patient_file.uploaded",
                     entity_type="PatientFile", entity_id=row.pk,
                     after={"customer_id": patient.pk, "kind": kind, "size": row.size, "original_size": row.original_size})
    return rows


def remove_file(*, row, user, reason, request=None):
    if row.removed_at:
        return row
    if not (user.role in MANAGERS or row.uploaded_by_id == user.pk):
        raise PermissionDenied("Somente quem enviou ou o gestor pode remover.")
    reason = " ".join((reason or "").split())[:300]
    if len(reason) < 3:
        raise ValidationError("Informe o motivo para remover.")
    row.removed_at = timezone.now()
    row.removed_by = user
    row.removed_reason = reason
    row.save(update_fields=["removed_at", "removed_by", "removed_reason"])
    append_audit(tenant=row.tenant, user=user, request=request, action="clinical.patient_file.removed",
                 entity_type="PatientFile", entity_id=row.pk, after={"reason": reason})
    return row


def content(row, thumbnail=False):
    data = bytes(row.thumbnail_encrypted if thumbnail else row.content_encrypted)
    return _fernet().decrypt(data) if data else b""

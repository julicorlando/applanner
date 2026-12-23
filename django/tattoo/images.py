from io import BytesIO
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageOps

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000


def clean_image(upload, side=1800):
    """Valida e regrava como JPEG: remove metadados (localização) e conteúdo que não seja imagem."""
    if upload.size > MAX_BYTES:
        raise ValidationError("Cada foto pode ter até 8 MB.")
    try:
        upload.seek(0)
        with Image.open(upload, formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValidationError("A foto é grande demais. Envie uma versão menor.")
            image = ImageOps.exif_transpose(image)
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                base = Image.new("RGB", image.size, "white")
                base.paste(image, mask=image.getchannel("A"))
                image = base
            image = image.convert("RGB")
            image.thumbnail((side, side))
            output = BytesIO()
            image.save(output, "JPEG", quality=86)
    except ValidationError:
        raise
    except Exception as error:
        raise ValidationError("Envie fotos em JPG, PNG ou WebP.") from error
    return ContentFile(output.getvalue(), name=f"{uuid4().hex}.jpg")

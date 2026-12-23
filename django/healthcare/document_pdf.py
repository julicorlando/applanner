"""PDF of issued clinical documents in the clinic letterhead layout.

Pure rendering: callers pass already-authorized, plain values. No network
access; the logo is read by the caller from the tenant's validated storage.
"""
import re
from io import BytesIO
from xml.sax.saxutils import escape
from PIL import Image, UnidentifiedImageError
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (BaseDocTemplate, Frame, Image as PDFImage, KeepTogether,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)
from .pdf_styles import clinical_pdf_styles

MONTHS = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
          "agosto", "setembro", "outubro", "novembro", "dezembro")
TITLES = {"prescription": "RECEITUÁRIO", "certificate": "ATESTADO",
          "declaration": "DECLARAÇÃO", "report": "LAUDO", "referral": "ENCAMINHAMENTO",
          "exam_request": "SOLICITAÇÃO DE EXAMES", "budget": "ORÇAMENTO"}
ROLE_BY_COUNCIL = {"CRO": "Cirurgião-Dentista", "CREFITO": "Fisioterapeuta"}
LABEL_LINE = re.compile(r"^([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ /().º°-]{1,38}):(\s.*|)$")
PAGE_W, PAGE_H = A4


def instagram_handle(value):
    """'https://www.instagram.com/perfil/?hl=pt' or '@perfil' -> 'perfil'."""
    text = (value or "").strip()
    text = re.sub(r"^(https?://)?(www\.)?(instagram\.com|instagr\.am)/", "", text, flags=re.I)
    text = text.split("?")[0].split("#")[0].strip("/ ").lstrip("@")
    return text.split("/")[0][:40]


def _draw_contacts(canvas, x, y, phone, handle, font, size, align="center"):
    """Phone · [Instagram icon] @perfil, as one centred (or right-aligned) line."""
    gap = " · " if phone and handle else ""
    icon = size * 0.95 if handle else 0
    label = f"@{handle}" if handle else ""
    width = (canvas.stringWidth(phone + gap, font, size) + (icon + 3 if handle else 0)
             + canvas.stringWidth(label, font, size))
    start = x - width / 2 if align == "center" else x - width
    canvas.setFont(font, size)
    canvas.drawString(start, y, phone + gap)
    if handle:
        left = start + canvas.stringWidth(phone + gap, font, size)
        bottom = y - size * 0.12
        canvas.saveState()
        canvas.setLineWidth(max(0.6, size * 0.09))
        canvas.setStrokeColor(canvas._fillColorObj)
        canvas.roundRect(left, bottom, icon, icon, icon * 0.3, stroke=1, fill=0)
        canvas.circle(left + icon / 2, bottom + icon / 2, icon * 0.24, stroke=1, fill=0)
        canvas.circle(left + icon * 0.76, bottom + icon * 0.76, icon * 0.06, stroke=0, fill=1)
        canvas.restoreState()
        canvas.setFont(font, size)
        canvas.drawString(left + icon + 3, y, label)


def long_date(city, when):
    text = f"{when.day:02d} de {MONTHS[when.month - 1]} de {when.year}"
    return f"{city}, {text}" if city else text


def _image(raw, max_px, max_pixels=4_000_000):
    if not raw:
        return None
    try:
        with Image.open(BytesIO(raw)) as source:
            if source.width * source.height > max_pixels:
                return None
            picture = source.convert("RGBA")
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        return None
    picture.thumbnail(max_px)
    return picture


def _png(picture):
    out = BytesIO()
    picture.save(out, "PNG")
    out.seek(0)
    return out


def _faded(picture, opacity):
    faded = picture.copy()
    alpha = faded.getchannel("A").point(lambda value: int(value * opacity))
    faded.putalpha(alpha)
    return faded


FONTS = {"sans": ("ClinicalVera", "ClinicalVera-Bold"), "serif": ("Times-Roman", "Times-Bold")}
DEFAULT_DESIGN = {"header": "center", "footer": "contacts", "header_banner": b"", "footer_banner": b"",
                  "footer_text": "", "font": "sans", "watermark": True, "color_bars": True}


def _styles(primary, font="sans"):
    base = clinical_pdf_styles()["Normal"]
    regular, bold = FONTS.get(font, FONTS["sans"])
    common = {"fontName": regular, "fontSize": 11, "leading": 16, "textColor": colors.HexColor("#1f2937")}
    return {
        "title": ParagraphStyle("DocTitle", parent=base, fontName=bold, fontSize=13, leading=18,
                                alignment=TA_CENTER, textColor=colors.black, spaceAfter=18),
        "body": ParagraphStyle("DocBody", parent=base, alignment=TA_LEFT, **common),
        "justify": ParagraphStyle("DocJustify", parent=base, alignment=TA_JUSTIFY, firstLineIndent=36, **common),
        "center": ParagraphStyle("DocCenter", parent=base, alignment=TA_CENTER, **common),
        "brand": ParagraphStyle("DocBrand", parent=base, fontName=bold, fontSize=18, leading=22,
                                alignment=TA_CENTER, textColor=primary),
        "small": ParagraphStyle("DocSmall", parent=base, fontSize=7, leading=9, textColor=colors.HexColor("#6b7280")),
    }


def _line(text, styles, justify):
    if text.startswith("## "):
        return Paragraph(f"<b><u>{escape(text[3:].strip())}</u></b>", styles["body"])
    match = LABEL_LINE.match(text)
    if match and not justify:
        return Paragraph(f"<b>{escape(match.group(1))}:</b>{escape(match.group(2))}", styles["body"])
    if text.startswith(("- ", "• ")):
        return Paragraph(escape(text), styles["body"])
    return Paragraph(escape(text) or "&nbsp;", styles["justify"] if justify else styles["body"])


def render_document(*, kind, title, body, clinic, patient, professional, issued_at,
                    signature_png=b"", verification_url="", verification_code="", icp=False):
    """clinic: name, logo(bytes), primary_color, city, phone, whatsapp, instagram, email, address.
    patient: name, cpf, phone, address, birth_date (str). professional: name, council, number, jurisdiction."""
    primary = colors.HexColor(clinic.get("primary_color")) if re.fullmatch(r"#[0-9a-fA-F]{6}", clinic.get("primary_color") or "") else colors.HexColor("#1f2937")
    design = {**DEFAULT_DESIGN, **(clinic.get("design") or {})}
    regular, bold = FONTS.get(design["font"], FONTS["sans"])
    styles = _styles(primary, design["font"])
    logo = _image(clinic.get("logo"), (900, 300))
    watermark = _faded(logo, 0.09) if logo and design["watermark"] else None
    signature = _image(signature_png, (900, 300))
    header_banner = _image(design["header_banner"], (2480, 900), 12_000_000) if design["header"] == "banner" else None
    footer_banner = _image(design["footer_banner"], (2480, 700), 12_000_000) if design["footer"] in {"banner", "banner_contacts"} else None
    contacts_in_footer = design["footer"] != "banner" or not footer_banner
    # E-mail stays out: it is often the professional's personal address.
    footer_phone = (clinic.get("whatsapp") or clinic.get("phone") or "").strip()
    footer_handle = instagram_handle(clinic.get("instagram"))
    footer_contacts = " · ".join(v for v in (footer_phone, "@" + footer_handle if footer_handle else "") if v)
    footer_address = clinic.get("address") or ""
    footer_text = (design.get("footer_text") or "").strip()
    qr_size = 74

    def banner_box(picture, max_height):
        """Full page width; tall images keep their proportion, centred."""
        width, height = PAGE_W, PAGE_W * picture.height / picture.width
        if height > max_height:
            height, width = max_height, max_height * picture.width / picture.height
        return (PAGE_W - width) / 2, width, height

    header_height = banner_box(header_banner, 150)[2] if header_banner else 0
    footer_base = banner_box(footer_banner, 120)[2] if footer_banner else 0
    lines_y = []  # bottom to top, above the footer banner
    if contacts_in_footer:
        lines_y = [("address", footer_address), ("contacts", footer_contacts)]
    if footer_text:
        lines_y.append(("text", footer_text))
    lines_y = [(kind_, text) for kind_, text in lines_y if text]
    separator_y = footer_base + 22 + 13 * len(lines_y) + (0 if lines_y else -8)
    qr_y = separator_y + 6
    bottom_margin = max(qr_y + qr_size + 12 if verification_url else separator_y + 24, 60)
    top_margin = max(header_height + 30, 96) if header_banner else 112

    def decorate(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(primary)
        canvas.setLineWidth(3)
        if design["color_bars"] and not header_banner:
            canvas.line(0, PAGE_H - 6, PAGE_W, PAGE_H - 6)
        if design["color_bars"] and not footer_banner:
            canvas.line(0, 6, PAGE_W, 6)
        if watermark:
            width = PAGE_W * 0.72
            height = width * watermark.height / watermark.width
            canvas.drawImage(ImageReader(_png(watermark)), (PAGE_W - width) / 2, (PAGE_H - height) / 2 - 10,
                             width, height, mask="auto")
        if header_banner:
            x, width, height = banner_box(header_banner, 150)
            canvas.drawImage(ImageReader(_png(header_banner)), x, PAGE_H - height, width, height, mask="auto")
        elif design["header"] == "left":
            x = 56
            if logo:
                width = 150
                height = width * logo.height / logo.width
                if height > 60:
                    height, width = 60, 60 * logo.width / logo.height
                canvas.drawImage(ImageReader(_png(logo)), x, PAGE_H - 30 - height, width, height, mask="auto")
            canvas.setFillColor(primary)
            canvas.setFont(bold, 14)
            canvas.drawRightString(PAGE_W - 56, PAGE_H - 48, clinic.get("name", "")[:50])
            canvas.setFillColor(colors.HexColor("#4b5563"))
            canvas.setFont(regular, 8.5)
            if footer_contacts:
                _draw_contacts(canvas, PAGE_W - 56, PAGE_H - 62, footer_phone[:30], footer_handle, regular, 8.5, align="right")
                canvas.setFont(regular, 8.5)
            if clinic.get("email"):
                canvas.drawRightString(PAGE_W - 56, PAGE_H - 74, clinic["email"][:70])
            canvas.setStrokeColor(primary)
            canvas.setLineWidth(1)
            canvas.line(56, PAGE_H - 96, PAGE_W - 56, PAGE_H - 96)
        elif logo and design["header"] == "center":
            width = 190
            height = width * logo.height / logo.width
            if height > 62:
                height, width = 62, 62 * logo.width / logo.height
            canvas.drawImage(ImageReader(_png(logo)), (PAGE_W - width) / 2, PAGE_H - 34 - height,
                             width, height, mask="auto")
        else:
            canvas.setFont(bold, 18)
            canvas.setFillColor(primary)
            canvas.drawCentredString(PAGE_W / 2, PAGE_H - 70, clinic.get("name", "")[:60])
        if footer_banner:
            x, width, height = banner_box(footer_banner, 120)
            canvas.drawImage(ImageReader(_png(footer_banner)), x, 0, width, height, mask="auto")
        if lines_y:
            canvas.setStrokeColor(colors.HexColor("#d1d5db"))
            canvas.setLineWidth(0.6)
            canvas.line(56, separator_y, PAGE_W - 56, separator_y)
        canvas.setFillColor(colors.HexColor("#374151"))
        y = footer_base + 16
        for kind_, text in lines_y:
            canvas.setFont(regular, 8 if kind_ == "text" else 9)
            if kind_ == "contacts":
                _draw_contacts(canvas, PAGE_W / 2, y, footer_phone[:30], footer_handle, regular, 9)
            else:
                canvas.drawCentredString(PAGE_W / 2, y, text[:120])
            y += 13
        canvas.setFont(regular, 9)
        if verification_url:
            widget = QrCodeWidget(verification_url, barLevel="M")
            x0, y0, x1, y1 = widget.getBounds()
            drawing = Drawing(qr_size, qr_size, transform=[qr_size / (x1 - x0), 0, 0, qr_size / (y1 - y0), 0, 0])
            drawing.add(widget)
            renderPDF.draw(drawing, canvas, PAGE_W - 56 - qr_size, qr_y)
            canvas.setFont(regular, 6.5)
            canvas.setFillColor(colors.HexColor("#4b5563"))
            info = ["Documento emitido eletronicamente pelo ApPlanner.",
                    "Confira a autenticidade lendo o QR code ou acessando:",
                    verification_url[:95],
                    f"Código de validação: {verification_code}" if verification_code else "",
                    ("Assinado digitalmente com certificado ICP-Brasil (veja as assinaturas do PDF)." if icp else
                     "A imagem da assinatura não substitui certificado digital ICP-Brasil.")]
            y = qr_y + qr_size - 10
            for text in info:
                if text:
                    canvas.drawRightString(PAGE_W - 64 - qr_size, y, text)
                y -= 9
        canvas.setFont(regular, 7.5)
        canvas.setFillColor(colors.HexColor("#6b7280"))
        canvas.drawRightString(PAGE_W - 20, footer_base + 4, f"Página {doc.page}")
        canvas.restoreState()

    buffer = BytesIO()
    doc = BaseDocTemplate(buffer, pagesize=A4, title=title, author=professional.get("name", ""),
                          leftMargin=62, rightMargin=62, topMargin=top_margin, bottomMargin=bottom_margin)
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="body")
    doc.addPageTemplates([PageTemplate(id="letterhead", frames=[frame], onPage=decorate)])

    story = [Paragraph(f"<u>{escape(TITLES.get(kind, title.upper()))}</u>", styles["title"])]
    justify = kind in {"certificate", "declaration", "report", "referral"}
    if kind == "prescription":
        story += [Paragraph(f"<b>Para:</b> {escape(patient.get('name', ''))}", styles["body"]), Spacer(1, 10)]
    elif kind == "budget":
        for label, key in (("Paciente", "name"), ("CPF", "cpf"), ("Endereço", "address"),
                           ("Data de Nascimento", "birth_date"), ("Fone", "phone")):
            if patient.get(key):
                story.append(Paragraph(f"<b>{label}:</b> {escape(str(patient[key]))}", styles["body"]))
        story.append(Spacer(1, 12))
    elif patient.get("name") and patient["name"].casefold() not in body.casefold():
        identity = f"Paciente: {patient['name']}" + (f" · CPF: {patient['cpf']}" if patient.get("cpf") else "")
        story += [Paragraph(escape(identity), styles["body"]), Spacer(1, 8)]

    for raw_line in body.splitlines():
        story.append(_line(raw_line.rstrip(), styles, justify))
        story.append(Spacer(1, 4 if not justify else 2))

    block = [Spacer(1, 26), Paragraph(escape(long_date(clinic.get("city", ""), issued_at)), styles["center"]),
             Spacer(1, 20)]
    if signature:
        width = 150
        height = width * signature.height / signature.width
        if height > 52:
            height, width = 52, 52 * signature.width / signature.height
        block.append(PDFImage(_png(signature), width=width, height=height))
    else:
        block.append(Spacer(1, 40))
    rule = Table([[""]], colWidths=[210], rowHeights=[2])
    rule.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, -1), 0.7, colors.black)]))
    council = professional.get("council", "")
    registration = f"{council}-{professional.get('jurisdiction', '')} {professional.get('number', '')}".strip()
    block += [rule,
              Paragraph(f"<b>{escape(professional.get('name', ''))}</b>", styles["center"]),
              Paragraph(escape(ROLE_BY_COUNCIL.get(council, "Profissional de saúde")), styles["center"]),
              Paragraph(escape(registration), styles["center"])]
    story.append(KeepTogether(block))
    doc.build(story)
    return buffer.getvalue()

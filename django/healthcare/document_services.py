import hashlib
import json
from io import BytesIO
from PIL import Image,ImageOps,UnidentifiedImageError
from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from django.utils import timezone
from core.crypto import encrypt_text,decrypt_text,encrypt_json
from core.audit import append_audit
from billing.entitlements import require_module
from scheduling.models import Professional
from .models import ClinicalRegistration
from .document_models import ProfessionalSignature,ClinicalIssuedDocument
from .services import assert_clinical_access,create_record
from .patient_scope import patients_for


def own_professional(user):
    assert_clinical_access(user)
    if user.is_superuser:raise PermissionDenied
    profile=Professional.objects.filter(tenant_id=user.tenant_id,user=user,active=True).first()
    if not profile:raise PermissionDenied
    require_module(user.tenant,'medical_records')
    return profile


def normalize_signature(upload):
    if upload.size>2*1024*1024:raise ValidationError('Envie PNG ou JPEG com até 2 MB.')
    try:
        with Image.open(upload) as source:
            if source.format not in {'PNG','JPEG'} or source.width*source.height>4000000 or min(source.size)<20:raise ValueError
            image=ImageOps.exif_transpose(source).convert('RGBA');image.thumbnail((1800,600))
            result=BytesIO();image.save(result,'PNG')
            return result.getvalue()
    except (OSError,ValueError,UnidentifiedImageError,Image.DecompressionBombError):
        raise ValidationError('Imagem da assinatura inválida.') from None


@transaction.atomic
def save_signature(user,upload=None,remove=False):
    professional=own_professional(user)
    Professional.objects.select_for_update().get(pk=professional.pk)
    row,_=ProfessionalSignature.objects.get_or_create(professional=professional,defaults={'updated_by':user})
    if not remove and not upload:raise ValidationError('Selecione uma imagem de assinatura.')
    raw=b'' if remove else normalize_signature(upload)
    row.image_encrypted=Fernet(settings.FIELD_ENCRYPTION_KEY.encode()).encrypt(raw) if raw else b''
    row.sha256=hashlib.sha256(raw).hexdigest() if raw else '';row.updated_by=user;row.save()
    append_audit(tenant=user.tenant,user=user,action='clinical.signature.removed' if remove else 'clinical.signature.updated',entity_type='ProfessionalSignature',entity_id=row.pk)
    return row


def identity(user):
    return professional_identity(own_professional(user))


def professional_identity(professional,*,own=True):
    registration=ClinicalRegistration.objects.filter(professional=professional).first()
    if not registration:
        raise ValidationError('Informe seu CRO/UF ou CREFITO no cadastro profissional antes de emitir.' if own else
                              f'{professional.name} ainda não cadastrou o CRO/UF; o documento não pode ser emitido.')
    registration.full_clean()
    return professional,registration.snapshot()


def reception_may_emit(user):
    from finance.reception_permissions import allowed
    return getattr(user,'role','')=='reception' and allowed(user,'documentos')


# Gestão e recepção preparam (e, quando liberado, emitem) documentos em nome do dentista.
TEAM_ROLES={'owner','tenant-admin','manager','reception'}
MANAGER_ROLES={'owner','tenant-admin','manager'}


def acts_for_team(user):
    return getattr(user,'role','') in TEAM_ROLES


def may_emit_for_others(user):
    return getattr(user,'role','') in MANAGER_ROLES or reception_may_emit(user)


def _read_image(field):
    if not field:
        return b''
    try:
        with field.open('rb') as stream:
            return stream.read(5*1024*1024)
    except (OSError,ValueError):
        return b''


def _field_bytes(field, limit=5*1024*1024):
    """Bytes of a saved image or of one just uploaded in an unsaved form."""
    if not field:
        return b''
    if not getattr(field, '_committed', True):
        stream = field.file
        stream.seek(0)
        data = stream.read(limit + 1)
        stream.seek(0)
        return b'' if len(data) > limit else data
    return _read_image(field)


def design_values(design):
    if design is None:
        return {}
    return {
        'header': design.header_layout, 'footer': design.footer_layout,
        'header_banner': _field_bytes(design.header_banner) if design.header_layout == 'banner' else b'',
        'footer_banner': _field_bytes(design.footer_banner) if design.footer_layout in {'banner', 'banner_contacts'} else b'',
        'footer_text': design.footer_text, 'font': design.font, 'watermark': design.watermark, 'color_bars': design.color_bars,
    }


def clinic_letterhead(tenant, design=None):
    """Plain branding values for the PDF; read only validated local files."""
    from .document_models import DocumentDesign
    if design is None:
        design = DocumentDesign.objects.filter(tenant=tenant).first()
    unit=tenant.units.filter(active=True).order_by('-is_primary','name').first()
    address=''
    if unit:
        street=', '.join(str(v) for v in [unit.address,unit.address_number] if v)
        place=' · '.join(v for v in [street,unit.address_complement,unit.district] if v)
        city=f"{unit.city} ({unit.state})" if unit.city and unit.state else (unit.city or '')
        address=' · '.join(v for v in [place,city] if v)
    return {
        'name':tenant.name,'primary_color':(design.color if design and design.color else '') or getattr(tenant,'primary_color','') or '',
        'design':design_values(design),
        'logo':_read_image(unit.logo if unit and unit.logo else None) or _read_image(tenant.logo),
        'city':(unit.city if unit else '') or '',
        'phone':(unit.phone if unit else '') or tenant.phone,
        'whatsapp':(unit.whatsapp if unit else '') or '',
        'instagram':(unit.instagram if unit else '') or getattr(tenant,'public_instagram','') or '',
        'email':(unit.email if unit else '') or tenant.email,
        'address':address,
    }


def patient_header(patient):
    return {'name':patient.name,'cpf':format_cpf(patient.cpf),'phone':patient.phone,'address':patient.full_address,
            'birth_date':patient.birth_date.strftime('%d/%m/%Y') if patient.birth_date else ''}


def format_cpf(value):
    value=''.join(ch for ch in (value or '') if ch.isdigit())
    return f"{value[:3]}.{value[3:6]}.{value[6:9]}-{value[9:]}" if len(value)==11 else value


def verification_url(code,base_url=''):
    from django.urls import reverse
    base=(getattr(settings,'PUBLIC_BASE_URL','') or base_url or 'https://applanner.com.br').rstrip('/')
    return base+reverse('clinical-document-validate',args=[code])


def document_pdf(*,tenant,patient,title,body,professional,signature_image=b'',issued_at=None,kind='declaration',
                 verification_code='',base_url='',icp=False):
    from .document_pdf import render_document
    return render_document(kind=kind,title=title,body=body,clinic=clinic_letterhead(tenant),patient=patient_header(patient),
        professional=professional,issued_at=timezone.localtime(issued_at) if issued_at else timezone.localtime(),
        signature_png=signature_image,verification_url=verification_url(verification_code,base_url) if verification_code else '',
        verification_code='-'.join(verification_code[:12].upper()[i:i+4] for i in range(0,12,4)) if verification_code else '',icp=icp)


@transaction.atomic
def finalize_document(*,user,document,body,title,version,confirmed,base_url=''):
    """Emite o documento. A recepção (se o gestor liberou) emite em nome do dentista escolhido no documento,
    com a identificação e a assinatura cadastradas dele; quem emitiu fica no registro e no log de auditoria."""
    row=ClinicalIssuedDocument.objects.select_for_update(of=('self',)).select_related('professional__user').get(
        pk=document.pk,tenant=user.tenant)
    on_behalf=acts_for_team(user) and row.professional.user_id!=user.pk
    if on_behalf:
        if not may_emit_for_others(user):raise PermissionDenied('O gestor não liberou a emissão de documentos pela recepção.')
        if row.created_by_id!=user.pk:raise PermissionDenied
        if not row.professional.active or not row.professional.user_id:raise PermissionDenied
        profile,snapshot=professional_identity(row.professional,own=False)
        author=row.professional.user
    else:
        profile,snapshot=identity(user)
        if row.professional_id!=profile.pk:raise PermissionDenied
        author=user
    if row.status=='finalized':return row
    if row.version!=version:raise ValidationError('Outro acesso alterou o rascunho. Atualize a página antes de emitir.')
    if row.kind=='prescription' and snapshot['council']!='CRO':raise ValidationError('O receituário odontológico exige identificação CRO válida.')
    if not confirmed:raise ValidationError('Revise e confirme a autoria antes da emissão.')
    if not patients_for(user,administrative=on_behalf).filter(pk=row.customer_id).exists():raise PermissionDenied
    if not body.strip() or len(body)>20000:raise ValidationError('Informe um texto de até 20 mil caracteres.')
    signature=ProfessionalSignature.objects.filter(professional=profile).first()
    if not signature or not signature.image_encrypted:
        raise ValidationError(f'{profile.name} ainda não cadastrou a assinatura; o documento não pode ser emitido.' if on_behalf else
                              'Cadastre sua assinatura profissional antes de emitir o documento.')
    raw=Fernet(settings.FIELD_ENCRYPTION_KEY.encode()).decrypt(bytes(signature.image_encrypted))
    import secrets
    code=secrets.token_urlsafe(24)
    from clinicextras.icp import certificate_for,sign_document_pdf
    icp=bool(certificate_for(user.tenant,profile))
    now=timezone.localtime();pdf=document_pdf(tenant=user.tenant,patient=row.customer,title=title,body=body,professional=snapshot,
        signature_image=raw,issued_at=now,kind=row.kind,verification_code=code,base_url=base_url,icp=icp)
    if icp:pdf=sign_document_pdf(user.tenant,profile,pdf)
    row.verification_code=code
    row.body_encrypted=encrypt_text(body);row.title=title;row.sha256=hashlib.sha256(pdf).hexdigest()
    row.pdf_encrypted=Fernet(settings.FIELD_ENCRYPTION_KEY.encode()).encrypt(pdf)
    issued_by={'user_id':user.pk,'name':user.get_full_name() or user.email,'role':user.role} if on_behalf else None
    row.signature_snapshot_encrypted=encrypt_json({**snapshot,'image_sha256':signature.sha256 if signature else '', 'issued_at':now.isoformat(),
                                                   **({'issued_by':issued_by} if issued_by else {})})
    content={'document_id':row.pk,'kind':row.kind,'body':body,'sha256':row.sha256,'signature':snapshot}
    if row.attendance_date:content['attendance_date']=row.attendance_date.isoformat()
    if issued_by:content['issued_by']=issued_by
    # The clinical ledger entry is the professional's (their signature); the front-desk issuer is kept inside it.
    row.entry=create_record(tenant=user.tenant,customer=row.customer,professional=profile,user=author,title=title,
        content=json.dumps(content,ensure_ascii=False),record_type='observation')
    row.status='finalized';row.finalized_at=now;row.version+=1;row.save()
    append_audit(tenant=user.tenant,user=user,action='clinical.document.finalized',entity_type='ClinicalIssuedDocument',entity_id=row.pk,
                 after={'sha256':row.sha256,'professional_id':profile.pk,'on_behalf_of_professional':on_behalf})
    return row


def text_from_template(template,patient,professional,tenant,visit_date=None):
    text=decrypt_text(template.text_encrypted)
    today=timezone.localdate()
    variables={'nome_paciente':patient.name,'cpf_paciente':patient.cpf,'nome_profissional':professional.name,
        'clinica':tenant.name,'data':today.strftime('%d/%m/%Y'),
        'data_atendimento':(visit_date or today).strftime('%d/%m/%Y')}
    for key,value in variables.items():text=text.replace('{'+key+'}',str(value or ''))
    return text


DEFAULT_TITLES={'prescription':'Receituário','certificate':'Atestado','declaration':'Declaração','report':'Laudo odontológico',
                'referral':'Encaminhamento','exam_request':'Solicitação de exames','budget':'Orçamento'}


def brl(value):
    from decimal import Decimal
    text=f"{Decimal(str(value)):,.2f}"
    return 'R$ '+text.replace(',','X').replace('.',',').replace('X','.')


def _today_visit(patient,professional,day=None):
    from scheduling.models import Appointment
    from .implementation import tenant_today
    from finance.clinic_services import day_bounds
    start,end=day_bounds(patient.tenant,day or tenant_today(patient.tenant))
    return Appointment.objects.filter(tenant_id=patient.tenant_id,customer=patient,professional=professional,
        starts_at__gte=start,starts_at__lt=end).exclude(status__in=['cancelled','canceled','no_show']).order_by('starts_at').first()


def latest_budget_lines(user,patient):
    """Most recent proposed/accepted plan authored by this professional, read through the audited ledger."""
    from .models import ClinicalTreatmentPlan
    from .services import read_record
    plan=(ClinicalTreatmentPlan.objects.filter(entry__tenant_id=user.tenant_id,entry__customer=patient,entry__professional__user=user)
          .exclude(status='declined').select_related('entry').order_by('-entry__created_at','-pk').first())
    if not plan:
        return None,[]
    try:
        data=json.loads(read_record(entry=plan.entry,user=user))
    except (PermissionDenied,ValueError,TypeError):
        return None,[]
    return plan,[line for line in data.get('lines',[]) if isinstance(line,dict)]


def _cpf(patient):
    return f", CPF {patient.cpf}," if getattr(patient,'cpf','') else ""


def _identity(patient):
    """Patient data lines that open reports and requests (only what the record has)."""
    lines=[]
    if getattr(patient,'cpf',''):lines.append(f"CPF: {patient.cpf}")
    birth=getattr(patient,'birth_date',None)
    if birth:
        today=timezone.localdate()
        age=today.year-birth.year-((today.month,today.day)<(birth.month,birth.day))
        lines.append(f"Data de nascimento: {birth:%d/%m/%Y} ({age} anos)")
    return ''.join(line+'\n' for line in lines)+'\n'


def visit_phrase(patient,professional,day=None):
    """'no dia 19/12/2026, no período de 14h00 às 15h00' using that day's appointment when there is one."""
    from .implementation import tenant_today
    day=day or tenant_today(patient.tenant)
    visit=_today_visit(patient,professional,day) if professional else None
    period=(f"no período de {timezone.localtime(visit.starts_at):%Hh%M} às {timezone.localtime(visit.ends_at):%Hh%M}"
            if visit else "no período de __h às __h")
    return f"no dia {day:%d/%m/%Y}, {period}"


def default_body(*,kind,user,patient,professional,visit_date=None):
    """Editable starting text mirroring the clinic's paper models; the professional reviews before emission.

    visit_date: day of the appointment the document refers to (e.g. a certificate requested the next day).
    The emission date printed at the bottom is always the real one."""
    name=patient.name
    identity=_identity(patient)
    if kind=='report':
        return (f"Paciente: {name}\n{identity}"
                "## Histórico e queixa\n\n## Exame clínico\n\n## Exames complementares\n\n## Diagnóstico\n\n## Conclusão\n"
                "Declaro, para os devidos fins, que as informações acima refletem o exame clínico realizado neste consultório.")
    if kind=='referral':
        return (f"Encaminho o(a) paciente {name}{_cpf(patient)} para avaliação e conduta especializada.\n\n"
                "Especialidade / profissional: \nMotivo do encaminhamento: \nDente(s) / região: \n"
                "Informações clínicas relevantes: \n\nAgradeço a atenção e coloco-me à disposição para informações adicionais.")
    if kind=='exam_request':
        return (f"Paciente: {name}\n{identity}"
                "Solicito a realização do(s) seguinte(s) exame(s):\n\n- Radiografia panorâmica\n- \n\n"
                "Indicação clínica: ")
    if kind=='prescription':
        return ('- Medicamento -------- concentração -------- quantidade\n'
                'Tomar 01 comprimido de 08/08 horas durante 07 dias.\n')
    if kind=='certificate':
        return (f"Atesto para fins trabalhistas que o(a) paciente {name}, esteve sob meus cuidados neste consultório "
                f"{visit_phrase(patient,professional,visit_date)}, "
                "e deverá se afastar de suas atividades pelo período de 01 (um) dia, por motivo de CID ____.")
    if kind=='declaration':
        return (f"Declaro para os devidos fins que o(a) paciente {name}, esteve sob meus cuidados neste consultório "
                f"{visit_phrase(patient,professional,visit_date)}, em razão de atendimento odontológico.")
    if kind=='budget':
        plan,lines=latest_budget_lines(user,patient)
        rows=['## Procedimentos','']
        if not lines:
            rows+=['Descrição: ','Dentes: ','Valor: ','']
        from decimal import Decimal
        total=Decimal('0')
        for line in lines:
            quantity=int(line.get('quantity') or 1);price=Decimal(str(line.get('price') or '0'));total+=price*quantity
            rows.append('Descrição: '+str(line.get('procedure','')).strip()+(f' (x{quantity})' if quantity>1 else ''))
            if line.get('tooth'):rows.append('Dente: '+str(line['tooth']))
            rows.append('Valor: '+brl(price)+(' (cada)' if quantity>1 else ''))
            if quantity>1:rows.append('Valor total: '+brl(price*quantity))
            rows.append('')
        rows+=['## Formas de Pagamento',f"O investimento para o seu tratamento é de {brl(total) if lines else 'R$ ____'}.",
               'Oferecemos flexibilidade no pagamento:','• À vista','• Parcelado: ____','','Observações: ']
        return '\n'.join(rows)
    return ''


def _logo_data_uri(raw):
    """Small PNG data URI of the clinic logo for the on-screen document preview."""
    import base64
    if not raw:
        return ''
    try:
        with Image.open(BytesIO(raw)) as source:
            if source.width * source.height > 4_000_000:
                return ''
            picture = source.convert('RGBA')
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        return ''
    picture.thumbnail((520, 180))
    out = BytesIO()
    picture.save(out, 'PNG', optimize=True)
    return 'data:image/png;base64,' + base64.b64encode(out.getvalue()).decode()


def _banner_data_uri(raw):
    import base64
    if not raw:
        return ''
    try:
        with Image.open(BytesIO(raw)) as source:
            if source.width * source.height > 12_000_000:
                return ''
            picture = source.convert('RGB')
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        return ''
    picture.thumbnail((1200, 450))
    out = BytesIO()
    picture.save(out, 'JPEG', quality=80)
    return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode()


def _preview_design(design):
    footer = design.get('footer', 'contacts')
    header_banner = _banner_data_uri(design.get('header_banner')) if design.get('header') == 'banner' else ''
    footer_banner = _banner_data_uri(design.get('footer_banner')) if footer in {'banner', 'banner_contacts'} else ''
    return {
        'show_contacts': footer != 'banner' or not footer_banner,
        'header': design.get('header', 'center'), 'footer': design.get('footer', 'contacts'),
        'header_banner': header_banner, 'footer_banner': footer_banner,
        'footer_text': design.get('footer_text', ''), 'font': design.get('font', 'sans'),
        'watermark': design.get('watermark', True), 'color_bars': design.get('color_bars', True),
    }


def preview_data(*, tenant, user, patient=None, professional=None, kind=''):
    """Plain values the editor uses to draw a faithful preview of the issued PDF."""
    from django.urls import reverse
    from .document_pdf import TITLES, ROLE_BY_COUNCIL, long_date
    clinic = clinic_letterhead(tenant)
    from .document_pdf import instagram_handle
    phone = clinic.get('whatsapp') or clinic.get('phone') or ''
    handle = instagram_handle(clinic.get('instagram'))
    contacts = ' · '.join(v for v in (phone, '@' + handle if handle else '') if v)
    registration = getattr(professional, 'clinical_registration', None) if professional else None
    snapshot = registration.snapshot() if registration else {}
    council = snapshot.get('council', '')
    color = clinic.get('primary_color') or ''
    return {
        'design': _preview_design(clinic.get('design') or {}),
        'clinic': {'name': clinic.get('name', ''), 'logo': _logo_data_uri(clinic.get('logo')),
                   'color': color if len(color) == 7 and color.startswith('#') else '#1f2937',
                   'contacts': contacts, 'phone': phone, 'instagram': handle, 'address': clinic.get('address', '')},
        'patient': patient_header(patient) if patient else {},
        'professional': {
            'name': snapshot.get('name') or (professional.name if professional else ''),
            'role': ROLE_BY_COUNCIL.get(council, 'Profissional de saúde'),
            'registration': f"{council}-{snapshot.get('jurisdiction', '')} {snapshot.get('number', '')}".strip() if council else '',
        },
        'signature_url': reverse('clinical-signature-image') if professional and professional.user_id == user.pk else '',
        'titles': TITLES,
        'kind': kind,
        'date': long_date(clinic.get('city', ''), timezone.localdate()),
    }

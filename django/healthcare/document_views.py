import uuid
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404,HttpResponse
from django.shortcuts import get_object_or_404,render,redirect
from django.views.decorators.cache import never_cache
from cryptography.fernet import Fernet
from django.conf import settings
from billing.entitlements import require_module
from core.audit import append_audit
from core.crypto import encrypt_text,decrypt_text
from scheduling.models import Professional,Customer
from .document_models import ClinicalDocumentTemplate,ClinicalIssuedDocument,ProfessionalSignature,KINDS
from .document_services import (own_professional,save_signature,finalize_document,text_from_template,default_body,DEFAULT_TITLES,
                                acts_for_team,may_emit_for_others)
from .patient_scope import patients_for


def staff(request):
    user=request.user
    if not user.is_active or user.is_superuser or not user.tenant_id or user.role not in {'owner','tenant-admin','manager','professional','healthcare','reception'}:
        raise PermissionDenied
    from billing.entitlements import is_healthcare_tenant
    if not is_healthcare_tenant(user.tenant) or user.tenant.archived_at or user.tenant.deleted_at:raise PermissionDenied
    require_module(user.tenant,'medical_records')
    return user.tenant


class SignatureForm(forms.Form):
    upload=forms.FileField(label='Assinatura em PNG/JPG (até 2 MB)',required=False)
    authorization=forms.BooleanField(label='Sou o profissional responsável e autorizo cadastrar minha assinatura',required=True)


@login_required
@never_cache
def signature(request):
    profile=own_professional(request.user)
    form=SignatureForm(request.POST or None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        try:
            remove=request.POST.get('action')=='remove'
            if not remove and not form.cleaned_data['upload']:raise ValidationError('Selecione uma imagem.')
            save_signature(request.user,form.cleaned_data['upload'],remove)
            messages.success(request,'Assinatura removida.' if remove else 'Assinatura cadastrada para revisão em cada emissão.')
            return redirect('clinical-signature')
        except ValidationError as exc:form.add_error(None,exc)
    return render(request,'healthcare/signature.html',{'form':form,'profile':profile,
        'has_signature':ProfessionalSignature.objects.filter(professional=profile).exclude(sha256='').exists()})


@login_required
@never_cache
def signature_image(request):
    profile=own_professional(request.user)
    row=get_object_or_404(ProfessionalSignature,professional=profile)
    if not row.image_encrypted:return HttpResponse(status=404)
    append_audit(tenant=request.user.tenant,user=request.user,request=request,action='clinical.signature.preview',entity_type='ProfessionalSignature',entity_id=row.pk)
    return HttpResponse(Fernet(settings.FIELD_ENCRYPTION_KEY.encode()).decrypt(bytes(row.image_encrypted)),content_type='image/png',headers={'X-Content-Type-Options':'nosniff'})


class TemplateForm(forms.Form):
    name=forms.CharField(label='Nome do modelo',max_length=100)
    kind=forms.ChoiceField(label='Tipo',choices=KINDS)
    text=forms.CharField(label='Texto padrão',max_length=20000,widget=forms.Textarea(attrs={'rows':14,'data-preview-body':''}))
    shared=forms.BooleanField(label='Disponível para toda a clínica',required=False)


def available_templates(user):
    return ClinicalDocumentTemplate.objects.filter(tenant_id=user.tenant_id,active=True).filter(Q(professional__isnull=True)|Q(professional__user=user))


@login_required
@never_cache
def templates(request):
    tenant=staff(request)
    if request.user.role=='reception':raise PermissionDenied
    admin=request.user.role in {'owner','manager','tenant-admin'}
    form=TemplateForm(request.POST or None)
    if request.method=='POST':
        if request.POST.get('action')=='disable':
            row=get_object_or_404(available_templates(request.user),pk=request.POST.get('template'))
            if row.professional_id and row.professional.user_id!=request.user.pk:raise PermissionDenied
            if not row.professional_id and not admin:raise PermissionDenied
            row.active=False;row.save(update_fields=['active','updated_at'])
            append_audit(tenant=tenant,user=request.user,request=request,action='clinical.document_template.disabled',entity_type='ClinicalDocumentTemplate',entity_id=row.pk)
            return redirect('clinical-document-templates')
        if form.is_valid():
            shared=form.cleaned_data['shared']
            if shared and not admin:raise PermissionDenied
            profile=None if shared else own_professional(request.user)
            row=ClinicalDocumentTemplate.objects.create(tenant=tenant,professional=profile,name=form.cleaned_data['name'],kind=form.cleaned_data['kind'],
                text_encrypted=encrypt_text(form.cleaned_data['text']),created_by=request.user)
            append_audit(tenant=tenant,user=request.user,request=request,action='clinical.document_template.created',entity_type='ClinicalDocumentTemplate',entity_id=row.pk)
            return redirect('clinical-document-templates')
    try:own=own_professional(request.user)
    except PermissionDenied:own=None
    from .document_services import preview_data
    return render(request,'healthcare/document_templates.html',{'form':form,'templates':available_templates(request.user),'admin':admin,
        'preview':preview_data(tenant=tenant,user=request.user,professional=own,kind='prescription')})


class PrepareForm(forms.Form):
    customer=forms.ModelChoiceField(label='Paciente',queryset=Customer.objects.none())
    professional=forms.ModelChoiceField(label='Profissional que revisará e emitirá',queryset=Professional.objects.none())
    template=forms.ModelChoiceField(label='Modelo (opcional)',queryset=ClinicalDocumentTemplate.objects.none(),required=False)
    kind=forms.ChoiceField(label='Tipo',choices=KINDS)
    title=forms.CharField(label='Título',max_length=150)
    body=forms.CharField(label='Texto do documento',required=False,max_length=20000,widget=forms.Textarea(attrs={'rows':12}),
        help_text='Linhas no formato "Rótulo: valor" saem com o rótulo em negrito; inicie a linha com ## para um subtítulo.')
    attendance_date=forms.DateField(label='Data do atendimento',required=False,
        widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date','data-attendance-date':''}),
        help_text='Use quando o documento for de um atendimento de outro dia. A data de emissão continua sendo a de hoje.')
    request_id=forms.UUIDField(widget=forms.HiddenInput)
    def __init__(self,*args,user,**kwargs):
        super().__init__(*args,**kwargs)
        self.tenant=user.tenant
        team=acts_for_team(user)
        # Gestão e recepção veem todos os pacientes e escolhem o dentista; o dentista emite os próprios.
        self.fields['customer'].queryset=patients_for(user,administrative=team).filter(active=True).order_by('name')
        self.fields['professional'].queryset=Professional.objects.filter(tenant_id=user.tenant_id,active=True,user__isnull=False).order_by('name')
        if not team:self.fields['professional'].queryset=self.fields['professional'].queryset.filter(user=user)
        self.fields['template'].queryset=available_templates(user)
        self.fields['title'].widget.attrs['data-preview-title']=''
        self.fields['body'].widget.attrs.update({'data-preview-body':'','rows':16})
        self.fields['template'].widget.attrs['data-preview-template']=''
        self.fields['customer'].widget.attrs.update({'data-preview-patient':'','data-initial':str(self.initial.get('customer') or '')})
        from .implementation import tenant_today
        self.fields['attendance_date'].widget.attrs['max']=tenant_today(self.tenant).isoformat()

    def clean_attendance_date(self):
        from datetime import timedelta
        from .implementation import tenant_today
        day=self.cleaned_data.get('attendance_date')
        today=tenant_today(self.tenant)
        if day and day>today:raise ValidationError('A data do atendimento não pode ser no futuro.')
        if day and day<today-timedelta(days=365):raise ValidationError('Escolha um atendimento do último ano.')
        return day


def _own_profile(user):
    if user.role=='reception':
        return None
    try:
        return own_professional(user)
    except PermissionDenied:
        return None


def _suggested_professional(tenant,patient):
    """Who most likely signs for this patient: today's/latest appointment, or the clinic's only dentist."""
    from scheduling.models import Appointment
    latest=(Appointment.objects.filter(tenant=tenant,customer=patient,professional__active=True,professional__user__isnull=False)
            .exclude(status__in=['cancelled','canceled','no_show']).order_by('-starts_at').select_related('professional').first())
    if latest:return latest.professional
    dentists=list(Professional.objects.filter(tenant=tenant,active=True,user__isnull=False)[:2])
    return dentists[0] if len(dentists)==1 else None


def _visit_date_param(tenant,value):
    """?data=AAAA-MM-DD from the date field; ignored when invalid, in the future or older than a year."""
    from datetime import date,timedelta
    from .implementation import tenant_today
    try:day=date.fromisoformat(str(value or ''))
    except ValueError:return None
    today=tenant_today(tenant)
    return day if today-timedelta(days=365)<=day<=today else None


@login_required
@never_cache
def documents(request):
    tenant=staff(request);team=acts_for_team(request.user)
    visit_date=_visit_date_param(tenant,request.GET.get('data'))
    initial={'request_id':uuid.uuid4(),'customer':request.GET.get('customer'),'attendance_date':visit_date}
    kind=request.GET.get('kind')
    patient=None
    if str(request.GET.get('customer') or '').isdigit():
        patient=patients_for(request.user,administrative=team).filter(pk=int(request.GET['customer']),active=True).first()
    if kind in DEFAULT_TITLES and request.method=='GET':
        initial.update(kind=kind,title=DEFAULT_TITLES[kind])
        if patient:
            profile=_own_profile(request.user) or (_suggested_professional(tenant,patient) if team else None)
            if team and str(request.GET.get('profissional') or '').isdigit():
                chosen=Professional.objects.filter(tenant=tenant,active=True,user__isnull=False,pk=int(request.GET['profissional'])).first()
                profile=chosen or profile
            if profile:initial.update(professional=profile.pk)
            # The front desk prepares it for a professional to review; the text already carries the patient's data.
            initial.update(body=default_body(kind=kind,user=request.user,patient=patient,professional=profile,visit_date=visit_date))
    form=PrepareForm(request.POST or None,user=request.user,initial=initial)
    if request.method=='POST' and form.is_valid():
        data=form.cleaned_data;profile=data['professional'];patient=data['customer'];template=data['template']
        if template and template.professional_id and template.professional_id!=profile.pk:raise PermissionDenied
        visit_date=data.get('attendance_date')
        body=data['body'] or (text_from_template(template,patient,profile,tenant,visit_date) if template else '')
        if not body.strip():form.add_error('body','Digite o texto ou selecione um modelo.')
        else:
            with transaction.atomic():
                existing=ClinicalIssuedDocument.objects.filter(request_id=data['request_id']).first()
                if existing:
                    if (existing.tenant_id!=tenant.pk or existing.created_by_id!=request.user.pk or existing.customer_id!=patient.pk or existing.professional_id!=profile.pk
                        or existing.title!=data['title'] or decrypt_text(existing.body_encrypted)!=body or existing.kind!=(template.kind if template else data['kind'])):
                        raise PermissionDenied
                    row=existing
                else:
                    row=ClinicalIssuedDocument.objects.create(tenant=tenant,customer=patient,professional=profile,template=template,
                        kind=template.kind if template else data['kind'],title=data['title'],body_encrypted=encrypt_text(body),created_by=request.user,request_id=data['request_id'],
                        attendance_date=visit_date)
                    append_audit(tenant=tenant,user=request.user,request=request,action='clinical.document.prepared',entity_type='ClinicalIssuedDocument',entity_id=row.pk)
            return redirect('clinical-document-detail',pk=row.pk)
    rows=ClinicalIssuedDocument.objects.filter(tenant=tenant)
    rows=(rows.filter(Q(created_by=request.user)|Q(professional__user=request.user)) if team
          else rows.filter(professional__user=request.user,professional__active=True))
    if patient:rows=rows.filter(customer=patient)
    own=_own_profile(request.user)
    from .document_services import preview_data
    return render(request,'healthcare/documents.html',{'form':form,'rows':rows.order_by('-created_at')[:100],'reception':own is None,
        'patient':patient,'kinds':KINDS,'selected_kind':kind if kind in DEFAULT_TITLES else '','back_url':_record_url(tenant,patient) if patient else '',
        'preview':preview_data(tenant=tenant,user=request.user,patient=patient,professional=own,kind=kind if kind in DEFAULT_TITLES else 'prescription')})


@transaction.atomic
def revise_budget(*,user,document,request=None):
    """Open a new draft of an issued budget. The issued one stays intact until the revision is emitted."""
    row=ClinicalIssuedDocument.objects.select_for_update().get(pk=document.pk)
    if row.kind!='budget' or row.status!='finalized':
        raise PermissionDenied('Somente orçamentos emitidos podem ser revisados.')
    if row.professional.user_id!=user.pk:raise PermissionDenied
    if row.replaced_by:
        raise PermissionDenied('Este orçamento já foi substituído; revise a versão mais recente.')
    draft=row.revisions.filter(status='draft').first()
    if draft:return draft
    draft=ClinicalIssuedDocument.objects.create(tenant=row.tenant,customer=row.customer,professional=row.professional,template=row.template,
        kind='budget',title=row.title,body_encrypted=row.body_encrypted,created_by=user,replaces=row)
    append_audit(tenant=row.tenant,user=user,request=request,action='clinical.document.revision_started',entity_type='ClinicalIssuedDocument',
                 entity_id=draft.pk,after={'replaces':row.pk})
    return draft


def _record_url(tenant,patient):
    from django.urls import reverse
    from billing.entitlements import module_enabled
    from .navigation import dental_workspace
    if dental_workspace(tenant) and module_enabled(tenant,'dentistry'):
        return reverse('dental-patient-record',args=[patient.pk])
    return reverse('clinical-patient',args=[patient.pk])


class ReviewForm(forms.Form):
    title=forms.CharField(label='Título',max_length=150,widget=forms.TextInput(attrs={'data-preview-title':''}))
    body=forms.CharField(label='Texto do documento',max_length=20000,widget=forms.Textarea(attrs={'rows':16,'data-preview-body':''}))
    version=forms.IntegerField(widget=forms.HiddenInput)
    confirmed=forms.BooleanField(label='Revisei o conteúdo e confirmo a emissão com minha identificação e assinatura cadastrada',required=False)


@login_required
@never_cache
def detail(request,pk):
    tenant=staff(request);team=acts_for_team(request.user)
    rows=ClinicalIssuedDocument.objects.filter(tenant=tenant)
    rows=(rows.filter(Q(created_by=request.user)|Q(professional__user=request.user)) if team
          else rows.filter(professional__user=request.user,professional__active=True))
    row=get_object_or_404(rows.select_related('professional'),pk=pk)
    # Prepared for another dentist: issued in their name only when allowed (managers; reception if released).
    on_behalf=row.professional.user_id!=request.user.pk
    can_emit=not on_behalf or may_emit_for_others(request.user)
    if on_behalf and not can_emit and row.status!='draft':raise Http404
    if request.method=='POST' and request.POST.get('action')=='revise':
        if on_behalf:raise PermissionDenied
        return redirect('clinical-document-detail',pk=revise_budget(user=request.user,document=row,request=request).pk)
    if request.method=='POST' and row.status!='draft':return HttpResponse('O documento emitido foi preservado. Emita outro para corrigir.',status=409)
    form=ReviewForm(request.POST or None,initial={'title':row.title,'body':decrypt_text(row.body_encrypted),'version':row.version})
    if request.method=='POST' and form.is_valid():
        try:
            data=form.cleaned_data
            if request.POST.get('action')=='finalize':
                if not can_emit:raise PermissionDenied
                finalize_document(user=request.user,document=row,base_url=request.build_absolute_uri('/'),**data)
            elif request.POST.get('action')=='draft':
                with transaction.atomic():
                    current=ClinicalIssuedDocument.objects.select_for_update().get(pk=row.pk,status='draft')
                    if data['version']!=current.version:raise ValidationError('O rascunho mudou; atualize a página.')
                    current.body_encrypted=encrypt_text(data['body']);current.title=data['title'];current.version+=1;current.save()
            else:raise PermissionDenied
            return redirect('clinical-document-detail',pk=row.pk)
        except ValidationError as exc:form.add_error(None,exc)
    append_audit(tenant=tenant,user=request.user,request=request,action='clinical.document.viewed',entity_type='ClinicalIssuedDocument',entity_id=row.pk)
    from .document_services import verification_url,preview_data
    return render(request,'healthcare/document_detail.html',{'row':row,'form':form,'reception':on_behalf,
        'can_emit':can_emit,
        'preview':preview_data(tenant=tenant,user=request.user,patient=row.customer,professional=row.professional,kind=row.kind),
        'back_url':_record_url(tenant,row.customer),
        'replaced_by':row.replaced_by if row.status=='finalized' else None,
        'pending_revision':row.revisions.filter(status='draft').first() if row.status=='finalized' else None,
        'validation_url':verification_url(row.verification_code,request.build_absolute_uri('/')) if row.verification_code else '',
        'validations':row.validations.all()[:50] if not on_behalf else []})


@login_required
@never_cache
def pdf(request,pk):
    if acts_for_team(request.user):
        staff(request)
        row=get_object_or_404(ClinicalIssuedDocument.objects.filter(Q(created_by=request.user)|Q(professional__user=request.user)),
                              pk=pk,tenant_id=request.user.tenant_id,status='finalized')
        if row.professional.user_id!=request.user.pk and not may_emit_for_others(request.user):raise PermissionDenied
    else:
        profile=own_professional(request.user)
        row=get_object_or_404(ClinicalIssuedDocument,pk=pk,tenant_id=request.user.tenant_id,professional=profile,status='finalized')
    raw=Fernet(settings.FIELD_ENCRYPTION_KEY.encode()).decrypt(bytes(row.pdf_encrypted))
    append_audit(tenant=request.user.tenant,user=request.user,request=request,action='clinical.document.pdf.exported',entity_type='ClinicalIssuedDocument',entity_id=row.pk)
    return HttpResponse(raw,content_type='application/pdf',headers={'Content-Disposition':f'inline; filename="documento-{row.pk}.pdf"','X-Content-Type-Options':'nosniff'})

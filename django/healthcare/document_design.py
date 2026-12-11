"""Gestor escolhe o visual dos documentos emitidos (PDF): cores, cabeçalho, rodapé e banners."""
import re
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin

from core.audit import append_audit
from .document_models import DocumentDesign
from .document_views import staff

MANAGERS = {'owner', 'tenant-admin', 'manager'}
MAX_BANNER = 5 * 1024 * 1024
SAMPLE = ('Atesto, para os devidos fins, que {paciente} esteve sob meus cuidados profissionais nesta data, '
          'das 08h00 às 09h00, necessitando de repouso pelo período de 1 (um) dia.\n\nCID: K02')


class DesignForm(forms.ModelForm):
    class Meta:
        model = DocumentDesign
        fields = ['color', 'header_layout', 'header_banner', 'footer_layout', 'footer_banner', 'footer_text',
                  'font', 'watermark', 'color_bars']
        widgets = {
            'color': forms.TextInput(attrs={'type': 'color'}),
            'header_layout': forms.RadioSelect, 'footer_layout': forms.RadioSelect, 'font': forms.RadioSelect,
            'header_banner': forms.ClearableFileInput(attrs={'accept': 'image/png,image/jpeg,image/webp'}),
            'footer_banner': forms.ClearableFileInput(attrs={'accept': 'image/png,image/jpeg,image/webp'}),
            'footer_text': forms.TextInput(attrs={'placeholder': 'Ex.: Responsável técnico: Dr. Fulano · CRO-PE 0000'}),
        }
        help_texts = {
            'color': 'Usada nas faixas, no nome da clínica e nos detalhes. Em branco, usa a cor da empresa.',
            'header_banner': 'Imagem larga (sugestão: 2480 × 400 px). PNG, JPG ou WebP, até 5 MB.',
            'footer_banner': 'Imagem larga (sugestão: 2480 × 250 px). PNG, JPG ou WebP, até 5 MB.',
        }

    def __init__(self, *args, default_color='', **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['color'].required = False
        if not (self.instance.color or self.data.get('color')):
            self.initial['color'] = default_color if re.fullmatch(r'#[0-9a-fA-F]{6}', default_color or '') else '#1f2937'

    def clean_color(self):
        value = (self.cleaned_data.get('color') or '').strip()
        if value and not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise forms.ValidationError('Escolha uma cor válida.')
        return value

    def clean(self):
        data = super().clean()
        for name in ('header_banner', 'footer_banner'):
            upload = data.get(name)
            if upload and getattr(upload, 'size', 0) > MAX_BANNER:
                self.add_error(name, 'A imagem deve ter no máximo 5 MB.')
        if data.get('header_layout') == 'banner' and not data.get('header_banner'):
            self.add_error('header_banner', 'Envie a imagem do banner do cabeçalho ou escolha outro cabeçalho.')
        if data.get('footer_layout') in {'banner', 'banner_contacts'} and not data.get('footer_banner'):
            self.add_error('footer_banner', 'Envie a imagem do banner do rodapé ou escolha "Contatos e endereço".')
        return data


def _manager(request):
    tenant = staff(request)
    if request.user.role not in MANAGERS:
        raise PermissionDenied('Somente o gestor da clínica altera o design dos documentos.')
    return tenant


def _sample_pdf(tenant, design, user):
    from .document_pdf import render_document
    from .document_services import clinic_letterhead, own_professional
    try:
        profile = own_professional(user)
    except PermissionDenied:
        profile = None
    registration = getattr(profile, 'clinical_registration', None) if profile else None
    snapshot = registration.snapshot() if registration else {}
    professional = {'name': snapshot.get('name') or (profile.name if profile else 'Dr(a). Nome do Profissional'),
                    'council': snapshot.get('council') or 'CRO', 'number': snapshot.get('number') or '0000',
                    'jurisdiction': snapshot.get('jurisdiction') or 'UF'}
    return render_document(kind='certificate', title='Atestado', body=SAMPLE.format(paciente='Paciente de Exemplo'),
                           clinic=clinic_letterhead(tenant, design=design),
                           patient={'name': 'Paciente de Exemplo', 'cpf': '000.000.000-00'}, professional=professional,
                           issued_at=timezone.localtime(), verification_url='https://applanner.com.br/validar/exemplo/',
                           verification_code='EXEM-PLO0-0000')


@login_required
@never_cache
@xframe_options_sameorigin
def design(request):
    tenant = _manager(request)
    current = DocumentDesign.objects.filter(tenant=tenant).first() or DocumentDesign(tenant=tenant)
    form = DesignForm(request.POST or None, request.FILES or None, instance=current,
                      default_color=getattr(tenant, 'primary_color', '') or '')
    if request.method == 'POST':
        preview = request.POST.get('action') == 'preview'
        if form.is_valid():
            row = form.save(commit=False)
            if preview:
                return HttpResponse(_sample_pdf(tenant, row, request.user), content_type='application/pdf',
                                    headers={'Content-Disposition': 'inline; filename="exemplo-documento.pdf"',
                                             'X-Content-Type-Options': 'nosniff'})
            row.tenant = tenant
            row.updated_by = request.user
            row.save()
            append_audit(tenant=tenant, user=request.user, request=request, action='clinical.document_design.updated',
                         entity_type='DocumentDesign', entity_id=row.pk)
            messages.success(request, 'Design dos documentos salvo. Os próximos documentos emitidos já saem com o novo visual.')
            return redirect('clinical-document-design')
        if preview:
            errors = '; '.join(f'{form.fields[k].label if k in form.fields else ""}: {" ".join(v)}'.strip(': ') for k, v in form.errors.items())
            return HttpResponse(f'<p style="font:15px sans-serif;padding:20px;color:#b91c1c">Corrija para ver a prévia: {errors}</p>',
                                content_type='text/html; charset=utf-8')
    return render(request, 'healthcare/document_design.html', {'form': form, 'design': current})


@login_required
@never_cache
@xframe_options_sameorigin
def sample(request):
    """PDF de exemplo com o design salvo (abre na prévia ao carregar a página)."""
    tenant = _manager(request)
    current = DocumentDesign.objects.filter(tenant=tenant).first()
    return HttpResponse(_sample_pdf(tenant, current, request.user), content_type='application/pdf',
                        headers={'Content-Disposition': 'inline; filename="exemplo-documento.pdf"', 'X-Content-Type-Options': 'nosniff'})

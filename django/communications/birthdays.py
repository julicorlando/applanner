"""Birthday opt-in uses the existing notification queue and tenant-owned gateway."""
from calendar import isleap
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404,render,redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from billing.access import current_subscription,subscription_allows_access
from billing.entitlements import module_enabled,is_healthcare_tenant
from core.audit import append_audit
from scheduling.models import Customer
from .birthday_models import BirthdaySettings,BirthdayDelivery
from .models import Notification,TenantWhatsAppConnection,WhatsAppConversation,WhatsAppMessage
from .phone import whatsapp_number


def local_now(tenant):
    try:zone=ZoneInfo(tenant.timezone)
    except (ZoneInfoNotFoundError,ValueError):zone=timezone.get_default_timezone()
    return timezone.localtime(timezone.now(),zone)


def is_birthday(birth,day):
    if not birth or birth>day:return False
    return (birth.month,birth.day)==(day.month,day.day) or (birth.month==2 and birth.day==29 and not isleap(day.year) and (day.month,day.day)==(2,28))


VARIABLES=[
    ('{nome}','Primeiro nome do paciente','Maria'),
    ('{nome_completo}','Nome completo do paciente','Maria Souza Lima'),
    ('{idade}','Idade que o paciente completa hoje','35'),
    ('{empresa}','Nome da clínica','Duarte Odonto'),
]


def render_message(message,customer,tenant,day):
    parts=(customer.name or '').split()
    age=''
    if customer.birth_date and customer.birth_date<=day:
        age=str(day.year-customer.birth_date.year)
    return (message.replace('{nome_completo}',customer.name or 'cliente').replace('{nome}',parts[0] if parts else 'cliente')
            .replace('{idade}',age).replace('{empresa}',tenant.name))


def _tenant(user):
    if (not user.is_authenticated or not user.is_active or user.is_superuser or not user.tenant_id
            or user.role not in {'owner','tenant-admin','manager','reception'} or not is_healthcare_tenant(user.tenant)
            or user.tenant.archived_at or user.tenant.deleted_at):
        raise PermissionDenied
    return user.tenant


def can_configure(user):
    from finance.reception_permissions import allowed
    return user.role in {'owner','tenant-admin','manager'} or (user.role=='reception' and allowed(user,'aniversarios'))


def can_connect_whatsapp(user):
    from finance.reception_permissions import allowed
    return user.role in {'owner','tenant-admin','manager'} or (user.role=='reception' and allowed(user,'whatsapp'))


def usable(config):
    tenant=config.tenant
    if (not config.enabled or tenant.archived_at or tenant.deleted_at or not is_healthcare_tenant(tenant)
        or (settings.SUBSCRIPTION_ACCESS_ENFORCED and not subscription_allows_access(current_subscription(tenant)))):return False
    if config.channel=='whatsapp':
        return module_enabled(tenant,'whatsapp') and TenantWhatsAppConnection.objects.filter(tenant=tenant,enabled=True).exists()
    return config.channel=='email'


def destination(customer,channel):
    return whatsapp_number(customer.phone) if channel=='whatsapp' else customer.email


@transaction.atomic
def queue_tenant(tenant_id):
    config=BirthdaySettings.objects.select_for_update(of=('self',)).select_related('tenant').filter(tenant_id=tenant_id,enabled=True).first()
    if not config or not usable(config):return 0
    now=local_now(config.tenant);day=now.date()
    if not config.hour<=now.hour<21:return 0
    customers=Customer.objects.filter(tenant_id=tenant_id,active=True,consent_marketing=True,birth_date__month=day.month)
    customers=customers.exclude(birthday_deliveries__tenant_id=tenant_id,birthday_deliveries__year=day.year).order_by('pk')
    count=0
    for customer in customers.only('pk','tenant_id','name','phone','email','birth_date','active','consent_marketing')[:500]:
        if not is_birthday(customer.birth_date,day):continue
        target=destination(customer,config.channel)
        if not target or (config.channel=='whatsapp' and not 10<=len(target)<=15):continue
        text=render_message(config.message,customer,config.tenant,day)
        notice=Notification.objects.create(tenant_id=tenant_id,customer=customer,channel=config.channel,template_key='customer_birthday',
            destination=target,payload={'text':text,'subject':'Feliz aniversário!','birthday_date':day.isoformat()})
        BirthdayDelivery.objects.create(tenant_id=tenant_id,customer=customer,year=day.year,day=day,notification=notice)
        count+=1
    return count


def delivery_is_eligible(row, notification, config, when):
    return (
        row.tenant_id == notification.tenant_id == row.customer.tenant_id == config.tenant_id
        and row.customer.active and row.customer.consent_marketing
        and notification.customer_id == row.customer_id
        and when.date() == row.day and is_birthday(row.customer.birth_date, row.day)
        and config.hour <= when.hour < 21 and config.channel == notification.channel
        and destination(row.customer, config.channel) == notification.destination
    )


def validate_delivery(notification):
    row = BirthdayDelivery.objects.select_related('customer', 'tenant').filter(
        notification=notification, tenant_id=notification.tenant_id,
    ).first()
    config = BirthdaySettings.objects.filter(tenant_id=notification.tenant_id).select_related('tenant').first()
    if row and config and usable(config) and delivery_is_eligible(row, notification, config, local_now(row.tenant)):
        return row
    notification.status = Notification.Status.SKIPPED
    notification.save(update_fields=['status'])
    return None


def can_requeue(notification):
    return (
        notification.template_key == 'customer_birthday'
        and notification.status == Notification.Status.FAILED
        and not (notification.sent_at or notification.delivered_at or notification.provider_reference)
    )


class BirthdayRetryForm(forms.Form):
    delivery = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    send_at = forms.TimeField(required=False)


@transaction.atomic
def requeue_birthday(request, tenant, config, form):
    now = local_now(tenant)
    row = get_object_or_404(
        BirthdayDelivery.objects.filter(tenant=tenant, day=now.date()).select_related('customer'),
        pk=form.cleaned_data['delivery'],
    )
    notification = get_object_or_404(
        Notification.objects.select_for_update(), pk=row.notification_id, tenant=tenant,
    )
    send_at = form.cleaned_data['send_at']
    scheduled = datetime.combine(now.date(), send_at, tzinfo=now.tzinfo) if send_at else now
    if scheduled < now:
        messages.error(request, 'Escolha um horário futuro ou deixe o campo em branco para enfileirar agora.')
    elif not can_requeue(notification) or not usable(config) or not delivery_is_eligible(row, notification, config, scheduled):
        messages.error(request, 'A mensagem não pôde ser reprogramada. Confira a autorização, o canal e a janela de envio de hoje.')
    else:
        notification.status = Notification.Status.QUEUED
        notification.scheduled_at = scheduled
        notification.error_message = ''
        notification.save(update_fields=['status', 'scheduled_at', 'error_message'])
        append_audit(
            tenant=tenant, user=request.user, request=request, action='clinic.birthday.delivery.requeued',
            entity_type='Notification', entity_id=notification.pk,
            before={'status': Notification.Status.FAILED},
            after={'status': Notification.Status.QUEUED, 'scheduled_at': scheduled.isoformat()},
        )
        messages.success(request, 'Mensagem de aniversário reprogramada. Acompanhe a entrega nesta página.')
    return redirect('clinic-birthdays-today')


def send_birthday_whatsapp(notification,row):
    from .tenant_whatsapp import gateway
    body=notification.payload['text']
    sent=gateway(row.tenant,'POST','send',{'to':notification.destination,'text':body,
        'idempotencyKey':f'birthday_{row.tenant_id}_{row.customer_id}_{row.year}'})
    conversation,_=WhatsAppConversation.objects.get_or_create(tenant=row.tenant,wa_id=notification.destination,
        defaults={'customer':row.customer,'contact_name':row.customer.name,'last_message_at':timezone.now()})
    WhatsAppMessage.objects.get_or_create(tenant=row.tenant,provider_message_id=sent['id'],defaults={'conversation':conversation,
        'direction':'out','sender_type':'system','message_type':'text','body':body,'status':'sent','sent_at':timezone.now()})
    return sent['id']


class BirthdayForm(forms.ModelForm):
    class Meta:
        model=BirthdaySettings
        fields=['enabled','channel','hour','message']
        labels={'enabled':'Ativar felicitações automáticas','channel':'Canal de envio','hour':'Hora inicial do envio (fuso da clínica)','message':'Mensagem'}
        help_texts={'message':'Use as variáveis abaixo; o sistema troca cada uma pelos dados do paciente na hora do envio.',
                    'hour':'O sistema verifica a cada hora e envia a partir deste horário, até 20h59.'}
        widgets={'message':forms.Textarea(attrs={'rows':4})}
    def clean_message(self):
        import re
        value=self.cleaned_data['message']
        unknown=sorted(set(re.findall(r'\{[^{}]*\}',value))-{v for v,_,_ in VARIABLES})
        if unknown:raise forms.ValidationError('Variável desconhecida: '+', '.join(unknown)+'. Use '+', '.join(v for v,_,_ in VARIABLES)+'.')
        return value
    def clean_hour(self):
        value=self.cleaned_data['hour']
        if not 8<=value<=20:raise forms.ValidationError('Escolha uma hora entre 8h e 20h.')
        return value


@login_required
@never_cache
def configuration(request):
    tenant=_tenant(request.user)
    if not can_configure(request.user):raise PermissionDenied('A gestão configura as mensagens automáticas (ou a recepção, se o gestor liberar).')
    config,_=BirthdaySettings.objects.get_or_create(tenant=tenant)
    form=BirthdayForm(request.POST or None,instance=config)
    if request.method=='POST' and form.is_valid():
        form.save()
        append_audit(tenant=tenant,user=request.user,request=request,action='clinic.birthday.settings.saved',entity_type='BirthdaySettings',entity_id=config.pk,after={'enabled':config.enabled,'channel':config.channel})
        messages.success(request,'Automação de aniversário configurada.')
        return redirect('clinic-birthday-settings')
    rows=BirthdayDelivery.objects.filter(tenant=tenant).select_related('customer','notification').order_by('-day','-pk')[:100]
    from datetime import date
    _d=local_now(tenant).date()
    sample=Customer(name='Maria Souza Lima',birth_date=date(_d.year-35,_d.month,min(_d.day,28)))
    return render(request,'finance/clinic_birthdays.html',{'form':form,'rows':rows,'variables':VARIABLES,
        'preview':render_message(form['message'].value() or config.message,sample,tenant,local_now(tenant).date()),
        'connected':TenantWhatsAppConnection.objects.filter(tenant=tenant,enabled=True).exists(),
        'can_connect':can_connect_whatsapp(request.user)})


def _next_check(now):
    """Quando a verificação de hora em hora roda de novo (pela última execução registrada)."""
    try:
        from django_celery_beat.models import PeriodicTask
        task=PeriodicTask.objects.filter(task='communications.tasks.queue_customer_birthdays',enabled=True).first()
    except Exception:
        task=None
    if task and task.last_run_at:
        from datetime import timedelta
        nxt=timezone.localtime(task.last_run_at,now.tzinfo)+timedelta(hours=1)
        while nxt<now:nxt+=timedelta(hours=1)
        return nxt
    return None


@login_required
@never_cache
def today(request):
    """Aniversariantes do dia: quem faz aniversário hoje, se a felicitação já saiu e a hora programada pelo sistema."""
    tenant=_tenant(request.user)
    if not (can_configure(request.user) or can_connect_whatsapp(request.user)):
        raise PermissionDenied('O gestor não liberou os aniversariantes para a recepção.')
    config,_=BirthdaySettings.objects.get_or_create(tenant=tenant)
    may_requeue = can_configure(request.user)
    if request.method == 'POST':
        if not may_requeue:
            raise PermissionDenied
        form = BirthdayRetryForm(request.POST)
        if form.is_valid():
            return requeue_birthday(request, tenant, config, form)
        messages.error(request, 'Informe um horário válido para reprogramar a mensagem.')
        return redirect('clinic-birthdays-today')
    now=local_now(tenant);day=now.date()
    connected=TenantWhatsAppConnection.objects.filter(tenant=tenant,enabled=True).exists()
    live=None
    if connected and config.channel=='whatsapp':
        from .tenant_whatsapp import live_state
        live=live_state(tenant)  # o banco diz "ligado"; aqui é o estado real da sessão no WhatsApp
    working=usable(config)
    nxt=_next_check(now)
    start=now.replace(hour=config.hour,minute=0,second=0,microsecond=0)
    planned=max(start,nxt or now)
    if planned.date()!=day or planned.hour>=21:planned=None
    candidates=Customer.objects.filter(tenant=tenant,active=True,birth_date__isnull=False,
        birth_date__month=day.month).order_by('name')
    if day.month==2 and day.day==28 and not isleap(day.year):
        candidates=candidates.filter(birth_date__day__in=[28,29])
    else:
        candidates=candidates.filter(birth_date__day=day.day)
    deliveries={d.customer_id:d for d in BirthdayDelivery.objects.filter(tenant=tenant,year=day.year).select_related('notification')}
    rows=[]
    for customer in candidates:
        if not is_birthday(customer.birth_date,day):continue
        delivery=deliveries.get(customer.pk)
        notice=delivery.notification if delivery else None
        target=destination(customer,config.channel)
        if notice and notice.status=='sent':
            status,tone,when='Enviada','ok',notice.sent_at
        elif notice and notice.status=='queued':
            status,tone,when='Na fila de envio','wait',notice.scheduled_at
        elif notice:
            status,tone,when=f'Não enviada ({notice.get_status_display().lower()})','err',None
            if notice.error_message:status+=f': {notice.error_message[:120]}'
        elif not customer.consent_marketing:
            status,tone,when='Sem autorização para mensagens no cadastro','err',None
        elif not target or (config.channel=='whatsapp' and not 10<=len(target)<=15):
            status,tone,when=('Sem WhatsApp válido no cadastro' if config.channel=='whatsapp' else 'Sem e-mail no cadastro'),'err',None
        elif not config.enabled:
            status,tone,when='Automação desligada','err',None
        elif not working:
            status,tone,when=('WhatsApp da clínica desconectado' if config.channel=='whatsapp' else 'Envio indisponível'),'err',None
        elif now.hour>=21:
            status,tone,when='Fora do horário de envio (até 20h59)','err',None
        else:
            status,tone,when='Programada','wait',planned
        rows.append({'customer':customer,'age':day.year-customer.birth_date.year,'phone':customer.phone,
                     'status':status,'tone':tone,'when':when,
                     'retry_delivery': delivery.pk if (may_requeue and working and notice and can_requeue(notice)
                         and delivery_is_eligible(delivery, notice, config, now)) else None,
                     'text': notice.payload.get('text', '') if notice else render_message(config.message,customer,tenant,day)})
    return render(request,'finance/clinic_birthdays_today.html',{
        'rows':rows,'config':config,'day':day,'now':now,'connected':connected,'working':working,'next_check':nxt,
        'live':live,'live_problem':bool(live and live not in ('connected','connecting')),
        'planned':planned,'can_configure':can_configure(request.user),'can_connect':can_connect_whatsapp(request.user),
        'sent':sum(1 for r in rows if r['tone']=='ok'),
    })

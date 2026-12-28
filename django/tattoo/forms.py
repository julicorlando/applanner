from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from scheduling.customer_identity import contact_values
from scheduling.models import Professional, Service

from .images import clean_image
from .models import HealthForm, PortfolioItem, StudioSettings, TattooQuote

MAX_REFERENCES = 5


class MultipleImages(forms.ClearableFileInput):
    allow_multiple_selected = True


class ReferencesField(forms.FileField):
    widget = MultipleImages(attrs={"accept": "image/jpeg,image/png,image/webp", "multiple": True})

    def clean(self, data, initial=None):
        files = [item for item in (data if isinstance(data, (list, tuple)) else [data]) if item]
        if len(files) > MAX_REFERENCES:
            raise ValidationError(f"Envie até {MAX_REFERENCES} fotos.")
        return [clean_image(super(ReferencesField, self).clean(item, initial)) for item in files]


class QuoteRequestForm(forms.ModelForm):
    references = ReferencesField(label="Fotos de referência", required=False,
                                 help_text=f"Até {MAX_REFERENCES} fotos, 8 MB cada. Vale desenho, print ou foto do local do corpo.")
    consent = forms.BooleanField(label="Autorizo o estúdio a usar estes dados para responder meu orçamento")

    class Meta:
        model = TattooQuote
        fields = ["idea", "body_area", "size", "style", "color", "is_coverup", "professional", "unit", "name", "phone", "email"]
        widgets = {"idea": forms.Textarea(attrs={"rows": 4, "placeholder": "Ex.: um galho de oliveira fino, com o nome da minha avó"}),
                   "body_area": forms.TextInput(attrs={"placeholder": "Ex.: antebraço, parte de dentro"}),
                   "phone": forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
                   "name": forms.TextInput(attrs={"autocomplete": "name"})}

    def __init__(self, *args, tenant, unit=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["professional"].queryset = Professional.objects.filter(tenant=tenant, active=True).order_by("name")
        self.fields["professional"].empty_label = "Qualquer tatuador"
        self.fields["size"].choices = [("", "Selecione"), *TattooQuote.Size.choices]
        units = tenant.units.filter(active=True).order_by("-is_primary", "name")
        if units.count() > 1:
            self.fields["unit"].queryset = units
            self.fields["unit"].required = True
            self.fields["unit"].label = "Unidade"
            self.fields["unit"].initial = unit
        else:
            del self.fields["unit"]

    def clean(self):
        data = super().clean()
        if data.get("name") and data.get("phone"):
            try:
                data["name"], data["phone"], data["email"] = contact_values(data["name"], data["phone"], data.get("email"))
            except ValidationError as error:
                self.add_error("phone", error)
        professional, unit = data.get("professional"), data.get("unit")
        if professional and unit and not professional.works_in(unit):
            self.add_error("professional", "Este tatuador não atende na unidade escolhida.")
        return data


class QuoteReplyForm(forms.ModelForm):
    class Meta:
        model = TattooQuote
        fields = ["professional", "price", "deposit", "sessions", "session_minutes", "reply"]
        widgets = {"reply": forms.Textarea(attrs={"rows": 4}),
                   "price": forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
                   "deposit": forms.NumberInput(attrs={"min": "0", "step": "0.01"})}

    def __init__(self, *args, professionals, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["professional"].queryset = professionals
        self.fields["professional"].required = True
        for name in ("price", "sessions", "session_minutes"):
            self.fields[name].required = True
        self.initial["sessions"] = self.initial.get("sessions") or 1
        self.initial["session_minutes"] = self.initial.get("session_minutes") or 120

    def clean(self):
        data = super().clean()
        price, deposit = data.get("price"), data.get("deposit")
        if price is not None and price <= 0:
            self.add_error("price", "Informe um valor maior que zero.")
        if deposit is not None and deposit < 0:
            self.add_error("deposit", "O sinal não pode ser negativo.")
        if price is not None and deposit and deposit > price:
            self.add_error("deposit", "O sinal não pode ser maior que o valor total.")
        if data.get("sessions") is not None and not 1 <= data["sessions"] <= 50:
            self.add_error("sessions", "Informe de 1 a 50 sessões.")
        if data.get("session_minutes") is not None and not 15 <= data["session_minutes"] <= 720:
            self.add_error("session_minutes", "Informe de 15 a 720 minutos.")
        return data


class SessionForm(forms.Form):
    service = forms.ModelChoiceField(Service.objects.none(), label="Serviço")
    date = forms.DateField(label="Data", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    time = forms.TimeField(label="Início", widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
    minutes = forms.IntegerField(label="Duração (minutos)", min_value=15, max_value=720)
    price = forms.DecimalField(label="Valor desta sessão", min_value=0, max_digits=10, decimal_places=2)

    def __init__(self, *args, quote, services, **kwargs):
        super().__init__(*args, **kwargs)
        self.quote = quote
        self.fields["service"].queryset = services

    def clean(self):
        data = super().clean()
        if data.get("date") and data.get("time") and data.get("minutes"):
            zone = ZoneInfo(self.quote.tenant.timezone or "America/Recife")
            start = datetime.combine(data["date"], data["time"], zone)
            if start <= timezone.now():
                self.add_error("date", "Escolha um horário futuro.")
            data["starts_at"], data["ends_at"] = start, start + timedelta(minutes=data["minutes"])
        return data


class PortfolioForm(forms.ModelForm):
    authorized = forms.BooleanField(label="O cliente autorizou a publicação desta foto")

    class Meta:
        model = PortfolioItem
        fields = ["image", "title", "style", "professional"]
        widgets = {"image": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"})}

    def __init__(self, *args, professionals, own=None, **kwargs):
        super().__init__(*args, **kwargs)
        if own:
            del self.fields["professional"]
        else:
            self.fields["professional"].queryset = professionals
            self.fields["professional"].empty_label = "Do estúdio"

    def clean_image(self):
        return clean_image(self.cleaned_data["image"])


class StudioSettingsForm(forms.ModelForm):
    class Meta:
        model = StudioSettings
        fields = ["quotes_enabled", "consent_text", "aftercare_text"]
        widgets = {"consent_text": forms.Textarea(attrs={"rows": 9}), "aftercare_text": forms.Textarea(attrs={"rows": 9})}


class HealthAnswersForm(forms.Form):
    birth_date = forms.DateField(label="Data de nascimento", widget=forms.DateInput(attrs={"type": "date", "autocomplete": "bday"}))
    details = forms.CharField(label="Explique o que respondeu “Sim” (remédios, alergias, cuidados)", required=False,
                              max_length=2000, widget=forms.Textarea(attrs={"rows": 3}))
    signer_name = forms.CharField(label="Seu nome completo", max_length=150, min_length=5,
                                  widget=forms.TextInput(attrs={"autocomplete": "name"}))
    accept = forms.BooleanField(label="Li o termo, concordo e confirmo que as respostas são minhas e verdadeiras")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for key, label in HealthForm.QUESTIONS:
            self.fields[f"q_{key}"] = forms.ChoiceField(label=label, choices=[("no", "Não"), ("yes", "Sim")],
                                                        widget=forms.RadioSelect)

    @property
    def questions(self):
        return [self[f"q_{key}"] for key, _ in HealthForm.QUESTIONS]

    def clean_birth_date(self):
        born, today = self.cleaned_data["birth_date"], timezone.localdate()
        age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        if age < 0 or age > 120:
            raise ValidationError("Confira a data de nascimento.")
        if age < 18:
            raise ValidationError("Menores de 18 anos não podem assinar por aqui. Fale com o estúdio, junto com seu responsável legal.")
        return born

    def clean(self):
        data = super().clean()
        if any(data.get(f"q_{key}") == "yes" for key, _ in HealthForm.QUESTIONS) and not (data.get("details") or "").strip():
            self.add_error("details", "Explique as respostas marcadas com “Sim”.")
        return data

    def answers(self):
        data = self.cleaned_data
        return {"birth_date": data["birth_date"].isoformat(), "details": data["details"].strip(),
                **{key: data[f"q_{key}"] for key, _ in HealthForm.QUESTIONS}}

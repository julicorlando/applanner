from django.core.exceptions import PermissionDenied
from django.db.models import Q

from accounts.permissions import has_capability
from core.barber_reception import assigned_unit, is_tattoo_business
from scheduling.models import Professional

MANAGERS = {"owner", "manager", "tenant-admin", "barber-manager"}


class Studio:
    """Quem está usando a tela do estúdio e o que essa pessoa pode ver."""

    def __init__(self, request):
        from core.portal import _tenant
        self.user = user = request.user
        self.tenant = _tenant(request)
        if not self.tenant or not is_tattoo_business(self.tenant):
            raise PermissionDenied("Esta área é para estúdios de tatuagem.")
        self.manager = user.is_superuser or user.role in MANAGERS
        self.own = self.unit = None
        if self.manager:
            return
        if user.role == "professional":
            self.own = Professional.objects.filter(tenant=self.tenant, user=user, active=True).first()
            if self.own is None:
                raise PermissionDenied("Sua conta não está ligada a um tatuador ativo.")
        elif user.role == "reception" and has_capability(user, "agenda.manage"):
            self.unit = assigned_unit(user)
            if self.unit is None:
                raise PermissionDenied("Peça à gestão para vincular sua conta a uma unidade ativa.")
        else:
            raise PermissionDenied("Esta função não está disponível para o seu acesso.")

    def require_manager(self):
        if not self.manager:
            raise PermissionDenied("Somente a gestão do estúdio pode alterar isto.")

    @property
    def professionals(self):
        rows = Professional.objects.filter(tenant=self.tenant, active=True)
        if self.own:
            rows = rows.filter(pk=self.own.pk)
        elif self.unit:
            rows = rows.for_unit(self.unit)
        return rows.order_by("name")

    def quotes(self):
        from .models import TattooQuote
        rows = TattooQuote.objects.filter(tenant=self.tenant)
        if self.own:
            free = Q(professional__isnull=True)
            if self.own.unit_id and not self.own.is_manager:
                free &= Q(unit__isnull=True) | Q(unit_id=self.own.unit_id)
            rows = rows.filter(Q(professional=self.own) | free)
        elif self.unit:
            rows = rows.filter(Q(unit=self.unit) | Q(unit__isnull=True))
        return rows

    def health_forms(self):
        from .models import HealthForm
        rows = HealthForm.objects.filter(tenant=self.tenant)
        if self.own:
            rows = rows.filter(Q(professional=self.own) | Q(quote__professional=self.own))
        elif self.unit:
            rows = rows.filter(Q(quote__isnull=True) | Q(quote__unit=self.unit) | Q(quote__unit__isnull=True))
        return rows.distinct()

    @property
    def can_read_health(self):
        """A recepção acompanha se a ficha foi assinada, sem ver as respostas de saúde."""
        return self.manager or self.own is not None

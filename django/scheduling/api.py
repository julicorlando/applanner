from datetime import date

from django.db.models import Q
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .availability import AvailabilityService
from accounts.permissions import has_capability
from core.barber_reception import assigned_unit, is_barber_reception, today_start
from .models import Professional, Service


class AvailabilityAPIView(APIView):
    permission_classes=[permissions.IsAuthenticated]

    def get(self,request):
        tenant=getattr(request,"tenant",None)
        if tenant is None:
            return Response({"detail":"Tenant não identificado."},status=status.HTTP_403_FORBIDDEN)

        try:
            service_id=int(request.query_params["service_id"])
            professional_id=int(request.query_params["professional_id"])
            day=date.fromisoformat(request.query_params["date"])
        except (KeyError,TypeError,ValueError):
            return Response(
                {"detail":"Informe service_id, professional_id e date=YYYY-MM-DD."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if is_barber_reception(request.user):
            unit = assigned_unit(request.user)
            if (not unit or unit.tenant_id != tenant.pk or not has_capability(request.user, "agenda.manage")
                    or not Professional.objects.filter(pk=professional_id, tenant=tenant, active=True).for_unit(unit).exists()
                    or not Service.objects.filter(pk=service_id, tenant=tenant, active=True)
                    .filter(Q(unit=unit) | Q(unit__isnull=True)).exists()):
                return Response({"detail": "Serviço ou profissional indisponível na sua unidade."},
                                status=status.HTTP_403_FORBIDDEN)
            if day < today_start(tenant).date():
                return Response({"date": day.isoformat(), "slots": []})
        slots=AvailabilityService().slots(
            tenant=tenant,
            service_id=service_id,
            professional_id=professional_id,
            day=day,
            public_rules=False,
        )
        return Response({"date":day.isoformat(),"slots":slots})

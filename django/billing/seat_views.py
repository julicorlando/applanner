from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from .seat_self_service import MANAGERS, add_professional_seat, remove_professional_seat, summary


@login_required
@never_cache
def professional_seats(request):
    user = request.user
    if not user.tenant_id or user.role not in MANAGERS:
        raise PermissionDenied("Somente o gestor da empresa vê os profissionais do plano.")
    tenant = user.tenant
    if request.method == "POST":
        try:
            if request.POST.get("action") == "add":
                if request.POST.get("confirm") != "yes":
                    raise ValidationError("Marque a confirmação do novo valor da mensalidade.")
                adjustment = add_professional_seat(tenant=tenant, user=user)
                messages.success(request, f"+1 profissional liberado. A mensalidade agora é R$ {adjustment.new_amount}. "
                                          "Já pode cadastrar o novo profissional.")
            elif request.POST.get("action") == "remove":
                remove_professional_seat(tenant=tenant, user=user)
                messages.success(request, "Vaga removida e mensalidade atualizada.")
            else:
                raise PermissionDenied
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("billing-professional-seats")
    return render(request, "billing/professional_seats.html", {"info": summary(tenant)})

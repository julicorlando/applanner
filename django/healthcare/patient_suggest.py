"""Live patient suggestions while typing a name ("Jul" -> Julia, Juliana, Juliano...)."""
import re
import unicodedata

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import JsonResponse
from django.urls import reverse
from django.views.decorators.cache import never_cache

from scheduling.models import Customer

LIMIT = 8


ACCENTS = {"a": "aáàâãä", "e": "eéèêë", "i": "iíìîï", "o": "oóòôõö", "u": "uúùûü", "c": "cç", "n": "nñ"}


def _pattern(query):
    """Accent- and case-proof regex body: "jul" also finds "Júlia"."""
    folded = "".join(ch for ch in unicodedata.normalize("NFD", query.lower()) if not unicodedata.combining(ch))
    parts = []
    for ch in folded:
        if ch in ACCENTS:
            parts.append("[" + ACCENTS[ch] + ACCENTS[ch].upper() + "]")
        elif ch.isspace():
            parts.append(r"\s+")
        elif ch.isalnum():
            parts.append("[" + ch + ch.upper() + "]")
        else:
            parts.append(re.escape(ch))
    return "".join(parts)


def _digits(value):
    return "".join(ch for ch in value or "" if ch.isdigit())


def visible_patients(user):
    """Same patients the user can already find on the search pages; nothing more."""
    from .patient_record import access, shared_patients
    try:
        access(user)
        return shared_patients(user), True
    except PermissionDenied:
        pass
    if not user.tenant_id or user.role == "customer":
        return Customer.objects.none(), False
    from .patient_scope import patients_for
    return patients_for(user, administrative=True), False


def search(user, query, *, include_inactive=False):
    query = (query or "").strip()[:80]
    if len(query) < 2:
        return []
    rows, dental = visible_patients(user)
    if not include_inactive:
        rows = rows.filter(active=True)
    digits = _digits(query)
    body = _pattern(query)
    starts = r"^" + body
    match = Q(name__iregex=starts) | Q(name__iregex=r"\s" + body)
    if len(digits) >= 4:
        match |= Q(phone__contains=digits)
    if "@" in query:
        match |= Q(email__icontains=query)
    rows = (rows.filter(match)
            .annotate(rank=Case(When(name__iregex=starts, then=Value(0)), default=Value(1),
                                output_field=IntegerField()))
            .order_by("rank", "name", "pk")
            .values("pk", "name", "phone")
            .distinct()[:LIMIT])
    record_ok = False
    if dental:
        from finance.reception_permissions import allowed
        record_ok = allowed(user, "prontuarios")
    results = []
    for row in rows:
        phone = _digits(row["phone"])
        url = (reverse("dental-patient-record", args=[row["pk"]]) if record_ok
               else reverse("customer-history", args=[row["pk"]]))
        results.append({"id": row["pk"], "name": row["name"],
                        "phone": f"•••• {phone[-4:]}" if len(phone) >= 4 else "", "url": url})
    return results


@login_required
@never_cache
def patient_suggestions(request):
    return JsonResponse({"results": search(request.user, request.GET.get("q"),
                                           include_inactive=request.GET.get("inativos") == "1")})

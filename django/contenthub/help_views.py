import json

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import F
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.http import require_GET, require_POST

from . import help as service
from .models import HelpArticle, HelpQuestion


def _user(request):
    user = request.user
    if not user.is_active or not (user.tenant_id or user.is_superuser):
        raise PermissionDenied
    return user


def _support_url():
    try:
        return reverse("public-master-whatsapp-chat")
    except NoReverseMatch:
        return ""


@login_required
@require_GET
def suggestions(request):
    user = _user(request)
    path = request.GET.get("path", "")[:255]
    items = service.visible_articles(user) if request.GET.get("all") else service.suggestions(user, path)
    return JsonResponse({"results": [service.as_dict(a) for a in items], "support_url": _support_url()})


@login_required
@require_GET
def search(request):
    user = _user(request)
    query = request.GET.get("q", "").strip()[:300]
    path = request.GET.get("path", "")[:255]
    final = request.GET.get("final") == "1"
    if len(query) < 2:
        return JsonResponse({"results": [], "source": "none", "question": None})
    ranked = service.search(user, query, path)
    good = [a for s, a in ranked if s >= service.MIN_SCORE]
    source = HelpQuestion.Source.SEARCH if good else HelpQuestion.Source.NONE
    results = good
    if final and not good:
        picked = service.ai_pick(user, query, service.visible_articles(user))
        if picked:
            results, source = picked, HelpQuestion.Source.AI
    if not results:
        # Weak matches still help ("Talvez seja isto"), but count as unanswered for the Master.
        results = [a for s, a in ranked][:3]
    question = None
    if final:
        question = HelpQuestion.objects.create(
            tenant_id=user.tenant_id, user=user, question=query, path=path,
            article=results[0] if results and source != HelpQuestion.Source.NONE else None, source=source,
        ).pk
    return JsonResponse({
        "results": [service.as_dict(a) for a in results],
        "source": source, "question": question, "support_url": _support_url(),
    })


@login_required
@require_POST
def opened(request, slug):
    _user(request)
    HelpArticle.objects.filter(slug=slug, active=True).update(views=F("views") + 1)
    return JsonResponse({"ok": True})


@login_required
@require_POST
def feedback(request):
    user = _user(request)
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        data = {}
    article = get_object_or_404(HelpArticle, slug=str(data.get("article", ""))[:120], active=True)
    helpful = data.get("helpful") is True
    field = "helpful_yes" if helpful else "helpful_no"
    HelpArticle.objects.filter(pk=article.pk).update(**{field: F(field) + 1})
    question_id = data.get("question")
    if isinstance(question_id, int):
        HelpQuestion.objects.filter(pk=question_id, user=user).update(helpful=helpful, article=article)
    return JsonResponse({"ok": True})


@login_required
def center(request):
    """Página com todos os tutoriais (link "Ver todos" do popup)."""
    user = _user(request)
    query = request.GET.get("q", "").strip()[:300]
    articles = [a for _, a in service.search(user, query, limit=30)] if query else service.visible_articles(user)
    return render(request, "contenthub/help_center.html", {
        "articles": [service.as_dict(a) for a in articles], "query": query, "support_url": _support_url(),
    })


@login_required
def master_questions(request):
    from core.master import _guard
    _guard(request.user)
    only = request.GET.get("filtro", "pendentes")
    rows = HelpQuestion.objects.select_related("tenant", "article", "user")
    if only == "pendentes":
        from django.db.models import Q
        rows = rows.filter(Q(source=HelpQuestion.Source.NONE) | Q(helpful=False))
    articles = HelpArticle.objects.order_by("sort_order", "title")
    return render(request, "master/help_questions.html", {"rows": rows[:300], "only": only, "articles": articles})

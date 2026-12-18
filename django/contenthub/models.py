from django.conf import settings
from django.db import models
from core.models import TimeStampedModel


class BlogPost(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT="draft","Rascunho"
        PUBLISHED="published","Publicado"
        ARCHIVED="archived","Arquivado"

    title=models.CharField(max_length=180)
    slug=models.SlugField(max_length=190,unique=True)
    excerpt=models.CharField(max_length=320)
    content=models.TextField()
    cover=models.ImageField(upload_to="blog/",blank=True)
    status=models.CharField(max_length=16,choices=Status.choices,default=Status.DRAFT,db_index=True)
    featured=models.BooleanField(default=False)
    meta_title=models.CharField(max_length=180,blank=True)
    meta_description=models.CharField(max_length=320,blank=True)
    author=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="blog_posts")
    published_at=models.DateTimeField(null=True,blank=True)

    class Meta:
        indexes=[models.Index(fields=["status","published_at"],name="content_blog_public_idx")]


class PlatformHomepage(models.Model):
    """Conteúdo público da página inicial, editável pelo Master."""
    logo=models.ImageField(upload_to="platform/",blank=True)
    logo_light=models.ImageField(upload_to="platform/",blank=True)
    logo_dark=models.ImageField(upload_to="platform/",blank=True)
    favicon=models.ImageField(upload_to="platform/",blank=True)
    hero_title=models.CharField(max_length=160,default="Transforme horários livres em clientes.")
    hero_description=models.CharField(max_length=400,default="Receba agendamentos online, organize sua equipe e acompanhe as vendas no mesmo lugar.")
    closing_title=models.CharField(max_length=160,default="Organize hoje. Escale amanhã.")
    medical_segment_visible=models.BooleanField(default=False)
    updated_at=models.DateTimeField(auto_now=True)


class LandingPage(TimeStampedModel):
    slug=models.SlugField(max_length=120)
    locale=models.CharField(max_length=10,default="pt-br")
    segment=models.CharField(max_length=40,blank=True)
    headline=models.CharField(max_length=160)
    subheadline=models.CharField(max_length=320,blank=True)
    body=models.TextField(blank=True)
    cta_label=models.CharField(max_length=60,blank=True)
    cta_url=models.CharField(max_length=255,blank=True)
    seo_title=models.CharField(max_length=70,blank=True)
    seo_description=models.CharField(max_length=180,blank=True)
    active=models.BooleanField(default=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["slug","locale"],name="uq_landing_locale")]


class PublicReview(models.Model):
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="public_reviews")
    customer_name=models.CharField(max_length=120)
    rating=models.PositiveSmallIntegerField()
    comment=models.CharField(max_length=500)
    active=models.BooleanField(default=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes=[models.Index(fields=["tenant","active","created_at"],name="content_review_tenant_idx")]


class FAQItem(TimeStampedModel):
    question=models.CharField(max_length=220)
    answer=models.TextField()
    sort_order=models.PositiveSmallIntegerField(default=0)
    active=models.BooleanField(default=True)

    class Meta:
        ordering=["sort_order","id"]

    def __str__(self):
        return self.question


class HelpArticle(TimeStampedModel):
    """Tutorial curto da central de ajuda, mostrado no popup "Ajuda"."""
    class Audience(models.TextChoices):
        ALL="all","Todas as empresas"
        CLINIC="clinic","Clínicas (saúde)"
        DENTAL="dental","Clínicas odontológicas"

    slug=models.SlugField(max_length=120,unique=True)
    title=models.CharField("Pergunta / título",max_length=160)
    summary=models.CharField("Resumo",max_length=260)
    keywords=models.TextField("Palavras-chave e sinônimos",blank=True,help_text="Separe por vírgula. Ex.: sangria, retirada, tirar dinheiro")
    steps=models.TextField("Passo a passo",help_text="Um passo por linha.")
    tip=models.CharField("Dica",max_length=300,blank=True)
    url_name=models.CharField("Tela (nome da rota)",max_length=80,blank=True,help_text="Rota sem parâmetros, ex.: clinic-cash-panel")
    url_label=models.CharField("Texto do botão",max_length=60,blank=True)
    contexts=models.TextField("Telas onde sugerir",blank=True,help_text="Um início de endereço por linha, ex.: /app/clinica/financeiro/")
    audience=models.CharField("Público",max_length=12,choices=Audience.choices,default=Audience.ALL)
    managers_only=models.BooleanField("Somente gestor",default=False)
    sort_order=models.PositiveSmallIntegerField("Ordem",default=100)
    active=models.BooleanField("Ativo",default=True)
    views=models.PositiveIntegerField("Visualizações",default=0)
    helpful_yes=models.PositiveIntegerField("Resolveu",default=0)
    helpful_no=models.PositiveIntegerField("Não resolveu",default=0)

    class Meta:
        ordering=["sort_order","title"]

    def __str__(self):
        return self.title

    def step_list(self):
        return [line.strip().lstrip("-•").strip() for line in self.steps.splitlines() if line.strip()]


class HelpQuestion(models.Model):
    """Pergunta digitada no botão Ajuda, para o Master melhorar os tutoriais."""
    class Source(models.TextChoices):
        SEARCH="search","Busca"
        AI="ai","IA escolheu o tutorial"
        NONE="none","Sem resposta"

    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,null=True,blank=True,related_name="help_questions")
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True,related_name="help_questions")
    question=models.CharField("Pergunta",max_length=300)
    path=models.CharField("Tela",max_length=255,blank=True)
    article=models.ForeignKey(HelpArticle,on_delete=models.SET_NULL,null=True,blank=True,related_name="questions")
    source=models.CharField("Origem",max_length=8,choices=Source.choices,default=Source.SEARCH)
    helpful=models.BooleanField("Resolveu",null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering=["-created_at"]
        indexes=[models.Index(fields=["source","created_at"],name="content_helpq_source_idx")]

    def __str__(self):
        return self.question

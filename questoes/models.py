# questoes/models.py

from io import BytesIO

from django.conf import settings
from django.core.files.uploadedfile import InMemoryUploadedFile
from django.db import models
from PIL import Image

# ==========================================
# NOVA HIERARQUIA: SEMESTRE -> PERÍODO
# ==========================================


class Semestre(models.Model):
    nome = models.CharField(max_length=20, unique=True, help_text="Ex: 2025.1, 2025.2")
    ativo = models.BooleanField(default=True, help_text="Marque como ativo para o semestre corrente.")

    class Meta:
        verbose_name = "Semestre"
        verbose_name_plural = "Semestres"
        ordering = ["-nome"]

    def __str__(self):
        return self.nome


class Periodo(models.Model):
    nome = models.CharField(max_length=100, help_text="Ex: 1º Período")
    ativo = models.BooleanField(default=True, help_text="Desmarque para arquivar um cadastro de período.")
    # Novo campo para vincular ao Semestre
    semestre = models.ForeignKey(
        Semestre, on_delete=models.CASCADE, related_name="periodos", null=True, blank=True
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["semestre", "nome"], name="periodo_nome_por_semestre")]

    def __str__(self):
        if self.semestre:
            return f"{self.nome} ({self.semestre.nome})"
        return self.nome


class ComponenteCurricular(models.Model):
    nome = models.CharField(max_length=200, help_text="Ex: Anatomia Humana")
    periodo = models.ForeignKey(Periodo, on_delete=models.CASCADE, related_name="componentes")
    numero_questoes_prova = models.PositiveIntegerField(
        default=5, help_text="Número de questões a serem selecionadas para a prova."
    )
    consolidado_em = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        related_name="cadastros_unificados",
        null=True,
        blank=True,
        editable=False,
        help_text="Cadastro compartilhado que substitui este componente, preservando links antigos.",
    )

    @property
    def canonico(self):
        return self.consolidado_em if self.consolidado_em_id else self

    def ids_compartilhados(self):
        return {self.pk, *self.cadastros_unificados.values_list("pk", flat=True)}

    def __str__(self):
        return f"{self.nome} ({self.periodo.nome})"


# ==========================================
# MODELO PRINCIPAL DE QUESTÃO
# ==========================================


class QuestoesAtivasManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(excluida_em__isnull=True)


class Questao(models.Model):
    objects = QuestoesAtivasManager()
    todos_objetos = models.Manager()

    class Meta:
        base_manager_name = "todos_objetos"

    STATUS_APROVADOS = ("APROVADA", "APROVADA_SUGESTOES")
    STATUS_CHOICES = [
        ("PENDENTE", "Pendente de Validação"),
        ("APROVADA", "Aprovada"),
        ("APROVADA_SUGESTOES", "Aprovada com sugestões de ajustes"),
        ("REPROVADA", "Precisa de Revisões"),
    ]

    TIPO_QUESTAO_CHOICES = [
        ("RESPOSTA_UNICA", "Resposta Única"),
        ("MULTIPLA_ESCOLHA", "Resposta Múltipla"),
        ("ASSERCAO_RAZAO", "Asserção-Razão"),
    ]

    DIFICULDADE_PREVISTA_CHOICES = [
        ("EF", "Extremamente fácil"),
        ("F", "Fácil"),
        ("M", "Média"),
        ("D", "Difícil"),
        ("ED", "Extremamente difícil"),
    ]

    BLOOM_CHOICES = [
        ("LE", "Lembrar"),
        ("CO", "Compreender"),
        ("AP", "Aplicar"),
        ("AN", "Analisar"),
        ("AV", "Avaliar"),
        ("CR", "Criar"),
    ]

    USO_PROVA_CHOICES = [
        ("INTEGRADA", "Apenas Prova Integrada"),
        ("SIMULADO", "Apenas Simulado"),
        ("REPOSICAO", "Apenas Reposição"),
        ("RESIDENCIA", "Apenas Residência"),
        ("AMBAS", "Integrada e Reposição"),
    ]

    # Identificação e Classificação
    professor_nome = models.CharField(max_length=200)
    professor_email = models.EmailField()
    componente = models.ForeignKey(ComponenteCurricular, on_delete=models.CASCADE, related_name="questoes")
    tipo_questao = models.CharField(max_length=20, choices=TIPO_QUESTAO_CHOICES, default="RESPOSTA_UNICA")
    uso_prova = models.CharField(max_length=20, choices=USO_PROVA_CHOICES, default="INTEGRADA")
    # Classificação informada pelo elaborador (opcional; não bloqueia o envio).
    tema = models.CharField("Tema", max_length=200, blank=True, default="")
    dificuldade_prevista = models.CharField(
        "Dificuldade prevista", max_length=2, choices=DIFICULDADE_PREVISTA_CHOICES, blank=True, default=""
    )
    bloom_elaborador = models.CharField(
        "Taxonomia de Bloom (elaborador)", max_length=2, choices=BLOOM_CHOICES, blank=True, default=""
    )
    referencial = models.TextField("Referencial bibliográfico", blank=True, default="")
    combinacoes_personalizadas = models.JSONField(
        "Combinações finais A–D",
        default=list,
        blank=True,
        help_text="Vazio mantém a geração automática de combinações de resposta múltipla.",
    )
    enviada_em = models.DateTimeField(
        "Data de envio", auto_now_add=True, null=True, blank=True, db_index=True
    )
    excluida_em = models.DateTimeField("Excluída em", null=True, blank=True, editable=False, db_index=True)
    excluida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="questoes_excluidas",
        verbose_name="Excluída por",
    )

    # Conteúdo
    texto_base = models.TextField(blank=True, null=True)
    imagem = models.ImageField(upload_to="imagens_questoes/", blank=True, null=True)
    enunciado = models.TextField()
    proposicao_dois = models.TextField(
        blank=True, null=True, help_text="Usado apenas para questões de Asserção-Razão."
    )

    # Gabarito e Validação
    justificativa = models.TextField(help_text="Justificativa da resposta correta e dos distratores.")
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDENTE",
        help_text="Questões aprovadas serão usadas nas provas. A classificação Precisa de Revisões gera uma devolutiva ao professor.",
    )
    comentario_validacao = models.TextField(
        blank=True,
        null=True,
        help_text="Orientações do avaliador ao aprovar ou solicitar revisões da questão.",
    )
    notified_status = models.CharField(max_length=20, blank=True, default="", editable=False)

    def __str__(self):
        return (self.enunciado[:50] + "...") if self.enunciado else "(Questão sem enunciado)"

    @property
    def enunciado_para_prova(self):
        from .exam_text import enunciado_para_prova

        return enunciado_para_prova(self)

    # Lógica de compressão mantida do arquivo original
    def save(self, *args, **kwargs):
        if self.imagem and not self.imagem._committed and not getattr(self, "_imagem_comprimida", False):
            try:
                img = Image.open(self.imagem)

                if img.mode != "RGB":
                    img = img.convert("RGB")

                max_width = 800
                if img.width > max_width:
                    ratio = max_width / float(img.width)
                    new_height = int(float(img.height) * float(ratio))
                    img = img.resize((max_width, new_height), Image.Resampling.LANCZOS)

                output = BytesIO()
                img.save(output, format="JPEG", quality=70)
                output.seek(0)

                nome_original = self.imagem.name.split(".")[0]
                novo_nome = f"{nome_original}_comprimida.jpg"

                self.imagem = InMemoryUploadedFile(
                    output, "ImageField", novo_nome, "image/jpeg", output.getbuffer().nbytes, None
                )

                self._imagem_comprimida = True

            except Exception as e:
                print(f"Erro ao comprimir imagem da questão ID {self.id}: {e}")

        super().save(*args, **kwargs)


class QuestaoExcluida(Questao):
    class Meta:
        proxy = True
        verbose_name = "Questão excluída (histórico)"
        verbose_name_plural = "Questões excluídas (histórico)"
        default_permissions = ()


# ==========================================
# ALTERNATIVAS E CONFIGURAÇÕES DE IA
# ==========================================


class Alternativa(models.Model):
    questao = models.ForeignKey(Questao, on_delete=models.CASCADE, related_name="alternativas")
    texto = models.CharField(max_length=500, help_text="Texto da alternativa.")
    eh_correta = models.BooleanField(default=False, help_text="Marque se for a correta.")

    def __str__(self):
        return self.texto[:50]


class AIPrompt(models.Model):
    nome = models.CharField(max_length=100, unique=True)
    texto_prompt = models.TextField()
    ativo = models.BooleanField(default=True)

    def __str__(self):
        return self.nome


class SubmissionReceipt(models.Model):
    """Durable idempotency key; inserted and completed in one transaction."""

    token = models.UUIDField(primary_key=True, editable=False)
    questao = models.OneToOneField(
        Questao, on_delete=models.SET_NULL, null=True, related_name="submission_receipt"
    )
    created_at = models.DateTimeField(auto_now_add=True)


class ImportacaoQuestao(models.Model):
    """Recibo permanente: exclusões não apagam a identidade da importação."""

    origem = models.ForeignKey(
        Questao,
        on_delete=models.SET_NULL,
        null=True,
        related_name="importacoes",
    )
    origem_identificador = models.PositiveBigIntegerField(editable=False)
    componente_origem = models.CharField(max_length=200, editable=False)
    copia = models.OneToOneField(
        Questao,
        on_delete=models.SET_NULL,
        null=True,
        related_name="importacao",
    )
    receptor = models.ForeignKey(ComponenteCurricular, on_delete=models.PROTECT)
    semestre = models.ForeignKey(Semestre, on_delete=models.PROTECT)
    responsavel = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    comentario_origem = models.TextField(blank=True, default="", editable=False)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "registro de importação"
        verbose_name_plural = "registros de importação"
        permissions = [("importar_questoes", "Pode importar questões entre componentes")]
        constraints = [
            models.UniqueConstraint(
                fields=["origem_identificador", "receptor"],
                name="questao_origem_receptor_unicos",
            )
        ]

    def __str__(self):
        return f"Questão {self.origem_identificador} → {self.receptor}"


class ProvaGerada(models.Model):
    """Registro leve de cada prova aberta, para reimprimir apenas o cartão.

    Guarda apenas a seleção ordenada de questões e a identificação impressa;
    o cartão é sempre recalculado e conferido pelo código da prova.
    """

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    questao_ids = models.JSONField()
    tipo_prova = models.CharField(max_length=20)
    codigo = models.CharField(max_length=13)
    titulo_topo = models.CharField(max_length=120)
    periodo_prova = models.CharField(max_length=60, blank=True)
    turma_prova = models.CharField(max_length=40, blank=True)
    semestre_letivo = models.CharField(max_length=200, blank=True)
    criada_em = models.DateTimeField(auto_now_add=True)
    atualizada_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-atualizada_em", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["usuario", "codigo", "tipo_prova", "periodo_prova", "turma_prova"],
                name="prova_gerada_unica",
            )
        ]

    def __str__(self):
        return f"{self.titulo_topo} · {self.codigo}"

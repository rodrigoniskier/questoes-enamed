from django.conf import settings
from django.db import models


class Perfil(models.Model):
    """Âncora das permissões do sistema de qualidade; não cria tabela."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = [
            ("ver_paineis_agregados", "Pode ver painéis e indicadores agregados"),
            ("ver_dados_identificados", "Pode ver dados identificados de estudantes"),
            ("exportar_agregado", "Pode exportar relatórios agregados"),
            ("exportar_identificado", "Pode exportar relatórios com identificação de estudantes"),
            ("ver_observacoes_naped", "Pode ver observações restritas ao NAPED"),
            ("gerenciar_classificacao", "Pode classificar e revisar itens"),
            ("administrar_importacoes", "Pode importar e substituir dados"),
            ("gerenciar_configuracao", "Pode alterar faixas, metas e parâmetros da análise"),
        ]


class AuditoriaQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise PermissionError("O registro de acessos é imutável.")

    def delete(self):
        raise PermissionError("O registro de acessos é imutável.")


class AcessoAuditoria(models.Model):
    """Registro imutável de acessos a dados identificados, exportações e alterações de configuração."""

    class Acao(models.TextChoices):
        VISUALIZAR_IDENTIFICADO = "VISUALIZAR_IDENTIFICADO", "Visualização de dado identificado"
        EXPORTAR_AGREGADO = "EXPORTAR_AGREGADO", "Exportação agregada"
        EXPORTAR_IDENTIFICADO = "EXPORTAR_IDENTIFICADO", "Exportação identificada"
        IMPORTAR = "IMPORTAR", "Importação"
        CONFIGURAR = "CONFIGURAR", "Alteração de configuração"

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+", editable=False
    )
    usuario_login = models.CharField(max_length=150, editable=False)
    acao = models.CharField(max_length=30, choices=Acao.choices, editable=False)
    recurso = models.CharField(max_length=120, editable=False)
    filtros = models.JSONField(default=dict, editable=False)
    criado_em = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = AuditoriaQuerySet.as_manager()

    class Meta:
        ordering = ["-criado_em", "-pk"]
        verbose_name = "acesso auditado"
        verbose_name_plural = "acessos auditados"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise PermissionError("O registro de acessos é imutável.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("O registro de acessos é imutável.")

    def __str__(self):
        return f"{self.criado_em:%d/%m/%Y %H:%M} · {self.usuario_login} · {self.get_acao_display()}"


class PrazoEnvio(models.Model):
    """Prazo de envio ou reenvio de questões em um semestre (data limite inclusiva, fuso local)."""

    class Tipo(models.TextChoices):
        INTEGRADA = "INTEGRADA", "Envio — Prova Integrada"
        REPOSICAO = "REPOSICAO", "Envio — Reposição"
        REENVIO = "REENVIO", "Reenvio após revisão"

    semestre = models.ForeignKey("questoes.Semestre", on_delete=models.CASCADE, related_name="prazos_envio")
    tipo = models.CharField(max_length=12, choices=Tipo.choices)
    data_limite = models.DateField()

    class Meta:
        ordering = ["semestre_id", "data_limite"]
        constraints = [models.UniqueConstraint(fields=["semestre", "tipo"], name="prazo_unico_por_tipo")]
        verbose_name = "prazo de envio"
        verbose_name_plural = "prazos de envio"

    def __str__(self):
        return f"{self.semestre} · {self.get_tipo_display()} · {self.data_limite:%d/%m/%Y}"


class CriterioChecklist(models.Model):
    """Critério do Check List técnico-pedagógico (Apêndice B do Manual)."""

    class Aplicacao(models.TextChoices):
        TODOS = "TODOS", "Todos os itens"
        UNICA = "UNICA", "Resposta única"
        MULTIPLA = "MULTIPLA", "Resposta múltipla"
        ASSERCAO = "ASSERCAO", "Asserção-razão"

    numero = models.PositiveSmallIntegerField(unique=True)
    aplicacao = models.CharField(max_length=10, choices=Aplicacao.choices)
    texto = models.TextField()
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["numero"]
        verbose_name = "critério do check list"
        verbose_name_plural = "critérios do check list"

    def __str__(self):
        return f"{self.numero}. {self.texto[:60]}"


class AvaliacaoChecklist(models.Model):
    """Resposta do NAPED a um critério para uma questão (uma por questão e critério)."""

    class Situacao(models.TextChoices):
        ATENDE = "ATENDE", "Atende"
        NAO_ATENDE = "NAO_ATENDE", "Não atende"
        NAO_SE_APLICA = "NAO_SE_APLICA", "Não se aplica"

    questao = models.ForeignKey("questoes.Questao", on_delete=models.CASCADE, related_name="+")
    criterio = models.ForeignKey(CriterioChecklist, on_delete=models.PROTECT, related_name="avaliacoes")
    situacao = models.CharField(max_length=14, choices=Situacao.choices)
    avaliador = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+", editable=False
    )
    atualizada_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["questao", "criterio"], name="checklist_unico")]


class ObservacaoNaped(models.Model):
    """Observação interna do NAPED; nunca é exibida a quem não tem `ver_observacoes_naped`."""

    questao = models.ForeignKey("questoes.Questao", on_delete=models.CASCADE, related_name="+")
    texto = models.TextField(max_length=5000)
    autor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+", editable=False
    )
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criada_em", "-pk"]


class ItemMatriz(models.Model):
    """Item do catálogo da Matriz de Referência Comum (Portaria Inep nº 478/2025)."""

    class Tipo(models.TextChoices):
        AREA = "AREA", "Área de formação (art. 3º)"
        COMPETENCIA = "COMPETENCIA", "Competência (art. 6º)"
        CENARIO = "CENARIO", "Cenário (art. 7º)"
        DOMINIO = "DOMINIO", "Domínio de conteúdo (art. 8º)"
        DCN = "DCN", "Competência das DCN"
        EIXO = "EIXO", "Eixo transversal"
        TAREFA = "TAREFA", "Tarefa clínica"

    COMPLEMENTARES = ("DCN", "EIXO", "TAREFA")

    tipo = models.CharField(max_length=12, choices=Tipo.choices)
    numero = models.PositiveSmallIntegerField()
    texto = models.TextField()
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["tipo", "numero"]
        constraints = [models.UniqueConstraint(fields=["tipo", "numero"], name="item_matriz_unico")]
        verbose_name = "item da matriz"
        verbose_name_plural = "itens da matriz"

    def __str__(self):
        return f"{self.get_tipo_display()} {self.numero}"


class ClassificacaoQuestao(models.Model):
    """Classificação cognitiva e curricular de uma questão, proposta (IA) ou feita por humano."""

    class Processo(models.TextChoices):
        LEMBRAR = "LE", "Lembrar"
        COMPREENDER = "CO", "Compreender"
        APLICAR = "AP", "Aplicar"
        ANALISAR = "AN", "Analisar"
        AVALIAR = "AV", "Avaliar"
        CRIAR = "CR", "Criar"

    class Dimensao(models.TextChoices):
        FACTUAL = "FA", "Factual"
        CONCEITUAL = "CN", "Conceitual"
        PROCEDIMENTAL = "PR", "Procedimental"
        METACOGNITIVO = "ME", "Metacognitivo"

    questao = models.OneToOneField("questoes.Questao", on_delete=models.CASCADE, related_name="classificacao")
    processo = models.CharField(max_length=2, choices=Processo.choices)
    dimensao = models.CharField(max_length=2, choices=Dimensao.choices, blank=True, default="")
    justificativa = models.TextField(max_length=3000)
    area = models.ForeignKey(
        ItemMatriz,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        limit_choices_to={"tipo": "AREA"},
    )
    competencia = models.ForeignKey(
        ItemMatriz,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        limit_choices_to={"tipo": "COMPETENCIA"},
    )
    cenario = models.ForeignKey(
        ItemMatriz,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        limit_choices_to={"tipo": "CENARIO"},
    )
    dominios = models.ManyToManyField(ItemMatriz, blank=True, related_name="+")
    complementos = models.ManyToManyField(
        ItemMatriz,
        blank=True,
        related_name="+",
        limit_choices_to={"tipo__in": ["DCN", "EIXO", "TAREFA"]},
    )
    proposta_ia = models.JSONField(default=dict, blank=True, editable=False)
    modelo_ia = models.CharField(max_length=60, blank=True, default="", editable=False)
    confirmado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        editable=False,
    )
    confirmado_em = models.DateTimeField(null=True, blank=True, editable=False)
    atualizada_em = models.DateTimeField(auto_now=True)

    @property
    def confirmada(self):
        return self.confirmado_em is not None


class ConfiguracaoPsicometria(models.Model):
    """Faixas de dificuldade e limites da análise de um semestre, definidos pela coordenação/NDE.

    Não há valores padrão: a análise só roda depois de configurada.
    """

    semestre = models.OneToOneField("questoes.Semestre", on_delete=models.CASCADE, related_name="+")
    corte_1 = models.DecimalField("Extremamente difícil abaixo de", max_digits=4, decimal_places=3)
    corte_2 = models.DecimalField("Difícil abaixo de", max_digits=4, decimal_places=3)
    corte_3 = models.DecimalField("Média abaixo de", max_digits=4, decimal_places=3)
    corte_4 = models.DecimalField(
        "Fácil abaixo de (acima: extremamente fácil)", max_digits=4, decimal_places=3
    )
    discriminacao_minima = models.DecimalField(max_digits=4, decimal_places=3)
    n_minimo = models.PositiveSmallIntegerField("Mínimo de estudantes para análise confiável")
    atualizado_por = models.CharField(max_length=150, editable=False)
    atualizado_em = models.DateTimeField(auto_now=True)

    @property
    def cortes(self):
        return [float(self.corte_1), float(self.corte_2), float(self.corte_3), float(self.corte_4)]


class MetaBlueprint(models.Model):
    """Metas percentuais do semestre para a composição da prova (opcionais, definidas pela coordenação/NDE).

    Chaves de dificuldade: EF, F, M, D, ED. Chaves de Bloom: LE, CO, AP, AN, AV, CR.
    Cada conjunto, se informado, soma 100.
    """

    semestre = models.OneToOneField("questoes.Semestre", on_delete=models.CASCADE, related_name="+")
    dificuldade = models.JSONField(default=dict, blank=True)
    bloom = models.JSONField(default=dict, blank=True)
    atualizado_por = models.CharField(max_length=150, editable=False)
    atualizado_em = models.DateTimeField(auto_now=True)


class AcaoDesenvolvimento(models.Model):
    """Ação do Plano de Desenvolvimento Docente de um semestre.

    O plano é coletivo: parte de indicadores agregados e não guarda dados de docentes individuais.
    Sugestões do sistema são só pontos de partida; a ação existe apenas depois que uma pessoa a salva.
    """

    class Tema(models.TextChoices):
        CHECKLIST = "CHECKLIST", "Qualidade técnico-pedagógica (check list)"
        PRAZOS = "PRAZOS", "Cumprimento de prazos"
        BLOOM = "BLOOM", "Níveis cognitivos (Bloom)"
        PSICOMETRIA = "PSICOMETRIA", "Dificuldade e discriminação"
        OUTRO = "OUTRO", "Outro"

    class Situacao(models.TextChoices):
        PLANEJADA = "PLANEJADA", "Planejada"
        REALIZADA = "REALIZADA", "Realizada"
        CANCELADA = "CANCELADA", "Cancelada"

    semestre = models.ForeignKey("questoes.Semestre", on_delete=models.CASCADE, related_name="+")
    tema = models.CharField(max_length=12, choices=Tema.choices)
    titulo = models.CharField(max_length=160)
    descricao = models.TextField(blank=True)
    indicador_origem = models.CharField("Indicador que motivou a ação", max_length=300, blank=True)
    publico = models.CharField("Público", max_length=160, blank=True)
    responsavel = models.CharField("Responsável", max_length=160, blank=True)
    prazo = models.DateField(null=True, blank=True)
    situacao = models.CharField(max_length=10, choices=Situacao.choices, default=Situacao.PLANEJADA)
    criado_por = models.CharField(max_length=150, editable=False)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["situacao", "prazo", "pk"]


class LimiaresAlerta(models.Model):
    """Limiares de alerta de um semestre, definidos pela coordenação/NDE. Todos são opcionais.

    Não há valores padrão: um indicador só gera alerta se o seu limiar foi informado.
    Percentuais ficam entre 0 e 100; o KR-20 e a dificuldade média (p), entre 0 e 1.
    """

    semestre = models.OneToOneField("questoes.Semestre", on_delete=models.CASCADE, related_name="+")
    checklist_minimo_pct = models.DecimalField(
        "Critério do check list atendido em pelo menos (%)",
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )
    atraso_maximo_pct = models.DecimalField(
        "Envios após o prazo no máximo (%)", max_digits=5, decimal_places=2, null=True, blank=True
    )
    concordancia_bloom_minima_pct = models.DecimalField(
        "Concordância do Bloom elaborador × NAPED de pelo menos (%)",
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )
    kr20_minimo = models.DecimalField(
        "KR-20 da prova de pelo menos", max_digits=4, decimal_places=3, null=True, blank=True
    )
    p_medio_minimo = models.DecimalField(
        "Dificuldade média (p) do componente de pelo menos",
        max_digits=4,
        decimal_places=3,
        null=True,
        blank=True,
    )
    p_medio_maximo = models.DecimalField(
        "Dificuldade média (p) do componente de no máximo",
        max_digits=4,
        decimal_places=3,
        null=True,
        blank=True,
    )
    atualizado_por = models.CharField(max_length=150, editable=False)
    atualizado_em = models.DateTimeField(auto_now=True)

    CAMPOS = (
        "checklist_minimo_pct",
        "atraso_maximo_pct",
        "concordancia_bloom_minima_pct",
        "kr20_minimo",
        "p_medio_minimo",
        "p_medio_maximo",
    )
    PERCENTUAIS = CAMPOS[:3]

    @property
    def definidos(self):
        return [c for c in self.CAMPOS if getattr(self, c) is not None]


class ConfiguracaoProva(models.Model):
    """Parâmetros da prova de um semestre, definidos pela coordenação (opcional).

    Sem configuração, valem a nota máxima 3,0 e a escolha manual do número de alternativas.
    A fórmula da nota é nota máxima × acertos ÷ (questões marcadas + anuladas); anulada vale acerto para todos.
    """

    semestre = models.OneToOneField("questoes.Semestre", on_delete=models.CASCADE, related_name="+")
    nota_maxima = models.DecimalField(max_digits=4, decimal_places=2)
    n_alternativas = models.PositiveSmallIntegerField("Alternativas por questão", null=True, blank=True)
    atualizado_por = models.CharField(max_length=150, editable=False)
    atualizado_em = models.DateTimeField(auto_now=True)

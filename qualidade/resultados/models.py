from django.db import models, transaction

from .pseudonimo import codigo_estudante, normalizar_matricula


class Estudante(models.Model):
    """Dado pessoal: vive apenas no banco privado e só aparece por código, salvo com permissão.

    O CPF nunca é armazenado: o `codigo` é um HMAC dele (ou da matrícula, se não houver CPF).
    """

    codigo = models.CharField(max_length=16, unique=True, editable=False)
    matricula = models.CharField(max_length=12, unique=True, null=True, blank=True, editable=False)
    nome = models.CharField(max_length=200)
    criado_em = models.DateTimeField(auto_now_add=True)
    anonimizado_em = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["codigo"]

    def __str__(self):
        return self.codigo

    @classmethod
    def obter_ou_criar(cls, matricula, nome):
        """Retorna (estudante, criado). Nunca sobrescreve o nome de um cadastro existente."""
        normalizada = normalizar_matricula(matricula)
        nome = " ".join(str(nome or "").split())
        if not nome:
            raise ValueError("Informe o nome do estudante.")
        with transaction.atomic(using="resultados"):
            return cls.objects.get_or_create(
                codigo=codigo_estudante(normalizada),
                defaults={"matricula": normalizada, "nome": nome[:200]},
            )

    @classmethod
    def identificar(cls, codigo, matricula, nome, using="resultados"):
        """Encontra por código (ou matrícula já conhecida) ou cria. Nunca altera cadastro existente."""
        base = cls.objects.using(using)
        existente = base.filter(codigo=codigo).first()
        if existente is None and matricula:
            existente = base.filter(matricula=matricula).first()
        if existente:
            return existente
        return base.create(codigo=codigo, matricula=matricula or None, nome=" ".join(str(nome).split())[:200])


class ProvaAplicada(models.Model):
    """Uma prova (turma) cuja leitura óptica foi importada, com gabarito e anulações usados."""

    semestre = models.CharField(max_length=20)
    turma = models.CharField(max_length=10)
    codigo_prova = models.CharField(max_length=20)
    n_questoes = models.PositiveSmallIntegerField()
    n_alternativas = models.PositiveSmallIntegerField()
    gabarito = models.CharField(max_length=100)
    anuladas = models.JSONField(default=list)
    nota_maxima = models.DecimalField(max_digits=4, decimal_places=2)
    arquivo_sha256 = models.CharField(max_length=64)
    importado_por = models.CharField(max_length=150)
    importado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-importado_em"]
        constraints = [
            models.UniqueConstraint(
                fields=["semestre", "turma", "codigo_prova"], name="prova_aplicada_unica"
            ),
            models.UniqueConstraint(fields=["arquivo_sha256"], name="prova_arquivo_unico"),
        ]

    def __str__(self):
        return f"{self.semestre} {self.turma}"


class ResultadoProva(models.Model):
    """Respostas de um estudante: uma letra por questão, '-' para branco; nota já com anuladas."""

    prova = models.ForeignKey(ProvaAplicada, on_delete=models.CASCADE, related_name="resultados")
    estudante = models.ForeignKey(Estudante, on_delete=models.PROTECT, related_name="resultados")
    respostas = models.CharField(max_length=100)
    marcadas = models.PositiveSmallIntegerField()
    acertos = models.PositiveSmallIntegerField()
    nota = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["prova", "estudante"], name="resultado_unico")]


class ImportacaoRegistro(models.Model):
    """Recibo durável de uma importação; guarda a prévia até confirmar ou cancelar."""

    class Estado(models.TextChoices):
        PREVIA = "PREVIA", "Prévia aguardando confirmação"
        CONFIRMANDO = "CONFIRMANDO", "Gravando"
        CONFIRMADA = "CONFIRMADA", "Confirmada"
        CANCELADA = "CANCELADA", "Cancelada"

    recibo = models.UUIDField(unique=True, editable=False)
    tipo = models.CharField(max_length=14, default="LEITURA")  # LEITURA, DESBLOQUEADO ou REPOSICAO
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PREVIA)
    arquivo_sha256 = models.CharField(max_length=64)
    usuario = models.CharField(max_length=150)
    semestre = models.CharField(max_length=20)
    turma = models.CharField(max_length=10, blank=True, default="")
    resumo = models.JSONField(default=dict)
    payload = models.JSONField(default=dict)  # apagado ao confirmar ou cancelar
    prova = models.ForeignKey(ProvaAplicada, null=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)
    concluido_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criado_em"]


class ResultadoManual(models.Model):
    """Nota de prova corrigida à mão (sala especial/Desblocados ou Reposição): só a nota, sem respostas."""

    class Tipo(models.TextChoices):
        DESBLOQUEADO = "DESBLOQUEADO", "Desblocados (sala especial)"
        REPOSICAO = "REPOSICAO", "Reposição"

    estudante = models.ForeignKey(Estudante, on_delete=models.PROTECT, related_name="resultados_manuais")
    tipo = models.CharField(max_length=14, choices=Tipo.choices)
    semestre = models.CharField(max_length=20)
    turma = models.CharField(max_length=10, blank=True, default="")
    nota = models.DecimalField(max_digits=4, decimal_places=2)
    arquivo_sha256 = models.CharField(max_length=64)
    importado_por = models.CharField(max_length=150)
    importado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["semestre", "tipo", "turma"]
        constraints = [models.UniqueConstraint(fields=["semestre", "tipo", "estudante"], name="manual_unico")]

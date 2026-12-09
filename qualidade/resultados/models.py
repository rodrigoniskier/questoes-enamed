from django.db import models, transaction

from .pseudonimo import codigo_estudante, normalizar_matricula


class Estudante(models.Model):
    """Dado pessoal: vive apenas no banco privado e só aparece por código, salvo com permissão."""

    codigo = models.CharField(max_length=16, unique=True, editable=False)
    matricula = models.CharField(max_length=12, unique=True, editable=False)
    nome = models.CharField(max_length=200)
    criado_em = models.DateTimeField(auto_now_add=True)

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

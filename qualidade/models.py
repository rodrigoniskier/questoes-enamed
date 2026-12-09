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

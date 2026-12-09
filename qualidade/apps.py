import os
from pathlib import Path

from django.apps import AppConfig
from django.conf import settings
from django.db.backends.signals import connection_created
from django.db.models.signals import post_migrate

from .routers import ALIAS_PRIVADO


def _proteger_banco_privado(sender, connection, **kwargs):
    """Mantém o arquivo do banco de estudantes legível apenas pelo dono."""
    if connection.alias != ALIAS_PRIVADO or connection.vendor != "sqlite":
        return
    nome = str(connection.settings_dict["NAME"])
    if nome != ":memory:" and os.path.exists(nome):
        os.chmod(nome, 0o600)


class QualidadeConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "qualidade"
    verbose_name = "Gestão da qualidade da avaliação"

    def ready(self):
        from .permissoes import criar_perfis

        post_migrate.connect(criar_perfis, sender=self, dispatch_uid="qualidade.criar_perfis")
        connection_created.connect(_proteger_banco_privado, dispatch_uid="qualidade.proteger_banco")
        # O SQLite não cria diretórios: garante a pasta privada (0700) antes da primeira conexão.
        destino = str(settings.DATABASES.get(ALIAS_PRIVADO, {}).get("NAME", ":memory:"))
        if destino != ":memory:":
            Path(destino).parent.mkdir(mode=0o700, parents=True, exist_ok=True)

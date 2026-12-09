"""Perfis de acesso do sistema de qualidade (grupos do Django).

Os grupos são criados uma vez e nunca redefinidos: ajustes feitos depois pela coordenação no Admin
são preservados em novas migrações.
"""

from django.contrib.auth.management import create_permissions
from django.contrib.auth.models import Group, Permission

AGREGADOS = ("ver_paineis_agregados", "exportar_agregado")

PERFIS = {
    "Coordenação": (
        "ver_paineis_agregados",
        "ver_dados_identificados",
        "exportar_agregado",
        "exportar_identificado",
        "ver_observacoes_naped",
        "gerenciar_classificacao",
        "administrar_importacoes",
        "gerenciar_configuracao",
    ),
    "NAPED": (*AGREGADOS, "ver_observacoes_naped", "gerenciar_classificacao"),
    "PROAPE": (*AGREGADOS, "ver_dados_identificados", "exportar_identificado"),
    "Comissão de Qualidade": AGREGADOS,
    "NDE": AGREGADOS,
    "Colegiado": AGREGADOS,
}


def criar_perfis(sender, using="default", apps=None, **kwargs):
    if using != "default":
        return
    # As permissões ainda podem não existir na primeira migração; cria-as antes dos grupos.
    create_permissions(sender, verbosity=0, using=using)
    for nome, codigos in PERFIS.items():
        grupo, criado = Group.objects.using(using).get_or_create(name=nome)
        if criado:
            permissoes = Permission.objects.using(using).filter(
                content_type__app_label="qualidade", codename__in=codigos
            )
            grupo.permissions.set(permissoes)

"""O que ainda falta definir em um semestre. Só lê; nada é preenchido por padrão."""

import logging

from django.db import DatabaseError
from django.urls import reverse

from questoes.models import ProvaGerada

from . import services
from .models import (
    ConfiguracaoProva,
    ConfiguracaoPsicometria,
    ItemMatriz,
    LimiaresAlerta,
    MetaBlueprint,
    PrazoEnvio,
)

logger = logging.getLogger(__name__)


def _item(grupo, nome, definido, *, obrigatorio, url=None, detalhe=""):
    return {
        "grupo": grupo,
        "nome": nome,
        "definido": definido,
        "obrigatorio": obrigatorio,
        "url": url,
        "detalhe": detalhe,
    }


def levantar(semestre, *, banco_privado_ok=True):
    q = f"?semestre={semestre.nome}"
    itens = []
    itens.append(
        _item(
            "Psicometria",
            "Faixas de dificuldade, discriminação mínima e mínimo de estudantes",
            ConfiguracaoPsicometria.objects.filter(semestre=semestre).exists(),
            obrigatorio=True,
            url=reverse("qualidade:psicometria_configurar") + q,
        )
    )
    limiares = LimiaresAlerta.objects.filter(semestre=semestre).first()
    itens.append(
        _item(
            "Alertas",
            "Limiares de alerta dos indicadores",
            bool(limiares and limiares.definidos),
            obrigatorio=False,
            url=reverse("qualidade:alertas_configurar") + q,
        )
    )
    metas = MetaBlueprint.objects.filter(semestre=semestre).first()
    itens.append(
        _item(
            "Blueprint",
            "Metas de dificuldade da prova",
            bool(metas and metas.dificuldade),
            obrigatorio=False,
            url=reverse("qualidade:blueprint_metas") + q,
        )
    )
    itens.append(
        _item(
            "Blueprint",
            "Metas de Bloom da prova",
            bool(metas and metas.bloom),
            obrigatorio=False,
            url=reverse("qualidade:blueprint_metas") + q,
        )
    )
    itens.append(
        _item(
            "Prova",
            "Nota máxima e alternativas (sem isto vale a nota 3,0)",
            ConfiguracaoProva.objects.filter(semestre=semestre).exists(),
            obrigatorio=False,
            url=reverse("qualidade:configuracao_prova") + q,
        )
    )
    prazos = set(PrazoEnvio.objects.filter(semestre=semestre).values_list("tipo", flat=True))
    for tipo, rotulo in PrazoEnvio.Tipo.choices:
        itens.append(
            _item(
                "Prazos",
                rotulo,
                tipo in prazos,
                obrigatorio=True,
                url=reverse("admin:qualidade_prazoenvio_changelist"),
            )
        )
    for tipo in ItemMatriz.COMPLEMENTARES:
        rotulo = ItemMatriz.Tipo(tipo).label
        total = ItemMatriz.objects.filter(tipo=tipo, ativo=True).count()
        itens.append(
            _item(
                "Catálogos",
                f"{rotulo}: itens ativos",
                total > 0,
                obrigatorio=False,
                url=reverse("qualidade:catalogo") + f"?tipo={tipo}",
                detalhe=f"{total} itens" if total else "",
            )
        )
    sem_prova = None
    if banco_privado_ok:
        try:
            codigos = list(services.grupos_de_prova(semestre.nome))
            if codigos:
                sem_prova = [c for c in codigos if not ProvaGerada.objects.filter(codigo=c).exists()]
        except DatabaseError:
            logger.exception("Não foi possível verificar as provas importadas")
    if sem_prova is not None:
        itens.append(
            _item(
                "Vínculo",
                "Provas importadas com prova gerada no sistema",
                not sem_prova,
                obrigatorio=False,
                detalhe=f"Sem correspondência: {', '.join(sem_prova)}" if sem_prova else "",
            )
        )
    return itens


def resumo(itens):
    return {
        "obrigatorios_pendentes": sum(1 for i in itens if i["obrigatorio"] and not i["definido"]),
        "opcionais_pendentes": sum(1 for i in itens if not i["obrigatorio"] and not i["definido"]),
    }

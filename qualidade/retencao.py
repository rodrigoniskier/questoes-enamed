"""Retenção de dados de estudantes: anonimiza quem está parado há mais do que o prazo definido.

O prazo (em meses) é sempre informado por quem executa: não há padrão, porque a coordenação ainda
não o definiu. A anonimização apaga nome e matrícula e mantém o código pseudonimizado e as notas,
de modo que os painéis agregados e a psicometria continuam iguais. O código só deixa de poder ser
ligado a uma pessoa se a chave QUALIDADE_PSEUDONIMO_KEY também for descartada ou o CPF/RGM não
estiver mais em nenhuma planilha de origem.
"""

import calendar

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from .auditoria import registrar_acesso
from .importador import ALIAS, VALIDADE_PREVIA
from .models import AcessoAuditoria
from .resultados.models import Estudante, ImportacaoRegistro

NOME_ANONIMIZADO = "Anonimizado"
MESES_MAXIMO = 120


def _subtrair_meses(momento, meses):
    indice = momento.year * 12 + momento.month - 1 - meses
    ano, mes = divmod(indice, 12)
    dia = min(momento.day, calendar.monthrange(ano, mes + 1)[1])
    return momento.replace(year=ano, month=mes + 1, day=dia)


def _validar(meses):
    if not isinstance(meses, int) or isinstance(meses, bool) or not 1 <= meses <= MESES_MAXIMO:
        raise ValueError(f"Informe o prazo em meses, de 1 a {MESES_MAXIMO}.")


def _elegiveis(limite):
    """Estudantes ainda identificados cuja última atividade (importações ou cadastro) é anterior ao limite."""
    candidatos = (
        Estudante.objects.using(ALIAS)
        .filter(anonimizado_em__isnull=True)
        .annotate(
            ultima_prova=Max("resultados__prova__importado_em"),
            ultimo_manual=Max("resultados_manuais__importado_em"),
        )
    )
    ids = []
    for e in candidatos:
        ultima = max(d for d in (e.criado_em, e.ultima_prova, e.ultimo_manual) if d is not None)
        if ultima < limite:
            ids.append(e.pk)
    return ids


def _previas_vencidas(agora):
    return (
        ImportacaoRegistro.objects.using(ALIAS)
        .filter(estado=ImportacaoRegistro.Estado.PREVIA, criado_em__lt=agora - VALIDADE_PREVIA)
        .exclude(payload={})
    )


def planejar(meses, agora=None):
    """Conta o que seria afetado, sem alterar nada."""
    _validar(meses)
    agora = agora or timezone.now()
    return {
        "meses": meses,
        "estudantes": len(_elegiveis(_subtrair_meses(agora, meses))),
        "previas": _previas_vencidas(agora).count(),
    }


def executar(meses, agora=None):
    """Anonimiza de forma atômica e registra na auditoria (sem dados pessoais)."""
    _validar(meses)
    agora = agora or timezone.now()
    ids = _elegiveis(_subtrair_meses(agora, meses))
    with transaction.atomic(using=ALIAS):
        for inicio in range(0, len(ids), 500):
            Estudante.objects.using(ALIAS).filter(pk__in=ids[inicio : inicio + 500]).update(
                nome=NOME_ANONIMIZADO, matricula=None, anonimizado_em=agora
            )
        previas = _previas_vencidas(agora).update(payload={}, estado=ImportacaoRegistro.Estado.CANCELADA)
    registrar_acesso(
        None,
        AcessoAuditoria.Acao.CONFIGURAR,
        "retencao",
        {"origem": "comando", "meses": meses, "estudantes": len(ids), "previas": previas},
    )
    return {"meses": meses, "estudantes": len(ids), "previas": previas}

"""Fluxo de importação: pré-análise → prévia (sem gravar resultados) → confirmação com recibo único."""

import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from . import leitura
from .leitura import PlanilhaInvalida
from .resultados.models import Estudante, ImportacaoRegistro, ProvaAplicada, ResultadoProva

ALIAS = "resultados"
VALIDADE_PREVIA = timedelta(hours=24)
Estado = ImportacaoRegistro.Estado


class ImportacaoRecusada(Exception):
    """Falha esperada, com mensagem para o usuário; nada foi gravado."""


def _duplicada(semestre, turma, codigo_prova, sha):
    q = ProvaAplicada.objects.using(ALIAS)
    return (
        q.filter(arquivo_sha256=sha).exists()
        or q.filter(semestre=semestre, turma=turma, codigo_prova=codigo_prova).exists()
    )


def criar_previa(usuario_login, conteudo, *, semestre, anuladas, n_alternativas):
    """Lê e valida a planilha e guarda a prévia. Não cria estudantes nem resultados."""
    if not 3 <= n_alternativas <= 5:
        raise ImportacaoRecusada("Informe de 3 a 5 alternativas por questão.")
    try:
        estrutura = leitura.pre_analise(conteudo)
        linhas, erros, avisos, resumo = leitura.analisar(
            estrutura, anuladas=set(anuladas), n_alternativas=n_alternativas
        )
    except PlanilhaInvalida as erro:
        raise ImportacaoRecusada(str(erro)) from None
    if len(estrutura["turmas"]) != 1:
        raise ImportacaoRecusada("A planilha deve conter exatamente uma turma na aba “Correção”.")
    turma = estrutura["turmas"][0]
    if _duplicada(semestre, turma, estrutura["codigo_prova"], estrutura["arquivo_sha256"]):
        raise ImportacaoRecusada("Esta prova já foi importada para a turma e o semestre informados.")
    resumo.update(
        {
            "turma": turma,
            "codigo_prova": estrutura["codigo_prova"],
            "n_questoes": estrutura["n_questoes"],
            "n_alternativas": n_alternativas,
            "sugeridas": estrutura["sugeridas"],
            "erros_texto": erros[:50],
            "avisos_texto": avisos[:50],
        }
    )
    payload = {"gabarito": estrutura["gabarito"], "linhas": linhas}
    return ImportacaoRegistro.objects.using(ALIAS).create(
        recibo=uuid.uuid4(),
        arquivo_sha256=estrutura["arquivo_sha256"],
        usuario=usuario_login,
        semestre=semestre,
        turma=turma,
        resumo=resumo,
        payload=payload,
    )


def confirmar(registro_id, usuario_login):
    """Grava prova, estudantes e resultados de forma atômica. Repetir a confirmação é inofensivo."""
    qs = ImportacaoRegistro.objects.using(ALIAS)
    registro = qs.get(pk=registro_id)
    if registro.estado == Estado.CONFIRMADA:
        return registro, False
    if registro.estado != Estado.PREVIA:
        raise ImportacaoRecusada("Esta prévia não pode mais ser confirmada. Envie a planilha novamente.")
    if timezone.now() - registro.criado_em > VALIDADE_PREVIA:
        raise ImportacaoRecusada("A prévia expirou. Envie a planilha novamente.")
    if registro.resumo.get("erros"):
        raise ImportacaoRecusada("A planilha tem erros. Corrija-os e envie novamente.")
    # Reivindica a prévia: só uma requisição passa de PREVIA para CONFIRMANDO.
    if not qs.filter(pk=registro.pk, estado=Estado.PREVIA).update(estado=Estado.CONFIRMANDO):
        registro = qs.get(pk=registro_id)
        if registro.estado == Estado.CONFIRMADA:
            return registro, False
        raise ImportacaoRecusada("Esta importação já está em andamento.")
    try:
        with transaction.atomic(using=ALIAS):
            r = registro.resumo
            prova = ProvaAplicada.objects.using(ALIAS).create(
                semestre=registro.semestre,
                turma=registro.turma,
                codigo_prova=r["codigo_prova"],
                n_questoes=r["n_questoes"],
                n_alternativas=r["n_alternativas"],
                gabarito=registro.payload["gabarito"],
                anuladas=r["anuladas"],
                nota_maxima=leitura.NOTA_MAXIMA,
                arquivo_sha256=registro.arquivo_sha256,
                importado_por=usuario_login,
            )
            resultados = []
            for linha in registro.payload["linhas"]:
                estudante = Estudante.identificar(linha["codigo"], linha["rgm"], linha["nome"], using=ALIAS)
                resultados.append(
                    ResultadoProva(
                        prova=prova,
                        estudante=estudante,
                        respostas=linha["respostas"],
                        marcadas=linha["marcadas"],
                        acertos=linha["acertos"],
                        nota=Decimal(linha["nota"]),
                    )
                )
            ResultadoProva.objects.using(ALIAS).bulk_create(resultados)
            qs.filter(pk=registro.pk).update(
                estado=Estado.CONFIRMADA, payload={}, prova=prova, concluido_em=timezone.now()
            )
    except IntegrityError:
        qs.filter(pk=registro.pk).update(estado=Estado.PREVIA)
        raise ImportacaoRecusada(
            "Esta prova já foi importada, ou há estudante repetido. Nada foi gravado."
        ) from None
    except Exception:
        qs.filter(pk=registro.pk).update(estado=Estado.PREVIA)
        raise
    return qs.get(pk=registro_id), True


def cancelar(registro_id):
    qs = ImportacaoRegistro.objects.using(ALIAS)
    qs.filter(pk=registro_id, estado=Estado.PREVIA).update(
        estado=Estado.CANCELADA, payload={}, concluido_em=timezone.now()
    )

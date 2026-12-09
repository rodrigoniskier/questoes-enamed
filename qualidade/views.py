import csv

from django.contrib.auth.decorators import login_required, permission_required
from django.db import connections
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.urls import reverse_lazy
from django.views.decorators.cache import never_cache

from questoes.models import Questao, Semestre

from . import services
from .auditoria import registrar_acesso
from .models import AcessoAuditoria
from .routers import ALIAS_PRIVADO


def _protegida(permissao):
    def decorador(view):
        return never_cache(
            login_required(login_url=reverse_lazy("admin:login"))(
                permission_required(permissao, raise_exception=True)(view)
            )
        )

    return decorador


def _banco_privado_disponivel():
    try:
        connections[ALIAS_PRIVADO].ensure_connection()
    except Exception:  # diagnóstico sem expor caminhos ou mensagens internas
        return False
    return True


@_protegida("qualidade.ver_paineis_agregados")
def inicio(request):
    semestre = Semestre.objects.filter(ativo=True).order_by("-nome").first()
    por_status = {}
    if semestre:
        linhas = (
            Questao.objects.filter(componente__periodo__semestre=semestre)
            .values("status")
            .annotate(total=Count("pk"))
        )
        por_status = {linha["status"]: linha["total"] for linha in linhas}
    status = [(rotulo, por_status.get(codigo, 0)) for codigo, rotulo in Questao.STATUS_CHOICES]
    return render(
        request,
        "qualidade/inicio.html",
        {
            "semestre": semestre,
            "status": status,
            "total_questoes": sum(por_status.values()),
            "banco_privado_ok": _banco_privado_disponivel(),
        },
    )


def _semestre_escolhido(request):
    nome = request.GET.get("semestre", "").strip()
    consulta = Semestre.objects.all()
    if nome:
        return consulta.filter(nome=nome).first(), nome
    return consulta.filter(ativo=True).order_by("-nome").first(), nome


@_protegida("qualidade.ver_paineis_agregados")
def elaboracao(request):
    semestre, nome = _semestre_escolhido(request)
    dados = services.indicadores(semestre) if semestre else None
    return render(
        request,
        "qualidade/elaboracao.html",
        {
            "semestre": semestre,
            "semestre_invalido": bool(nome) and semestre is None,
            "semestres": Semestre.objects.all(),
            "dados": dados,
            "pode_exportar": request.user.has_perm("qualidade.exportar_agregado"),
        },
    )


@_protegida("qualidade.exportar_agregado")
def elaboracao_csv(request):
    semestre, nome = _semestre_escolhido(request)
    if semestre is None:
        raise Http404("Semestre não encontrado.")
    dados = services.indicadores(semestre)
    registrar_acesso(
        request.user, AcessoAuditoria.Acao.EXPORTAR_AGREGADO, "elaboracao", {"semestre": semestre.nome}
    )
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = f'attachment; filename="elaboracao-{semestre.nome}.csv"'
    resposta.write("﻿")
    escritor = csv.writer(resposta, delimiter=";")
    escritor.writerow(["Indicador", "Categoria", "Quantidade", "Percentual"])
    for linha in dados["dificuldade"]:
        escritor.writerow(["Dificuldade prevista", linha["rotulo"], linha["total"], linha["pct"]])
    for linha in dados["revisao"]:
        escritor.writerow(["Situação da revisão", linha["rotulo"], linha["total"], linha["pct"]])
    for linha in dados["atrasos"]:
        escritor.writerow(
            ["Envios fora do prazo", linha["prova"], linha["atrasadas"] or 0, linha["pct_atrasadas"] or 0]
        )
    enc = dados["encaminhados"]
    escritor.writerow(["Ajustes encaminhados", "Reenviadas após orientação", enc["reenviadas"], enc["pct"]])
    return resposta

from django.contrib.auth.decorators import login_required, permission_required
from django.db import connections
from django.db.models import Count
from django.shortcuts import render
from django.urls import reverse_lazy
from django.views.decorators.cache import never_cache

from questoes.models import Questao, Semestre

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

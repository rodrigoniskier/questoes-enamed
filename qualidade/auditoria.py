from .models import AcessoAuditoria

# Nunca registrar dados que identifiquem estudantes, mesmo que cheguem como "filtro".
CHAVES_PROIBIDAS = frozenset({"nome", "matricula", "rgm", "cpf", "email", "codigo_estudante"})


def _filtros_seguros(filtros):
    seguros = {}
    for chave, valor in (filtros or {}).items():
        if str(chave).lower() in CHAVES_PROIBIDAS:
            continue
        if isinstance(valor, (bool, int, float)) or valor is None:
            seguros[str(chave)] = valor
        elif isinstance(valor, str):
            seguros[str(chave)] = valor[:100]
    return seguros


def registrar_acesso(usuario, acao, recurso, filtros=None):
    """Grava quem fez o quê, sem dados pessoais de estudantes nem endereço de rede."""
    return AcessoAuditoria.objects.create(
        usuario=usuario if getattr(usuario, "pk", None) else None,
        usuario_login=getattr(usuario, "get_username", lambda: "")() or "",
        acao=acao,
        recurso=str(recurso)[:120],
        filtros=_filtros_seguros(filtros),
    )

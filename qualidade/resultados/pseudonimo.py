import hashlib
import hmac
import re

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def normalizar_matricula(valor):
    """Mantém só os dígitos, unificando RGMs com e sem hífen. Rejeita valores implausíveis."""
    digitos = re.sub(r"\D", "", str(valor or ""))
    if not 6 <= len(digitos) <= 12:
        raise ValueError("Matrícula inválida: informe de 6 a 12 dígitos.")
    return digitos


def codigo_estudante(matricula):
    """Código pseudonimizado estável (HMAC da matrícula com chave própria, fora do código-fonte)."""
    chave = getattr(settings, "QUALIDADE_PSEUDONIMO_KEY", "")
    if len(chave) < 32:
        raise ImproperlyConfigured("Configure QUALIDADE_PSEUDONIMO_KEY com pelo menos 32 caracteres.")
    resumo = hmac.new(chave.encode(), normalizar_matricula(matricula).encode(), hashlib.sha256)
    return resumo.hexdigest()[:16]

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


def normalizar_cpf(valor):
    """Devolve os 11 dígitos de um CPF válido (dígitos verificadores conferidos); senão ValueError."""
    digitos = re.sub(r"\D", "", str(valor or ""))
    if len(digitos) < 11 and digitos:
        digitos = digitos.zfill(11)  # planilhas que perderam os zeros à esquerda
    if len(digitos) != 11 or len(set(digitos)) == 1:
        raise ValueError("CPF inválido.")
    for tamanho in (9, 10):
        soma = sum(int(d) * (tamanho + 1 - i) for i, d in enumerate(digitos[:tamanho]))
        verificador = (soma * 10 % 11) % 10
        if verificador != int(digitos[tamanho]):
            raise ValueError("CPF inválido.")
    return digitos


def codigo_cpf(cpf):
    """Código pseudonimizado do CPF (mesma chave, domínio separado do código da matrícula)."""
    chave = getattr(settings, "QUALIDADE_PSEUDONIMO_KEY", "")
    if len(chave) < 32:
        raise ImproperlyConfigured("Configure QUALIDADE_PSEUDONIMO_KEY com pelo menos 32 caracteres.")
    resumo = hmac.new(chave.encode(), ("cpf:" + normalizar_cpf(cpf)).encode(), hashlib.sha256)
    return resumo.hexdigest()[:16]


def normalizar_nome(valor):
    """Nome sem acentos, em minúsculas e com espaços simples, para comparar cadastros."""
    import unicodedata

    base = unicodedata.normalize("NFKD", str(valor or ""))
    sem_acento = "".join(c for c in base if not unicodedata.combining(c))
    return " ".join(sem_acento.casefold().split())


def codigo_nome(nome):
    """Código provisório de quem só tem nome (sem CPF nem RGM). Domínio separado dos demais."""
    chave = getattr(settings, "QUALIDADE_PSEUDONIMO_KEY", "")
    if len(chave) < 32:
        raise ImproperlyConfigured("Configure QUALIDADE_PSEUDONIMO_KEY com pelo menos 32 caracteres.")
    normal = normalizar_nome(nome)
    if len(normal) < 5:
        raise ValueError("Nome inválido.")
    return hmac.new(chave.encode(), ("nome:" + normal).encode(), hashlib.sha256).hexdigest()[:16]

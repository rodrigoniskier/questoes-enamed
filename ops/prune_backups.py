"""Mantém apenas os backups de deploy mais recentes e informa o espaço ocupado.

Uso: python ops/prune_backups.py <diretório> <manter|all> [--dry-run]
Só toca arquivos com o padrão ``pre_auditoria-<rev>-<AAAAMMDDTHHMMSSZ>`` dentro do diretório
indicado, sem seguir links simbólicos nem subdiretórios. O conjunto mais recente nunca é removido.
"""

import re
import sys
from pathlib import Path

CONJUNTO = re.compile(
    r"^(pre_auditoria-[0-9a-f]+-(\d{8}T\d{6}Z))(\.sqlite3|-resultados\.sqlite3|\.counts\.json|\.env|\.wsgi\.py|-media\.tar\.gz)$"
)


def conjuntos(diretorio):
    """Agrupa arquivos por conjunto de backup, do mais antigo ao mais recente."""
    grupos = {}
    for caminho in Path(diretorio).iterdir():
        correspondencia = CONJUNTO.match(caminho.name)
        if correspondencia and caminho.is_file() and not caminho.is_symlink():
            grupos.setdefault((correspondencia.group(2), correspondencia.group(1)), []).append(caminho)
    return [arquivos for _, arquivos in sorted(grupos.items())]


def podar(diretorio, manter, simular=False):
    """Remove conjuntos antigos, preservando os ``manter`` mais recentes. Retorna os removidos."""
    if manter < 1:
        raise ValueError("É preciso manter pelo menos um backup.")
    antigos = conjuntos(diretorio)[:-manter]
    removidos = []
    for arquivos in antigos:
        for arquivo in arquivos:
            if not simular:
                arquivo.unlink()
            removidos.append(arquivo)
    return removidos


def tamanho(diretorio):
    return sum(item.stat().st_size for item in Path(diretorio).iterdir() if item.is_file())


def main(argv):
    simular = "--dry-run" in argv
    args = [a for a in argv if a != "--dry-run"]
    if len(args) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    diretorio, manter = args
    if manter == "all":
        print("Poda de backups desativada (PRE_AUDIT_BACKUP_KEEP=all).")
    else:
        if not manter.isdigit() or int(manter) < 1:
            print("PRE_AUDIT_BACKUP_KEEP precisa ser um inteiro >= 1 ou 'all'.", file=sys.stderr)
            return 2
        removidos = podar(diretorio, int(manter), simular)
        verbo = "Seriam removidos" if simular else "Removidos"
        print(f"{verbo} {len(removidos)} arquivos de backups antigos; mantidos os {manter} mais recentes.")
    print(f"Espaço dos backups em {diretorio}: {tamanho(diretorio) / 1024 / 1024:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

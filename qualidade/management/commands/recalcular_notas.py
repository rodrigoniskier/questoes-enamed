from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from qualidade import recalculo


class Command(BaseCommand):
    help = (
        "Recalcula as notas da leitura óptica já importadas com a regra atual (questão anulada vale "
        "acerto para todos). Sem --executar, só simula: nada é gravado."
    )

    def add_arguments(self, parser):
        parser.add_argument("--semestre", required=True, help="Semestre das provas, por exemplo 2026.2.")
        parser.add_argument(
            "--prova", default="", help="Código da prova (opcional); sem ele, todas do semestre."
        )
        parser.add_argument(
            "--executar", action="store_true", help="Grava as notas novas. Faça o backup do SQLite antes."
        )

    def handle(self, *args, semestre, prova, executar, **opcoes):
        try:
            resultado = recalculo.recalcular(semestre, codigo_prova=prova, executar=executar)
        except ValueError as erro:
            raise CommandError(str(erro)) from None
        except DatabaseError:
            raise CommandError(
                "Não foi possível acessar o banco de resultados. Confirme RESULTADOS_DATABASE e rode "
                "`manage.py migrate --database resultados`. Nada foi alterado."
            ) from None
        for p in resultado["provas"]:
            if p["erro"]:
                self.stdout.write(f"{p['turma']} {p['codigo_prova']}: {p['erro']}")
                continue
            verbo = "alteradas" if executar else "seriam alteradas"
            self.stdout.write(
                f"{p['turma']} {p['codigo_prova']}: {p['alteradas']} de {p['estudantes']} notas {verbo}; "
                f"média {p['media_antes']} → {p['media_depois']}."
            )
        total = resultado["alteradas"]
        if executar:
            self.stdout.write(f"Concluído: {total} notas atualizadas.")
        else:
            self.stdout.write(
                f"Simulação: {total} notas mudariam. Nada foi alterado; use --executar após o backup."
            )

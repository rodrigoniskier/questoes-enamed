from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from qualidade import retencao


class Command(BaseCommand):
    help = (
        "Anonimiza estudantes sem atividade há mais de N meses (apaga nome e matrícula; mantém notas "
        "e código pseudonimizado) e limpa prévias de importação vencidas. Sem --executar, só conta."
    )

    def add_arguments(self, parser):
        parser.add_argument("--meses", type=int, required=True, help="Prazo de retenção, em meses (1 a 120).")
        parser.add_argument(
            "--executar", action="store_true", help="Aplica a anonimização. Faça o backup do SQLite antes."
        )

    def handle(self, *args, meses, executar, **opcoes):
        try:
            resultado = retencao.executar(meses) if executar else retencao.planejar(meses)
        except ValueError as erro:
            raise CommandError(str(erro)) from None
        except DatabaseError:
            raise CommandError(
                "Não foi possível acessar o banco de resultados. Confirme RESULTADOS_DATABASE e rode "
                "`manage.py migrate --database resultados`. Nada foi alterado."
            ) from None
        verbo = "Anonimizados" if executar else "Seriam anonimizados"
        self.stdout.write(f"{verbo}: {resultado['estudantes']} estudantes (sem atividade há {meses} meses).")
        previas = "Limpas" if executar else "Seriam limpas"
        self.stdout.write(f"{previas}: {resultado['previas']} prévias de importação vencidas.")
        if not executar:
            self.stdout.write("Simulação: nada foi alterado. Use --executar depois de fazer o backup.")

"""Recálculo das notas já gravadas: simulação, gravação atômica, idempotência e limites."""

from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.db import DatabaseError
from django.test import TestCase

from . import recalculo
from .models import AcessoAuditoria
from .resultados.models import Estudante, ProvaAplicada, ResultadoManual, ResultadoProva

DB = "resultados"
GABARITO = "ABCD"


def prova(turma="P5A", codigo="REC111-REC222", semestre="2091.1", anuladas=(1,), gabarito=GABARITO, sha=None):
    return ProvaAplicada.objects.using(DB).create(
        semestre=semestre,
        turma=turma,
        codigo_prova=codigo,
        n_questoes=len(gabarito),
        n_alternativas=4,
        gabarito=gabarito,
        anuladas=list(anuladas),
        nota_maxima="3.0",
        arquivo_sha256=sha or (turma + codigo).ljust(64, "x"),
        importado_por="x",
    )


def resultado(p, i, respostas, marcadas, acertos, nota):
    est = Estudante.objects.using(DB).create(
        codigo=f"{p.pk:03d}{i:013d}", nome=f"Aluno Secreto {p.pk}-{i}", matricula=f"M{p.pk}-{i}"
    )
    return ResultadoProva.objects.using(DB).create(
        prova=p, estudante=est, respostas=respostas, marcadas=marcadas, acertos=acertos, nota=nota
    )


class RecalculoTests(TestCase):
    databases = {"default", "resultados"}

    def setUp(self):
        self.p = prova()
        # Notas gravadas pela regra antiga (anulada fora do cálculo). Q1 é a anulada.
        # Q1 errada, demais certas: antiga 3/3; nova 4/4 (Q1 vale acerto), gravado aqui com valores antigos.
        self.certa_q1_errada = resultado(self.p, 1, "BBCD", 4, 3, "3.00")
        # Q1 em branco e demais certas: antiga 3/3 = 3,00; nova 4/4 = 3,00 (só acertos muda)
        self.branca = resultado(self.p, 2, "-BCD", 3, 3, "3.00")
        # um erro em Q2: antiga 2/3 = 2,00; nova 3/4 = 2,25
        self.erro = resultado(self.p, 3, "ACCD", 4, 2, "2.00")
        # já na regra nova: Q1 errada (vale acerto) e todas as demais certas
        self.nova = resultado(self.p, 4, "DBCD", 4, 4, "3.00")

    def notas(self):
        return {
            r.respostas: (r.marcadas, r.acertos, r.nota)
            for r in ResultadoProva.objects.using(DB).filter(prova=self.p)
        }

    def test_simulacao_nao_grava_e_conta(self):
        antes = self.notas()
        r = recalculo.recalcular("2091.1")
        self.assertFalse(r["executado"])
        self.assertEqual(self.notas(), antes)
        self.assertEqual(r["provas"][0]["estudantes"], 4)
        self.assertEqual(
            r["alteradas"], 3
        )  # a primeira, a segunda e a terceira mudam; a quarta já está certa
        self.assertFalse(AcessoAuditoria.objects.filter(recurso="recalculo_notas").exists())

    def test_executar_grava_regra_nova_e_audita_sem_dado_pessoal(self):
        r = recalculo.recalcular("2091.1", executar=True)
        self.assertEqual(r["alteradas"], 3)
        notas = self.notas()
        self.assertEqual(notas["BBCD"], (4, 4, Decimal("3.00")))
        self.assertEqual(notas["-BCD"], (3, 4, Decimal("3.00")))
        self.assertEqual(notas["ACCD"], (4, 3, Decimal("2.25")))
        self.assertEqual(notas["DBCD"], (4, 4, Decimal("3.00")))
        auditoria = AcessoAuditoria.objects.get(recurso="recalculo_notas")
        self.assertEqual(
            auditoria.filtros, {"origem": "comando", "semestre": "2091.1", "provas": 1, "alteradas": 3}
        )
        self.assertNotIn("Secreto", str(auditoria.filtros))

    def test_segunda_execucao_nao_muda_nada(self):
        recalculo.recalcular("2091.1", executar=True)
        r = recalculo.recalcular("2091.1", executar=True)
        self.assertEqual(r["alteradas"], 0)
        self.assertEqual(r["provas"][0]["media_antes"], r["provas"][0]["media_depois"])

    def test_nao_toca_em_nome_matricula_respostas_nem_outras_tabelas(self):
        est = self.erro.estudante
        recalculo.recalcular("2091.1", executar=True)
        est.refresh_from_db(using=DB)
        self.assertEqual((est.nome, est.matricula), ("Aluno Secreto %d-3" % self.p.pk, "M%d-3" % self.p.pk))
        self.assertEqual(ProvaAplicada.objects.using(DB).get().anuladas, [1])

    def test_notas_manuais_nao_mudam(self):
        est = self.erro.estudante
        manual = ResultadoManual.objects.using(DB).create(
            estudante=est,
            semestre="2091.1",
            tipo="DESBLOQUEADO",
            nota="1.23",
            arquivo_sha256="m" * 64,
            importado_por="x",
        )
        recalculo.recalcular("2091.1", executar=True)
        manual.refresh_from_db(using=DB)
        self.assertEqual(manual.nota, Decimal("1.23"))

    def test_filtro_por_prova_e_semestre(self):
        outra = prova(turma="P5B", codigo="REC333-REC444", sha="o" * 64)
        resultado(outra, 1, "ACCD", 4, 2, "2.00")
        r = recalculo.recalcular("2091.1", codigo_prova="REC111-REC222", executar=True)
        self.assertEqual(len(r["provas"]), 1)
        self.assertEqual(ResultadoProva.objects.using(DB).get(prova=outra).nota, Decimal("2.00"))
        with self.assertRaises(ValueError):
            recalculo.recalcular("2091.1", codigo_prova="NAOEXISTE")
        with self.assertRaises(ValueError):
            recalculo.recalcular("1999.9")

    def test_falha_na_gravacao_desfaz_a_prova_inteira(self):
        antes = self.notas()
        with mock.patch("django.db.models.query.QuerySet.bulk_update", side_effect=DatabaseError("falha")):
            with self.assertRaises(DatabaseError):
                recalculo.recalcular("2091.1", executar=True)
        self.assertEqual(self.notas(), antes)
        self.assertFalse(AcessoAuditoria.objects.filter(recurso="recalculo_notas").exists())

    def test_prova_inconsistente_e_ignorada_sem_travar_as_outras(self):
        ruim = prova(turma="P5C", codigo="REC555-REC666", sha="b" * 64, gabarito="ABCD")
        resultado(ruim, 1, "ABC", 3, 3, "3.00")  # respostas com tamanho diferente do gabarito
        r = recalculo.recalcular("2091.1", executar=True)
        erros = [p for p in r["provas"] if p["erro"]]
        self.assertEqual(len(erros), 1)
        self.assertEqual(r["alteradas"], 3)
        self.assertEqual(ResultadoProva.objects.using(DB).get(prova=ruim).nota, Decimal("3.00"))


class ComandoTests(TestCase):
    databases = {"default", "resultados"}

    def setUp(self):
        p = prova(semestre="2092.1")
        resultado(p, 1, "ACCD", 4, 2, "2.00")

    def rodar(self, *args):
        saida = StringIO()
        call_command("recalcular_notas", *args, stdout=saida)
        return saida.getvalue()

    def test_simulacao_por_padrao_e_execucao(self):
        texto = self.rodar("--semestre", "2092.1")
        self.assertIn("Simulação: 1 notas mudariam", texto)
        self.assertEqual(ResultadoProva.objects.using(DB).get().nota, Decimal("2.00"))
        self.assertNotIn("Secreto", texto)
        texto = self.rodar("--semestre", "2092.1", "--executar")
        self.assertIn("Concluído: 1 notas atualizadas", texto)
        self.assertEqual(ResultadoProva.objects.using(DB).get().nota, Decimal("2.25"))

    def test_semestre_sem_prova_e_banco_indisponivel_dao_mensagem_clara(self):
        with self.assertRaisesMessage(CommandError, "Nenhuma prova importada"):
            self.rodar("--semestre", "1999.9")
        with mock.patch("qualidade.recalculo.recalcular", side_effect=DatabaseError("x")):
            with self.assertRaisesMessage(CommandError, "Nada foi alterado"):
                self.rodar("--semestre", "2092.1")

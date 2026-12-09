"""Retenção/anonimização de estudantes e painel de lacunas de configuração."""

from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from questoes.models import Semestre

from . import retencao
from .models import AcessoAuditoria, ConfiguracaoPsicometria, PrazoEnvio
from .resultados.models import Estudante, ImportacaoRegistro, ProvaAplicada, ResultadoManual, ResultadoProva

User = get_user_model()
DB = "resultados"


class RetencaoTests(TestCase):
    databases = {"default", "resultados"}

    @classmethod
    def setUpTestData(cls):
        cls.agora = timezone.now()
        cls.prova = ProvaAplicada.objects.using(DB).create(
            semestre="2090.1",
            turma="P4A",
            codigo_prova="RET111-RET222",
            n_questoes=2,
            n_alternativas=4,
            gabarito="AB",
            anuladas=[],
            nota_maxima="3.0",
            arquivo_sha256="r" * 64,
            importado_por="x",
        )
        cls.antigo = Estudante.objects.using(DB).create(
            codigo="a" * 16, matricula="100001", nome="Aluno Antigo"
        )
        cls.recente = Estudante.objects.using(DB).create(
            codigo="b" * 16, matricula="100002", nome="Aluno Recente"
        )
        cls.misto = Estudante.objects.using(DB).create(
            codigo="c" * 16, matricula="100003", nome="Aluno Misto"
        )
        for e in (cls.antigo, cls.recente):
            ResultadoProva.objects.using(DB).create(
                prova=cls.prova, estudante=e, respostas="AB", marcadas=2, acertos=2, nota="3.00"
            )
        ResultadoProva.objects.using(DB).create(
            prova=cls.prova, estudante=cls.misto, respostas="AB", marcadas=2, acertos=2, nota="3.00"
        )
        ResultadoManual.objects.using(DB).create(
            estudante=cls.misto,
            tipo="REPOSICAO",
            semestre="2090.1",
            turma="P4A",
            nota="2.00",
            arquivo_sha256="m" * 64,
            importado_por="x",
        )
        # Envelhece: antigo (tudo há 3 anos), misto (prova antiga, reposição recente), recente (hoje).
        velho = cls.agora - timedelta(days=1100)
        Estudante.objects.using(DB).filter(pk__in=[cls.antigo.pk, cls.misto.pk]).update(criado_em=velho)
        ProvaAplicada.objects.using(DB).filter(pk=cls.prova.pk).update(importado_em=velho)
        ResultadoManual.objects.using(DB).update(importado_em=cls.agora - timedelta(days=10))
        # Recente tem a prova velha; mas foi cadastrada agora -> última atividade = hoje.

    def test_simulacao_nao_altera_nada_e_conta(self):
        plano = retencao.planejar(24)
        self.assertEqual(plano["estudantes"], 1)  # só "antigo"
        self.assertEqual(Estudante.objects.using(DB).filter(anonimizado_em__isnull=False).count(), 0)

    def test_execucao_anonimiza_so_inativos_e_preserva_notas(self):
        retencao.executar(24)
        self.antigo.refresh_from_db(using=DB)
        self.assertEqual((self.antigo.nome, self.antigo.matricula), ("Anonimizado", None))
        self.assertIsNotNone(self.antigo.anonimizado_em)
        self.assertEqual(self.antigo.codigo, "a" * 16)
        self.assertEqual(ResultadoProva.objects.using(DB).filter(estudante=self.antigo).first().nota, 3)
        for e in (self.recente, self.misto):
            e.refresh_from_db(using=DB)
            self.assertIsNone(e.anonimizado_em)
            self.assertTrue(e.nome.startswith("Aluno"))

    def test_execucao_e_idempotente_e_audita_sem_dado_pessoal(self):
        retencao.executar(24)
        segundo = retencao.executar(24)
        self.assertEqual(segundo["estudantes"], 0)
        registro = AcessoAuditoria.objects.filter(recurso="retencao").first()
        self.assertEqual(registro.filtros["meses"], 24)
        self.assertNotIn("Aluno", str(registro.filtros))

    def test_prazo_invalido_e_recusado(self):
        for ruim in (0, -1, 121, "12", True, None):
            with self.assertRaises(ValueError):
                retencao.planejar(ruim)

    def test_previas_vencidas_perdem_o_conteudo(self):
        velha = ImportacaoRegistro.objects.using(DB).create(
            recibo="11111111-1111-1111-1111-111111111111",
            arquivo_sha256="p" * 64,
            usuario="x",
            semestre="2090.1",
            payload={"linhas": [{"nome": "Fulano"}]},
        )
        ImportacaoRegistro.objects.using(DB).filter(pk=velha.pk).update(
            criado_em=self.agora - timedelta(days=3)
        )
        nova = ImportacaoRegistro.objects.using(DB).create(
            recibo="22222222-2222-2222-2222-222222222222",
            arquivo_sha256="q" * 64,
            usuario="x",
            semestre="2090.1",
            payload={"linhas": [{"nome": "Beltrano"}]},
        )
        retencao.executar(24)
        velha.refresh_from_db(using=DB)
        nova.refresh_from_db(using=DB)
        self.assertEqual((velha.payload, velha.estado), ({}, "CANCELADA"))
        self.assertEqual(nova.estado, "PREVIA")
        self.assertTrue(nova.payload)

    def test_comando_simula_por_padrao_e_exige_meses(self):
        saida = StringIO()
        call_command("anonimizar_estudantes", "--meses", "24", stdout=saida)
        self.assertIn("Simulação", saida.getvalue())
        self.assertNotIn("Aluno", saida.getvalue())
        self.assertFalse(Estudante.objects.using(DB).filter(anonimizado_em__isnull=False).exists())
        with self.assertRaises(CommandError):
            call_command("anonimizar_estudantes", "--meses", "0")
        call_command("anonimizar_estudantes", "--meses", "24", "--executar", stdout=StringIO())
        self.assertTrue(Estudante.objects.using(DB).filter(anonimizado_em__isnull=False).exists())

    def test_anonimizado_nao_entra_no_vinculo_por_nome(self):
        from . import importador

        Estudante.objects.using(DB).filter(pk=self.recente.pk).update(
            nome="Anonimizado", anonimizado_em=self.agora
        )
        self.assertEqual(importador._estudantes_da_aplicacao("2090.1").get("anonimizado"), None)

    def test_exportacao_identificada_mostra_anonimizado_sem_matricula(self):
        retencao.executar(24)
        usuario = User.objects.create_user("coordret", password="senha-de-teste-123", is_staff=True)
        usuario.groups.add(Group.objects.get(name="Coordenação"))
        Semestre.objects.create(nome="2090.1")
        self.client.force_login(usuario)
        texto = self.client.post(reverse("qualidade:exportar_notas"), {"semestre": "2090.1"}).content.decode(
            "utf-8-sig"
        )
        self.assertIn("Anonimizado;;", texto.replace("P4A;LEITURA;", ""))
        self.assertNotIn("Aluno Antigo", texto)
        self.assertIn("Aluno Recente", texto)


class LacunasTests(TestCase):
    databases = {"default", "resultados"}

    @classmethod
    def setUpTestData(cls):
        cls.semestre = Semestre.objects.create(nome="2095.1", ativo=True)

    def entrar(self, grupo):
        usuario = User.objects.create_user(grupo.lower(), password="senha-de-teste-123", is_staff=True)
        usuario.groups.add(Group.objects.get(name=grupo))
        self.client.force_login(usuario)

    def test_tudo_pendente_em_semestre_novo(self):
        self.entrar("Coordenação")
        pagina = self.client.get(reverse("qualidade:lacunas"), {"semestre": "2095.1"})
        self.assertContains(pagina, "Faixas de dificuldade")
        self.assertContains(pagina, "Pendente")
        self.assertGreaterEqual(
            pagina.context["resumo"]["obrigatorios_pendentes"], 4
        )  # psicometria + 3 prazos

    def test_definir_reduz_pendencias(self):
        ConfiguracaoPsicometria.objects.create(
            semestre=self.semestre,
            corte_1="0.2",
            corte_2="0.4",
            corte_3="0.6",
            corte_4="0.8",
            discriminacao_minima="0.2",
            n_minimo=2,
            atualizado_por="x",
        )
        PrazoEnvio.objects.create(semestre=self.semestre, tipo="INTEGRADA", data_limite="2095-03-01")
        self.entrar("Coordenação")
        antes = 4
        pagina = self.client.get(reverse("qualidade:lacunas"), {"semestre": "2095.1"})
        self.assertLess(pagina.context["resumo"]["obrigatorios_pendentes"], antes)

    def test_links_so_para_quem_configura(self):
        self.entrar("NDE")
        pagina = self.client.get(reverse("qualidade:lacunas"), {"semestre": "2095.1"})
        self.assertEqual(pagina.status_code, 200)
        self.assertNotContains(pagina, "/psicometria/configurar/")

    def test_semestre_invalido_e_anonimo(self):
        self.entrar("NDE")
        self.assertContains(
            self.client.get(reverse("qualidade:lacunas"), {"semestre": "x"}), "não encontrado"
        )
        self.client.logout()
        self.assertEqual(self.client.get(reverse("qualidade:lacunas")).status_code, 302)


class BancoPrivadoIndisponivelTests(TestCase):
    databases = {"default", "resultados"}

    def test_lacunas_nao_quebra_se_o_banco_privado_falhar(self):
        from unittest import mock

        from django.db import DatabaseError

        from . import lacunas

        semestre = Semestre.objects.create(nome="2096.1")
        with mock.patch("qualidade.services.grupos_de_prova", side_effect=DatabaseError("x")):
            itens = lacunas.levantar(semestre)
        self.assertFalse(any(i["grupo"] == "Vínculo" for i in itens))
        self.assertTrue(itens)

    def test_comando_com_banco_sem_tabelas_da_mensagem_clara(self):
        from unittest import mock

        from django.db import DatabaseError

        with mock.patch("qualidade.retencao.planejar", side_effect=DatabaseError("x")):
            with self.assertRaisesMessage(CommandError, "Nada foi alterado"):
                call_command("anonimizar_estudantes", "--meses", "24")

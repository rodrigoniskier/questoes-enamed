"""Perfis, isolamento do banco privado, pseudonimização e auditoria do sistema de qualidade."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ImproperlyConfigured
from django.db import connections
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from questoes.models import ComponenteCurricular, Periodo, Questao, Semestre

from .auditoria import registrar_acesso
from .models import AcessoAuditoria
from .permissoes import PERFIS, criar_perfis
from .resultados.models import Estudante
from .resultados.pseudonimo import codigo_estudante, normalizar_matricula

User = get_user_model()


class PerfisTests(TestCase):
    def test_grupos_existem_com_as_permissoes_esperadas(self):
        for nome, codigos in PERFIS.items():
            grupo = Group.objects.get(name=nome)
            atuais = set(
                grupo.permissions.filter(content_type__app_label="qualidade").values_list(
                    "codename", flat=True
                )
            )
            self.assertEqual(atuais, set(codigos), nome)

    def test_somente_coordenacao_e_proape_veem_dados_identificados(self):
        com_acesso = {nome for nome, codigos in PERFIS.items() if "ver_dados_identificados" in codigos}
        self.assertEqual(com_acesso, {"Coordenação", "PROAPE"})
        exportam = {nome for nome, codigos in PERFIS.items() if "exportar_identificado" in codigos}
        self.assertEqual(exportam, {"Coordenação", "PROAPE"})
        self.assertNotIn("ver_observacoes_naped", PERFIS["PROAPE"])
        self.assertIn("ver_observacoes_naped", PERFIS["NAPED"])

    def test_nova_execucao_nao_redefine_ajustes_da_coordenacao(self):
        grupo = Group.objects.get(name="NDE")
        extra = Permission.objects.get(codename="ver_observacoes_naped")
        grupo.permissions.add(extra)
        from django.apps import apps

        criar_perfis(apps.get_app_config("qualidade"), using="default")
        self.assertTrue(grupo.permissions.filter(pk=extra.pk).exists())
        self.assertEqual(Group.objects.filter(name="NDE").count(), 1)


class AcessoPainelTests(TestCase):
    def setUp(self):
        self.url = reverse("qualidade:inicio")

    def usuario_em_grupo(self, nome_grupo, username="u"):
        usuario = User.objects.create_user(username, password="senha-de-teste-123")
        if nome_grupo:
            usuario.groups.add(Group.objects.get(name=nome_grupo))
        self.client.force_login(usuario)
        return usuario

    def test_anonimo_vai_para_o_login(self):
        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 302)
        self.assertIn(reverse("admin:login"), resposta["Location"])

    def test_usuario_sem_perfil_recebe_403(self):
        self.usuario_em_grupo(None)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_cada_perfil_agregado_acessa(self):
        for nome in ("Coordenação", "NAPED", "PROAPE", "Comissão de Qualidade", "NDE", "Colegiado"):
            with self.subTest(nome):
                self.usuario_em_grupo(nome, username=f"u-{nome}")
                resposta = self.client.get(self.url)
                self.assertEqual(resposta.status_code, 200)
                self.assertIn("no-store", resposta["Cache-Control"])

    def test_painel_conta_questoes_do_semestre_ativo_sem_dados_pessoais(self):
        semestre = Semestre.objects.create(nome="2099.1", ativo=True)
        periodo = Periodo.objects.create(nome="9º Período", semestre=semestre)
        componente = ComponenteCurricular.objects.create(nome="Componente X", periodo=periodo)
        Questao.objects.create(
            professor_nome="Professor Sigiloso",
            professor_email="sigiloso@example.org",
            componente=componente,
            enunciado="Enunciado",
            justificativa="J",
            status="APROVADA",
        )
        self.usuario_em_grupo("NDE")
        corpo = self.client.get(self.url).content.decode()
        self.assertIn("2099.1", corpo)
        self.assertNotIn("Professor Sigiloso", corpo)
        self.assertNotIn("sigiloso@example.org", corpo)

    def test_link_de_navegacao_so_aparece_com_permissao(self):
        self.usuario_em_grupo("NDE")
        self.assertContains(self.client.get(self.url), "Qualidade</a>")
        self.client.logout()
        self.usuario_em_grupo(None, username="sem")
        self.assertNotContains(self.client.get(reverse("submeter_selecao")), reverse("qualidade:inicio"))


class BancoPrivadoTests(TestCase):
    databases = {"default", "resultados"}

    def tabelas(self, alias):
        with connections[alias].cursor() as cursor:
            return set(connections[alias].introspection.table_names(cursor))

    def test_tabela_de_estudantes_so_existe_no_banco_privado(self):
        self.assertIn("resultados_estudante", self.tabelas("resultados"))
        self.assertNotIn("resultados_estudante", self.tabelas("default"))

    def test_banco_privado_nao_recebe_tabelas_do_restante_do_sistema(self):
        privadas = self.tabelas("resultados")
        for proibida in ("questoes_questao", "auth_user", "qualidade_acessoauditoria"):
            self.assertNotIn(proibida, privadas)

    def test_estudante_grava_no_banco_privado_e_nao_no_principal(self):
        estudante, criado = Estudante.obter_ou_criar("4170091-1", "  Fulano   de Tal ")
        self.assertTrue(criado)
        self.assertEqual(estudante._state.db, "resultados")
        self.assertEqual(estudante.matricula, "41700911")
        self.assertEqual(estudante.nome, "Fulano de Tal")
        self.assertEqual(Estudante.objects.using("resultados").count(), 1)

    def test_str_do_estudante_nao_expoe_nome_nem_matricula(self):
        estudante, _ = Estudante.obter_ou_criar("41617801", "Nome Reservado")
        self.assertEqual(str(estudante), estudante.codigo)
        self.assertNotIn("Nome Reservado", str(estudante))

    def test_mesma_matricula_com_e_sem_hifen_e_um_unico_estudante(self):
        primeiro, _ = Estudante.obter_ou_criar("4170091-1", "Nome Original")
        segundo, criado = Estudante.obter_ou_criar("41700911", "Outro Nome Digitado")
        self.assertFalse(criado)
        self.assertEqual(primeiro.pk, segundo.pk)
        self.assertEqual(segundo.nome, "Nome Original")

    def test_entradas_invalidas_nao_gravam(self):
        for matricula, nome in (("", "X"), ("123", "X"), ("41617801", "   ")):
            with self.subTest(matricula=matricula, nome=nome), self.assertRaises(ValueError):
                Estudante.obter_ou_criar(matricula, nome)
        self.assertEqual(Estudante.objects.count(), 0)

    def test_relacao_entre_bancos_e_recusada(self):
        estudante, _ = Estudante.obter_ou_criar("41617801", "Nome")
        usuario = User.objects.create_user("rel", password="senha-de-teste-123")
        from qualidade.routers import BancoPrivadoRouter

        self.assertFalse(BancoPrivadoRouter().allow_relation(estudante, usuario))
        self.assertIsNone(BancoPrivadoRouter().allow_relation(usuario, usuario))


class PseudonimoTests(SimpleTestCase):
    def test_normaliza_formatos_de_rgm(self):
        self.assertEqual(normalizar_matricula("4170091-1"), "41700911")
        self.assertEqual(normalizar_matricula(" 41617801 "), "41617801")
        for invalido in ("", None, "abc", "12345", "1" * 13):
            with self.subTest(invalido=invalido), self.assertRaises(ValueError):
                normalizar_matricula(invalido)

    def test_codigo_e_estavel_e_nao_revela_a_matricula(self):
        codigo = codigo_estudante("4170091-1")
        self.assertEqual(codigo, codigo_estudante("41700911"))
        self.assertEqual(len(codigo), 16)
        self.assertNotIn("41700911", codigo)
        self.assertNotEqual(codigo, codigo_estudante("41700912"))

    def test_codigo_depende_da_chave(self):
        normal = codigo_estudante("41617801")
        with override_settings(QUALIDADE_PSEUDONIMO_KEY="outra-chave-de-teste-com-mais-de-32-caracteres"):
            self.assertNotEqual(normal, codigo_estudante("41617801"))

    def test_sem_chave_forte_recusa_em_vez_de_gerar_codigo_fraco(self):
        for chave in ("", "curta"):
            with self.subTest(chave=chave), override_settings(QUALIDADE_PSEUDONIMO_KEY=chave):
                with self.assertRaises(ImproperlyConfigured):
                    codigo_estudante("41617801")


class AuditoriaTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user("auditado", password="senha-de-teste-123")

    def test_registra_usuario_acao_e_recurso(self):
        registro = registrar_acesso(
            self.usuario,
            AcessoAuditoria.Acao.EXPORTAR_IDENTIFICADO,
            "notas-2026.2",
            {"turma": "P4A", "semestre": "2026.2"},
        )
        registro.refresh_from_db()
        self.assertEqual(registro.usuario_login, "auditado")
        self.assertEqual(registro.filtros, {"turma": "P4A", "semestre": "2026.2"})

    def test_filtros_nao_guardam_dados_pessoais(self):
        registro = registrar_acesso(
            self.usuario,
            AcessoAuditoria.Acao.VISUALIZAR_IDENTIFICADO,
            "estudante",
            {"nome": "Fulano", "RGM": "41617801", "cpf": "000", "turma": "P4A", "objeto": {"a": 1}},
        )
        self.assertEqual(registro.filtros, {"turma": "P4A"})

    def test_registro_e_imutavel(self):
        registro = registrar_acesso(self.usuario, AcessoAuditoria.Acao.IMPORTAR, "leitura-optica")
        registro.recurso = "alterado"
        with self.assertRaises(PermissionError):
            registro.save()
        with self.assertRaises(PermissionError):
            registro.delete()
        with self.assertRaises(PermissionError):
            AcessoAuditoria.objects.all().update(recurso="x")
        with self.assertRaises(PermissionError):
            AcessoAuditoria.objects.all().delete()
        self.assertEqual(AcessoAuditoria.objects.get().recurso, "leitura-optica")

    def test_registro_sobrevive_a_exclusao_do_usuario(self):
        registrar_acesso(self.usuario, AcessoAuditoria.Acao.CONFIGURAR, "faixas")
        self.usuario.delete()
        registro = AcessoAuditoria.objects.get()
        self.assertIsNone(registro.usuario)
        self.assertEqual(registro.usuario_login, "auditado")

    def test_admin_nao_permite_adicionar_alterar_nem_excluir(self):
        admin_user = User.objects.create_superuser("root", "root@example.org", "senha-de-teste-123")
        self.client.force_login(admin_user)
        self.assertEqual(self.client.get(reverse("admin:qualidade_acessoauditoria_add")).status_code, 403)

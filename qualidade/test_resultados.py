"""Resultados agregados, evolução entre semestres e exportações (agregada e identificada)."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from questoes.models import ComponenteCurricular, Periodo, ProvaGerada, Questao, Semestre

from . import desempenho
from .models import AcessoAuditoria, ClassificacaoQuestao, ConfiguracaoPsicometria, ItemMatriz
from .resultados.models import Estudante, ProvaAplicada, ResultadoManual, ResultadoProva

User = get_user_model()


class Base(TestCase):
    databases = {"default", "resultados"}

    @classmethod
    def criar_semestre(cls, nome, codigo, respostas, config=True, prova_gerada=True):
        semestre = Semestre.objects.create(nome=nome, ativo=False)
        periodo = Periodo.objects.create(nome="4P", semestre=semestre)
        cls.comp_a = ComponenteCurricular.objects.create(nome="Clínica", periodo=periodo)
        cls.comp_b = ComponenteCurricular.objects.create(nome="Cirurgia", periodo=periodo)
        questoes = [
            Questao.objects.create(
                professor_nome="P",
                professor_email="p@example.com",
                componente=comp,
                enunciado="E",
                justificativa="J",
            )
            for comp in (cls.comp_a, cls.comp_b)
        ]
        if prova_gerada:
            admin = User.objects.get_or_create(username="gerador")[0]
            ProvaGerada.objects.create(
                usuario=admin,
                questao_ids=[q.pk for q in questoes],
                tipo_prova="INTEGRADA",
                codigo=codigo,
                titulo_topo="t",
            )
        if config:
            ConfiguracaoPsicometria.objects.create(
                semestre=semestre,
                corte_1="0.2",
                corte_2="0.4",
                corte_3="0.6",
                corte_4="0.8",
                discriminacao_minima="0.2",
                n_minimo=2,
                atualizado_por="x",
            )
        prova = ProvaAplicada.objects.using("resultados").create(
            semestre=nome,
            turma="P4A",
            codigo_prova=codigo,
            n_questoes=2,
            n_alternativas=4,
            gabarito="AB",
            anuladas=[],
            nota_maxima="3.0",
            arquivo_sha256=nome * 9,
            importado_por="x",
        )
        for i, resp in enumerate(respostas):
            est = Estudante.objects.using("resultados").create(
                codigo=f"{nome.replace('.', '')}{i:011d}"[:16],
                nome=f"Aluno {nome} {i}",
                matricula=f"{nome}-{i}",
            )
            ResultadoProva.objects.using("resultados").create(
                prova=prova, estudante=est, respostas=resp, marcadas=2, acertos=1, nota="1.50"
            )
        return semestre, questoes


class DesempenhoTests(Base):
    def test_por_dimensao_agrega_por_componente_competencia_e_bloom(self):
        semestre, qs = self.criar_semestre("2090.1", "AAA111-BBB222", ["AB", "AB", "AA", "CC"])
        item = ItemMatriz.objects.get(tipo="COMPETENCIA", numero=3)
        ClassificacaoQuestao.objects.create(
            questao=qs[0],
            processo="AP",
            justificativa="x" * 30,
            competencia=item,
            confirmado_em="2090-01-01T00:00:00Z",
        )
        dados = desempenho.por_dimensao(semestre)
        por_comp = {linha["rotulo"]: linha["p_medio"] for linha in dados["componentes"]}
        self.assertAlmostEqual(por_comp["Clínica"], 0.75)  # Q1 gabarito A: 3 de 4
        self.assertAlmostEqual(por_comp["Cirurgia"], 0.5)  # Q2 gabarito B: 2 de 4
        self.assertEqual([linha["rotulo"] for linha in dados["competencias"]], ["Competência 3"])
        self.assertEqual([linha["rotulo"] for linha in dados["blooms"]], ["Aplicar"])
        self.assertEqual(dados["sem_vinculo"], 0)

    def test_por_dimensao_agrega_complementos(self):
        from .models import ItemMatriz

        semestre, qs = self.criar_semestre("2090.5", "ZZZ111-YYY222", ["AB", "AB", "AA", "CC"])
        dcn = ItemMatriz.objects.create(tipo="DCN", numero=1, texto="Cuidado centrado na pessoa")
        classif = ClassificacaoQuestao.objects.create(
            questao=qs[0], processo="AP", justificativa="x" * 30, confirmado_em="2090-01-01T00:00:00Z"
        )
        classif.complementos.add(dcn)
        dados = desempenho.por_dimensao(semestre)
        linhas = dados["complementos"]["Competência das DCN"]
        self.assertEqual((linhas[0]["questoes"], linhas[0]["p_medio"]), (1, 0.75))
        self.client.force_login(self.criar_usuario())
        self.assertContains(
            self.client.get(reverse("qualidade:resultados_csv"), {"semestre": "2090.5"}),
            "Competência das DCN",
        )

    def criar_usuario(self):
        usuario = User.objects.create_user("coordx", password="senha-de-teste-123", is_staff=True)
        usuario.groups.add(Group.objects.get(name="Coordenação"))
        return usuario

    def test_sem_configuracao_nao_calcula(self):
        semestre, _ = self.criar_semestre("2090.2", "CCC111-DDD222", ["AB"], config=False)
        self.assertIsNone(desempenho.por_dimensao(semestre))

    def test_sem_vinculo_e_contado_e_excluido(self):
        semestre, _ = self.criar_semestre("2090.3", "EEE111-FFF222", ["AB", "AA"], prova_gerada=False)
        dados = desempenho.por_dimensao(semestre)
        self.assertEqual((dados["sem_vinculo"], dados["componentes"]), (2, []))

    def test_por_turma_media_e_notas_manuais(self):
        self.criar_semestre("2090.4", "GGG111-HHH222", ["AB", "AA"])
        est = Estudante.objects.using("resultados").first()
        ResultadoManual.objects.using("resultados").create(
            estudante=est,
            tipo="REPOSICAO",
            semestre="2090.4",
            turma="P4A",
            nota="2.00",
            arquivo_sha256="m" * 64,
            importado_por="x",
        )
        turmas, manuais = desempenho.por_turma("2090.4")
        self.assertEqual((turmas[0]["turma"], turmas[0]["n"], str(turmas[0]["media"])), ("P4A", 2, "1.50"))
        self.assertEqual(manuais, {"REPOSICAO": 1})

    def test_evolucao_compara_semestres(self):
        self.criar_semestre("2091.1", "III111-JJJ222", ["AB", "AB"])
        self.criar_semestre("2091.2", "KKK111-LLL222", ["AB", "AA"])
        dados = desempenho.evolucao()
        self.assertEqual(dados["semestres"], ["2091.1", "2091.2"])
        cirurgia = next(linha for linha in dados["linhas"] if linha["componente"] == "Cirurgia")
        self.assertAlmostEqual(cirurgia["variacao"], -0.5)  # p 1.0 -> 0.5


class TelasEExportacoesTests(Base):
    @classmethod
    def setUpTestData(cls):
        cls.criar_semestre("2092.1", "MMM111-NNN222", ["AB", "AA"])
        cls.coord = User.objects.create_user("coord", password="senha-de-teste-123", is_staff=True)
        cls.coord.groups.add(Group.objects.get(name="Coordenação"))

    def entrar(self, grupo):
        usuario = User.objects.create_user(grupo.lower(), password="senha-de-teste-123", is_staff=True)
        usuario.groups.add(Group.objects.get(name=grupo))
        self.client.force_login(usuario)

    def test_paineis_agregados_nao_mostram_estudantes(self):
        self.entrar("NDE")
        for nome in ("qualidade:resultados", "qualidade:evolucao"):
            pagina = self.client.get(reverse(nome), {"semestre": "2092.1"})
            self.assertEqual(pagina.status_code, 200)
            self.assertNotContains(pagina, "Aluno")
        self.assertContains(
            self.client.get(reverse("qualidade:resultados"), {"semestre": "x"}), "não encontrado"
        )

    def test_csv_agregado_exige_permissao_e_audita(self):
        url = reverse("qualidade:resultados_csv")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.coord)
        resposta = self.client.get(url, {"semestre": "2092.1"})
        self.assertContains(resposta, "Componente")
        self.assertTrue(AcessoAuditoria.objects.filter(recurso="resultados").exists())
        self.assertEqual(self.client.get(url, {"semestre": "x"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("qualidade:evolucao_csv")).status_code, 200)

    def test_exportacao_identificada_so_para_quem_tem_as_duas_permissoes(self):
        url = reverse("qualidade:exportar_notas")
        for grupo in ("NDE", "NAPED", "Colegiado"):
            self.entrar(grupo)
            self.assertEqual(self.client.get(url).status_code, 403, grupo)
            self.assertEqual(self.client.post(url, {"semestre": "2092.1"}).status_code, 403, grupo)
        self.entrar("PROAPE")
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_exportacao_identificada_e_post_auditada_e_sem_cache(self):
        self.client.force_login(self.coord)
        url = reverse("qualidade:exportar_notas")
        resposta = self.client.post(url, {"semestre": "2092.1"})
        self.assertIn("no-store", resposta["Cache-Control"])
        texto = resposta.content.decode("utf-8-sig")
        self.assertIn("Aluno 2092.1 0", texto)
        auditoria = AcessoAuditoria.objects.get(acao="EXPORTAR_IDENTIFICADO")
        self.assertEqual(auditoria.filtros, {"semestre": "2092.1", "linhas": 2})
        self.assertNotIn("Aluno", str(auditoria.filtros))
        self.assertEqual(self.client.post(url, {"semestre": "x"}).status_code, 404)

    def test_exportacao_neutraliza_formulas(self):
        est = Estudante.objects.using("resultados").first()
        Estudante.objects.using("resultados").filter(pk=est.pk).update(nome='=HYPERLINK("x")')
        self.client.force_login(self.coord)
        texto = self.client.post(reverse("qualidade:exportar_notas"), {"semestre": "2092.1"}).content.decode(
            "utf-8-sig"
        )
        self.assertIn("'=HYPERLINK", texto)

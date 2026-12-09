"""Painel gráfico: dados agregados, permissões, drill-down, avisos e ausência de dado pessoal."""

import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import DatabaseError
from django.urls import reverse

from . import graficos
from .models import ClassificacaoQuestao, ItemMatriz, MetaBlueprint
from .test_resultados import Base

User = get_user_model()


class GraficosBase(Base):
    @classmethod
    def setUpTestData(cls):
        cls.semestre, cls.qs = cls.criar_semestre("2098.1", "GRA111-GRA222", ["AB", "AB", "AA", "CC"])
        item = ItemMatriz.objects.get(tipo="COMPETENCIA", numero=3)
        ClassificacaoQuestao.objects.create(
            questao=cls.qs[0],
            processo="AP",
            justificativa="x" * 30,
            competencia=item,
            confirmado_em="2098-01-01T00:00:00Z",
        )

    def entrar(self, grupo="NDE"):
        usuario = User.objects.create_user(grupo.lower(), password="senha-de-teste-123", is_staff=True)
        usuario.groups.add(Group.objects.get(name=grupo))
        self.client.force_login(usuario)

    def por_id(self, dados):
        return {g["id"]: g for g in dados["graficos"]}


class DadosTests(GraficosBase):
    def test_graficos_principais_e_tabela_equivalente(self):
        dados = graficos.dados(self.semestre)
        ids = self.por_id(dados)
        for esperado in (
            "revisao",
            "dificuldade",
            "bloom",
            "dispersao",
            "componentes",
            "competencias",
            "turmas",
        ):
            self.assertIn(esperado, ids)
        for grafico in dados["graficos"]:
            self.assertTrue(grafico["tabela"]["colunas"])
            self.assertTrue(grafico["titulo"])
        self.assertEqual(dados["prova"], "GRA111-GRA222")
        self.assertNotIn("Aluno", json.dumps(dados))

    def test_componentes_tem_valores_e_detalhe_por_questao(self):
        g = self.por_id(graficos.dados(self.semestre))["componentes"]
        valores = dict(zip(g["rotulos"], g["series"][0]["valores"], strict=True))
        self.assertEqual(valores, {"Cirurgia": 0.5, "Clínica": 0.75})
        detalhe = g["detalhes"]["Clínica"]
        self.assertEqual(len(detalhe), 1)
        self.assertIn("questão 1", detalhe[0])

    def test_dispersao_separa_pontos_com_e_sem_alerta(self):
        g = self.por_id(graficos.dados(self.semestre))["dispersao"]
        total = sum(len(s["pontos"]) for s in g["series"])
        self.assertEqual(total, 2)
        for s in g["series"]:
            for ponto in s["pontos"]:
                self.assertTrue(0 <= ponto["x"] <= 1 and -1 <= ponto["y"] <= 1)
                self.assertTrue(ponto["rotulo"].startswith("Q"))

    def test_meta_so_aparece_quando_definida(self):
        sem_meta = self.por_id(graficos.dados(self.semestre))["dificuldade"]
        self.assertNotIn("Meta", [s["nome"] for s in sem_meta["series"]])
        MetaBlueprint.objects.create(
            semestre=self.semestre,
            dificuldade={"EF": 10, "F": 20, "M": 40, "D": 20, "ED": 10},
            atualizado_por="x",
        )
        com_meta = self.por_id(graficos.dados(self.semestre))["dificuldade"]
        self.assertIn("Meta", [s["nome"] for s in com_meta["series"]])

    def test_sem_faixas_nao_inventa_numeros(self):
        semestre, _ = self.criar_semestre("2098.2", "GRB111-GRB222", ["AB", "AB"], config=False)
        dados = graficos.dados(semestre)
        ids = self.por_id(dados)
        self.assertNotIn("dispersao", ids)
        self.assertNotIn("componentes", ids)
        self.assertTrue(any("faixas da psicometria" in a for a in dados["avisos"]))

    def test_amostra_pequena_gera_aviso(self):
        from .models import ConfiguracaoPsicometria

        ConfiguracaoPsicometria.objects.filter(semestre=self.semestre).update(n_minimo=30)
        dados = graficos.dados(self.semestre)
        self.assertTrue(any("abaixo do mínimo" in a for a in dados["avisos"]))

    def test_prova_invalida_cai_na_primeira_com_aviso(self):
        dados = graficos.dados(self.semestre, "NAO-EXISTE")
        self.assertEqual(dados["prova"], "GRA111-GRA222")
        self.assertTrue(any("não encontrada" in a for a in dados["avisos"]))

    def test_evolucao_so_com_dois_semestres(self):
        self.assertNotIn("evolucao", self.por_id(graficos.dados(self.semestre)))
        outro, _ = self.criar_semestre("2099.1", "GRC111-GRC222", ["AB", "AA"])
        g = self.por_id(graficos.dados(outro))["evolucao"]
        self.assertEqual(g["rotulos"], ["2098.1", "2099.1"])

    def test_banco_privado_indisponivel_nao_quebra(self):
        dados = graficos.dados(self.semestre, banco_privado_ok=False)
        self.assertTrue(any("indisponível" in a for a in dados["avisos"]))
        with mock.patch("qualidade.services.grupos_de_prova", side_effect=DatabaseError("x")):
            dados = graficos.dados(self.semestre)
        self.assertTrue(any("Não foi possível ler" in a for a in dados["avisos"]))


class ViewsTests(GraficosBase):
    def test_anonimo_vai_para_login(self):
        for nome in ("qualidade:graficos", "qualidade:graficos_dados"):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 302)

    def test_json_para_quem_ve_paineis_sem_cache(self):
        self.entrar("NDE")
        resposta = self.client.get(reverse("qualidade:graficos_dados"), {"semestre": "2098.1"})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("no-store", resposta["Cache-Control"])
        self.assertIn("graficos", resposta.json())

    def test_semestre_invalido_404_em_json(self):
        self.entrar("NDE")
        resposta = self.client.get(reverse("qualidade:graficos_dados"), {"semestre": "x"})
        self.assertEqual(resposta.status_code, 404)
        self.assertIn("erro", resposta.json())
        self.assertContains(
            self.client.get(reverse("qualidade:graficos"), {"semestre": "x"}), "não encontrado"
        )

    def test_pagina_aponta_para_o_endpoint_e_o_vendor_local(self):
        self.entrar("NDE")
        pagina = self.client.get(reverse("qualidade:graficos"), {"semestre": "2098.1"})
        self.assertContains(pagina, "/graficos/dados/?semestre=2098.1")
        self.assertContains(pagina, "chart.umd.min.js")
        self.assertNotContains(pagina, "cdn")
        self.assertNotContains(pagina, "Aluno")

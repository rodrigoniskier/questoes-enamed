"""Garante que a poda preserva os backups recentes e não toca arquivos alheios."""

import tempfile
import unittest
from pathlib import Path

from ops.prune_backups import main, podar

SUFIXOS = (".sqlite3", "-resultados.sqlite3", ".counts.json", ".env", ".wsgi.py", "-media.tar.gz")


class PodaBackupsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def conjunto(self, rev, stamp):
        for sufixo in SUFIXOS:
            (self.dir / f"pre_auditoria-{rev}-{stamp}{sufixo}").write_text("x")

    def nomes(self):
        return sorted(p.name for p in self.dir.iterdir())

    def test_mantem_os_mais_recentes_por_data_e_nao_pelo_hash(self):
        self.conjunto("ffffff0", "20261101T000000Z")
        self.conjunto("0000001", "20261103T000000Z")
        self.conjunto("aaaaaa2", "20261117T000000Z")
        removidos = podar(self.dir, 2)
        self.assertEqual(len(removidos), 6)
        restantes = self.nomes()
        self.assertEqual(len(restantes), 12)
        self.assertFalse(any("20261101" in n for n in restantes))

    def test_nunca_remove_o_ultimo_nem_arquivos_alheios(self):
        self.conjunto("aaaaaa2", "20261117T000000Z")
        (self.dir / "notas.txt").write_text("meu")
        (self.dir / "pre_auditoria-manual.sqlite3").write_text("meu")
        self.assertEqual(podar(self.dir, 1), [])
        with self.assertRaises(ValueError):
            podar(self.dir, 0)
        self.assertIn("notas.txt", self.nomes())
        self.assertIn("pre_auditoria-manual.sqlite3", self.nomes())

    def test_simulacao_nao_apaga_e_all_desativa(self):
        self.conjunto("a1", "20261101T000000Z")
        self.conjunto("b2", "20261102T000000Z")
        self.assertEqual(len(podar(self.dir, 1, simular=True)), 6)
        self.assertEqual(len(self.nomes()), 12)
        self.assertEqual(main([str(self.dir), "all"]), 0)
        self.assertEqual(len(self.nomes()), 12)
        self.assertEqual(main([str(self.dir), "0"]), 2)
        self.assertEqual(main([str(self.dir), "1"]), 0)
        self.assertEqual(len(self.nomes()), 6)

    def test_nao_segue_links_simbolicos(self):
        alvo = self.dir / "fora.txt"
        alvo.write_text("preservar")
        self.conjunto("a1", "20261101T000000Z")
        self.conjunto("b2", "20261102T000000Z")
        (self.dir / "pre_auditoria-c3-20261031T000000Z.env").symlink_to(alvo)
        podar(self.dir, 2)
        self.assertEqual(alvo.read_text(), "preservar")

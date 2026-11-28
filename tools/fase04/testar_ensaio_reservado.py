"""Contraprovas locais do filtro de evidências e da identidade da distribuição."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from ensaio_reservado import CASOS, FalhaEnsaio, conferir_e_extrair, ler_json, verificar_prova

PROVAS = Path(__file__).resolve().parents[2] / "docs/provas/r6-publica-2"

def sha(conteudo):
    return hashlib.sha256(conteudo).hexdigest()

class EnsaioReservado(unittest.TestCase):
    def test_so_extrai_o_zip_e_o_manifesto_esperados(self):
        with TemporaryDirectory() as temp:
            area = Path(temp)
            arquivo = area / "pacote.zip"
            mf = json.dumps({"arquivos": {"programa": sha(b"codigo")}}).encode()
            with ZipFile(arquivo, "w") as z:
                z.writestr("MANIFESTO_PROGRAMA.json", mf)
                z.writestr("programa", "codigo")
            zip_sha, mf_sha = sha(arquivo.read_bytes()), sha(mf)
            for esperado, manifesto in (("0"*64, mf_sha), (zip_sha, "0"*64)):
                with self.assertRaises(FalhaEnsaio):
                    conferir_e_extrair(arquivo, area / "rejeitado", esperado, manifesto)
                self.assertFalse((area / "rejeitado").exists())
            self.assertEqual(conferir_e_extrair(arquivo, area / "aceito", zip_sha, mf_sha), (zip_sha, mf_sha))
            with ZipFile(arquivo, "a") as z:
                z.writestr("fora-do-inventario", "nao esperado")
            with self.assertRaisesRegex(FalhaEnsaio, "inventario"):
                conferir_e_extrair(arquivo, area / "rejeitado", sha(arquivo.read_bytes()), mf_sha)

    def test_publicacao_aceita_apenas_as_medidas_previstas(self):
        for caso, (_, nome) in CASOS.items():
            prova = ler_json(PROVAS / nome)
            identidade = {"zip": prova.get("zip_sha256"), "manifesto": prova.get("manifesto_sha256")}
            prova["diagnostico"] = "MARCADOR-QUE-DEVE-PERMANECER-RESERVADO"
            medidas = verificar_prova(caso, prova, identidade)
            self.assertTrue(all(type(v) in (int, bool) for v in medidas.values()))
            if caso != "hipervisor":
                with self.assertRaisesRegex(FalhaEnsaio, "outra-composicao"):
                    verificar_prova(caso, prova, dict(identidade, zip="0"*64))
            if caso in ("volume", "sistema"):
                prova["ciclos"]["reabertura_ativa"]["efeitos"] = 2
                with self.assertRaisesRegex(FalhaEnsaio, "conciliacao"):
                    verificar_prova(caso, prova, identidade)
            elif caso == "identidades":
                prova["segundo_recusou_credencial_do_primeiro"] = False
                with self.assertRaisesRegex(FalhaEnsaio, "isolamento"):
                    verificar_prova(caso, prova, identidade)

if __name__ == "__main__":
    unittest.main()

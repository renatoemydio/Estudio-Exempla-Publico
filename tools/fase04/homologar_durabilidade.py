"""Confere publicação de arquivos de decisão quando a sincronização do disco falha."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from homologar import registrar, sha


def executar(root, dist, saida):
    import controle_operador as controle
    from lote_audiovisual import nova_copia

    area = root / "ensaio-de-gravacao"
    area.mkdir()
    fonte = area / "apresentado.txt"
    destino = area / "narracao.txt"
    fonte.write_bytes(b"Texto sintetico da revisao apresentada.")
    assinatura = sha(fonte)
    with patch("os.fsync", side_effect=OSError("Sincronizacao interrompida no ensaio")):
        try:
            nova_copia(fonte, destino, assinatura)
        except OSError:
            pass
        else:
            raise AssertionError("A copia confirmou sucesso sem sincronizar o arquivo.")
    assert not destino.exists()
    nova_copia(fonte, destino, assinatura)
    nova_copia(fonte, destino, assinatura)
    assert sha(destino) == assinatura

    outro = area / "outra-revisao.txt"
    outro.write_bytes(b"Outra revisao sintetica.")
    encontro = Barrier(2)
    concorrente = area / "saida-concorrente.txt"

    def publicar(origem):
        encontro.wait(timeout=10)
        try:
            nova_copia(origem, concorrente, sha(origem))
            return True
        except (ValueError, FileExistsError):
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        resultados = list(pool.map(publicar, [fonte, outro]))
    assert sum(resultados) == 1
    assert sha(concorrente) == sha([fonte, outro][resultados.index(True)])

    registro = area / "recibo.json"
    controle.write(registro, {"revisao": 1})
    with patch("os.fsync", side_effect=OSError("Falha de disco")):
        try:
            controle.write(registro, {"revisao": 2})
        except OSError:
            pass
        else:
            raise AssertionError("O recibo foi publicado antes da sincronizacao.")
    assert controle.read(registro) == {"revisao": 1}
    controle.write(registro, {"revisao": 2})
    assert controle.read(registro) == {"revisao": 2}
    assert not list(area.glob("*.tmp"))
    registrar(saida, "durabilidade", dist, {"PS-03-gravacao": {
        "falha_de_disco_preservou_estado": True, "repeticao_com_mesmos_bytes": True,
        "vencedor_concorrente_preservado": True}})

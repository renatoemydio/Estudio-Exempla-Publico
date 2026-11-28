"""Apenas a cópia identificada do espelho pode ser retirada. Exercita edição concorrente e resíduo."""
from unittest.mock import patch
from homologar import DADOS,episodio,recusa,registrar,sha,salvar
def executar(root,dist,saida):
    import intercambio_estudio as io
    import controle_operador as api
    from caixa_producao import Caixa
    from materiais_conferencia import arq
    ep=episodio(root); data=root/DADOS;cx=Caixa(data);area=root/"Espelho_Simulado"
    api.change(False,"painel",api.control(data)["revisao"],data)
    salvar(data/"ordem_audiovisual.json",{"id":"ordem","episodios":["EP991"],"ate":"ENTREGA"})
    src=ep/"material.txt";src.write_text("Ensaio curto de propriedade.",encoding="utf8")
    corpo={"ordem":"ordem","episodio":"EP991","etapa":"REDACAO_ROTEIRO","responsavel":"CHATGPT","arquivos":[arq(ep,src,"texto")]}
    ident=cx.propor("propriedade",corpo)
    io.sincronizar(data,area,cx)
    pasta=area/"Materiais";copia=next(pasta.glob("*material.txt"))
    alheio=pasta/"nota-do-operador.txt";alheio.write_bytes(b"preservar")
    with cx.transacao() as con:con.execute("UPDATE demanda SET estado='ARQUIVADA' WHERE id=?",(ident,))
    copia.write_bytes(b"edicao manual")
    io.sincronizar(data,area,cx)
    assert copia.read_bytes()==b"edicao manual"
    copia.write_bytes(src.read_bytes())
    from pathlib import Path
    real=Path.unlink
    def sincronizador(p,*args,**kwargs):
        if p.name==copia.name+".tmp":
            real(p,*args,**kwargs);copia.write_bytes(src.read_bytes());return
        return real(p,*args,**kwargs)
    with patch.object(Path,"unlink",sincronizador):
        io.sincronizar(data,area,cx)
    fila=api.read(area/"fila.json")
    assert any(x["motivo"]=="RESIDUO_SINCRONIZACAO" for x in fila["limpeza_pendente"])
    io.sincronizar(data,area,cx)
    assert not copia.exists() and alheio.read_bytes()==b"preservar" and src.is_file()
    externa=root/"juncao-de-ensaio/nota.txt"
    assert recusa(io.publicar,externa,{"invalido":True}) and externa.read_bytes()==b"sentinela"
    registrar(saida,"limpeza",dist,{"PS-05":{"residuo":fila["limpeza_pendente"],"edicao_externa_preservada":True,
            "alheio":sha(alheio),"original":sha(src),"retirada_verificada":True,"redirecionamento_recusado":True}})

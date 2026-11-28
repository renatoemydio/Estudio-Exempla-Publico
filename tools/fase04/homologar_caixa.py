"""Troca respostas por MCP e pelo espelho, mede prazos, recusas e reaplicações em uma só caixa."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import sqlite3
import time

from homologar import DADOS, episodio, ler, mcp, registrar, salvar


def executar(root, dist, saida):
    from aplicacao_respostas import aplicar
    from caixa_producao import Caixa
    import controle_operador as api
    import intercambio_estudio as canal
    data = root/DADOS
    ep = episodio(root)
    code = "EP991"
    ordem = {"id":"ordem-homologacao", "episodios":[code], "ate":"ENTREGA"}
    salvar(data/"ordem_audiovisual.json",ordem)
    alvo = ep/"amostra.txt"
    alvo.write_text("Texto integral da homologação.",encoding="utf-8")
    digest = sha256(alvo.read_bytes()).hexdigest()
    box = Caixa(data)
    base = {"ordem":ordem["id"], "episodio":code, "responsavel":"CHATGPT", "etapa":"ENSAIO_TECNICO", "escopo":"FIXTURE",
            "arquivos":[{"papel":"texto","caminho":alvo.name,"sha256":digest}]}
    salvar(data/"controle_do_ensaio.json",{"sha256":digest,"cor":"verde","posicao":"centro"})
    def propor(chave, **kw):
        ident = box.propor(chave,{**base,**kw})
        return {"id":ident,"versao":box.obter(ident)["versao"]}
    def cmd(item, acao, erro=False, **kw):
        return mcp(root,"responder_demanda",{**item,"acao":acao,**kw},falha=erro)
    def receber(i):
        return cmd(i,"RECEBIDO",prova="recibo-tecnico-"+i["id"])
    voto={"tipo":"DIAGNOSTICO","cor":"verde","posicao":"centro","sha256":digest}
    espelho=root/"Espelho_Simulado"
    velho=propor("expirado",expira_em=1)
    cmd(velho,"RECEBIDO",True,prova="recebimento-tardio")
    mcp(root,"abrir_material",{**velho,"papel":"texto"},falha=True)
    canal.sincronizar(data,espelho,box)
    assert velho["id"] not in [x["id"] for x in ler(espelho/"fila.json")["pendencias"]]
    novo=cmd(velho,"RENOVAR",expira_em=int(time.time())+7200)
    atual={k:novo[k] for k in ("id","versao")}
    assert atual!=velho and box.obter(atual["id"])["corpo"]["demanda_anterior"]==velho["id"]
    assert box.obter(velho["id"])["estado"]=="SUPERADA"
    receber(atual)
    cmd(atual,"RESPONDER",True,resposta={**voto,"episodio":"EP998"})
    cmd(atual,"RESPONDER",True,resposta={**voto,"ordem":"outra"})
    cmd(atual,"RESPONDER",True,resposta={**voto,"tipo":"PLANO_DE_CENA"})
    cmd(atual,"RESPONDER",True,resposta={**voto,"sha256":"a"*64})
    assert Caixa(data).obter(atual["id"])["resposta"] is None
    # Os dois canais invocam as entradas que realmente usam e compartilham somente dados e SQLite.
    mesmo={**atual,"acao":"RESPONDER","resposta":voto}
    salvar(espelho/"Respostas"/"homologacao.json",mesmo)
    with ThreadPoolExecutor(2) as pool:
        f=pool.submit(mcp,root,"responder_demanda",mesmo)
        canal.sincronizar(data,espelho,Caixa(data))
        assert f.result()["marca"]=="RESPONDIDO"
    evento=aplicar(data,api,Caixa(data),box.obter(atual["id"]))
    assert evento["estado"]=="APLICADA" and evento["recibo"]["sha256"]==digest
    assert cmd(atual,"RESPONDER",resposta=voto)["recibo"]==evento["recibo"]
    cmd(atual,"RESPONDER",True,resposta={**voto,"posicao":"outra"})
    cant=len([e for e in box.eventos(atual["id"]) if e["tipo"]=="RESPONDIDO"])
    assert cant==1
    canal.sincronizar(data,espelho,Caixa(data))
    assert ler(espelho/"Recibos"/(atual["id"]+".json"))["recibo"]==evento["recibo"]
    aplicado=cmd(atual,"CONSULTAR")
    assert aplicado["recibo"]==evento["recibo"]
    with sqlite3.connect(box.path) as con:
        conflitos=con.execute("SELECT COUNT(*) FROM recusa_resposta WHERE demanda=?",(atual["id"],)).fetchone()[0]
    assert conflitos>=5
    registrar(saida,"caixa",dist,{"CM-05":{"recusas_antes_da_escrita":4,"conflitos_registrados":conflitos,"recibo":evento["recibo"]},
            "CM-07":{"recusa_receber_e_abrir_expirado":True,"anterior":velho,"renovada":atual,"espelho_omitiu_expirada":True},
            "CM-09":{"respostas_concorrentes":2,"efeitos":cant,"recibos_iguais_no_mcp_e_espelho":True}})

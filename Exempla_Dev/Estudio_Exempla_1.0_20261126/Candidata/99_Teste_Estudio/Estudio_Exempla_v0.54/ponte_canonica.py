"""Contrato da ponte privada com o acervo operacional. A leitura não solicita produção."""
import json
import sys
import re
from caixa_producao import Caixa,digest
import lote_audiovisual as lote
import materiais_conferencia as mat
import controle_operador as api
import intercambio_estudio as troca
import diagnostico_ponte
from aplicacao_respostas import aplicar

def quadro(code,gate,data=api.DATA):
    if not re.fullmatch(r"EP\d{3}",code) or gate not in {"SCRIPT_APPROVAL","AUDIOVISUAL_APPROVAL"}: raise ValueError("Portão indisponível para esta ordem.")
    order=api.read(data/"ordem_audiovisual.json",{})
    if code not in order.get("episodios",[]):raise ValueError("Episódio fora da ordem.")
    if api.control(data)["pausado"] or api.canonical(data).get("episodios",{}).get(code,{}).get("pausado"):
        raise ValueError("O operador pausou a apresentação deste episódio.")
    if gate=="SCRIPT_APPROVAL":
        ep=lote.episodio(code)
        state=api.canonical(data)["episodios"][code]
        scripts=[a for a in state.get("aprovacoes",[]) if a.get("gate")==gate]
        if scripts and scripts[-1].get("resultado")=="APROVADO": raise ValueError("O roteiro já foi aprovado.")
        req=mat.portao_roteiro(code,state)
    else:
        ep,ctrl,_,_=lote.dados(code);req=mat.portao(code,api)
    box=Caixa(data)
    i=troca.registrar(box,order,req);item=box.obter(i)
    if item["estado"] not in {"AGUARDA_DECISAO_HUMANA","RESPOSTA_AGUARDANDO_APLICACAO","APLICADA"}:raise ValueError("Portão superado.")
    files={x["papel"]:x for x in req["arquivos"]}
    if gate=="SCRIPT_APPROVAL":
        source=files["roteiro_candidato"]
        p=mat.material_roteiro(code,{"caminho_relativo":source["caminho"],"checksum":source["sha256"]})
        snap={"gate":gate,"episodio":code,"checkpoint":source["sha256"],"roteiro":source["sha256"]}
        assets=[{"sha256":source["sha256"],"mime":"text/plain","nome":"Roteiro narrado","bytes":p.stat().st_size,"local":str(p)}]
        return {"ep":{"episodio":code,"escopo":"FIXTURE_SINTETICA" if troca.ISOLADO else "REAL"},"snapshot":snap,"snapshot_hash":digest(snap),"items":assets,"id":i,"versao":item["versao"]}
    cp=api.read(lote.arquivo(ep,files["checkpoint"]["caminho"],ep))
    snapshot={"gate":gate,"episodio":code,"checkpoint":req["checkpoint_sha256"],"manifesto":req["manifesto_sha256"],
              "roteiro":cp["roteiro_sha256"],"dossie":cp["dossie_sha256"],"audio":cp["audio_sha256"],"prancha":cp["prancha_sha256"],
              "quadros":[[c["cena"],c["sha256"]] for c in cp["cenas"]]}
    assets=[]
    def one(path,sha,nome,mime):
        if not lote.conferir_assinatura(path,sha): raise ValueError("Arquivo alterado: "+nome)
        assets.append({"sha256":sha,"mime":mime,"nome":nome,"bytes":path.stat().st_size,"local":str(path)})
    for k,mime in (("audio","audio/mpeg"),("prancha","image/png")):
        one(lote.arquivo(ctrl,cp[k],ep),cp[k+"_sha256"],k,mime)
    for c in cp["cenas"]:
        one(lote.arquivo(ctrl,c["arquivo"],ep),c["sha256"],"Cena "+c["cena"],"image/png")
    return {"ep":{"episodio":code,"escopo":"FIXTURE_SINTETICA" if troca.ISOLADO else "REAL"},"snapshot":snapshot,"snapshot_hash":digest(snapshot),"items":assets,"id":i,"versao":item["versao"]}

def executar(action, val):
    box=Caixa(api.DATA)
    if action=="pausar_fila":
        if val.get("fila") != "LOTE_AUDIOVISUAL":
            raise ValueError("Fila desconhecida.")
        with api.locked(api.DATA):
            path = api.DATA / "ordem_audiovisual.json"
            order = api.read(path)
            if not order.get("suspensa"):
                api.write(path, {**order,"suspensa":True,"comando_pausa":val["comando"]})
            return {"fila":val["fila"],"efeito":"FILA_PAUSADA","ordem":order["id"]}
    if action=="listar":return troca.resumo()
    if action=="obter":return box.obter(val["id"])
    if action=="enviado":
        row=box.marcar(val["id"],val["versao"],"ENVIADO","Ponte privada confirmou o manifesto e todos os arquivos desta versão.")
        return {"id":row["id"],"versao":row["versao"],"marca":row["marca"]}
    if action=="materiais":
        item=box.obter(val["id"])
        pedido=item["corpo"]
        pausa=api.control(api.DATA)["pausado"] or api.canonical(api.DATA).get("episodios",{}).get(pedido.get("episodio"),{}).get("pausado")
        if pausa and not diagnostico_ponte.eh_servico(pedido) and not (troca.ISOLADO and pedido.get("escopo")=="FIXTURE"):
            raise ValueError("Entrega editorial em pausa.")
        return mat.pacote_da_demanda(item,val["versao"])
    if action=="tratar":return troca.atender(val)
    if action=="preparar":
        result=quadro(val["episodio"],val["gate"])
        if box.obter(result["id"])["estado"]!="AGUARDA_DECISAO_HUMANA":raise ValueError("Esta versão já recebeu uma decisão.")
        return result
    if action=="decidir":
        r=quadro(val["episodio"],val["gate"])
        if r["snapshot_hash"]!=val["snapshot_sha256"] or val["escopo"]!=r["ep"]["escopo"]:raise ValueError("O conjunto examinado mudou.")
        msg="Página privada autenticada, comando "+val["id_comando"]
        row = box.obter(r["id"])
        provas = [json.loads(e["dados"]) for e in box.eventos(r["id"]) if e["tipo"]=="APRESENTADO"]
        if not provas or row["marca"] not in {"APRESENTADO","RESPONDIDO"}:
            raise ValueError("É necessária uma apresentação confirmada antes da decisão.")
        result = {"APROVADO":"APROVADO","REJEITADO":"REPROVADO","AJUSTES_SOLICITADOS":"AJUSTES_SOLICITADOS"}[val["resultado"]]
        resp={"tipo":"DECISAO_HUMANA","autor":"RENATO","resultado":result,"declaracao":val["declaracao"],
              "referencia_mensagem":msg,"resposta_a":provas[-1]["prova"],"ambiente":"HOMOLOGACAO" if troca.ISOLADO else "OPERACIONAL","checkpoint_sha256":r["snapshot"]["checkpoint"]}
        row=box.responder(r["id"],r["versao"],resp)
        return aplicar(api.DATA,api,box,row)
    raise ValueError("Operação desconhecida.")
if __name__=="__main__":
    print(json.dumps(executar(sys.argv[1],json.load(sys.stdin)),ensure_ascii=False))

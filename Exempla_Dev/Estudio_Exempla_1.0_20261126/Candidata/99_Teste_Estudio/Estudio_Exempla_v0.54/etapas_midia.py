"""Seleciona prévia ou entrega apenas por ordem específica e pela decisão vinculada."""
import json
from ambiente_execucao import ISOLADO
from pathlib import Path
import caixa_producao
import controle_operador as api
import lote_audiovisual as lote
import materiais_conferencia as mat

def obter_decisao(code, checkpoint, data, *, leitura_integral=True):
    import modos_producao as modos
    order = api.read(data/"ordem_audiovisual.json",{}).get("id")
    if order and modos.obter(data,order,code):
        gate = mat.portao(code,api,leitura_integral=leitura_integral)
        if checkpoint != gate["checkpoint_sha256"]: return None
        return modos.vincular_convergencia(data,order,code,checkpoint,gate)
    _,ctrl,_,_=lote.dados(code)
    history=[g for g in api.canonical(data)["episodios"][code].get("aprovacoes",[]) if g.get("gate")=="AUDIOVISUAL_APPROVAL"]
    if not history or history[-1]["resultado"]!="APROVADO": return None
    prefix="Exempla/decisao/"
    comment=history[-1].get("comentario","")
    if not comment.startswith(prefix): return None
    ident=comment.split(" | ",1)[0][len(prefix):]
    from uuid import UUID
    if str(UUID(ident))!=ident: return None
    p=ctrl/(code+"_DECISAO_AUDIOVISUAL_"+ident+".json")
    d=api.read(p,{})
    if (d.get("resultado")!="APROVADO" or d.get("origem")!=("HOMOLOGACAO" if ISOLADO else "Renato") or
            d.get("checkpoint_sha256")!=checkpoint or d.get("demanda")!=ident or mat.portao(code,api,leitura_integral=leitura_integral)["checkpoint_sha256"]!=checkpoint):
        return None
    return {**d,"id":ident,"origem":"OPERADOR"}

def decisao_vigente(code,data):
    _,ctrl,_,_=lote.dados(code)
    cp=ctrl/(code+"_CHECKPOINT_AUDIOVISUAL.json")
    return cp.is_file() and bool(obter_decisao(code,lote.sha(cp),data,leitura_integral=False))

def proxima(data,ordem):
    stage="PREVIA" if ordem["ate"]=="PREVIA" else "ENTREGA"
    waiting=None
    priorities=set(ordem.get("prioridade_preservada", []))
    states=api.canonical(data).get("episodios",{})
    for code in ordem["episodios"]:
        if waiting and priorities and code not in priorities:
            return waiting
        if states.get(code,{}).get("pausado"):
            waiting=waiting or ("EPISODIO_PAUSADO",code,None)
            continue
        ep,ctrl,_,_=lote.dados(code)
        cp=ctrl/(code+"_CHECKPOINT_AUDIOVISUAL.json")
        if not cp.is_file():
            waiting=waiting or ("AGUARDA_REVISAO_SEQUENCIA",code,None)
            continue
        sig=lote.sha(cp)
        if stage=="ENTREGA" and not obter_decisao(code,sig,data):
            waiting=waiting or ("AGUARDA_APROVACAO_HUMANA",code,None)
            continue
        plan=ctrl/(code+"_PLANO_CONVERGENCIA_"+sig[:12]+".json")
        if stage=="ENTREGA" and not plan.is_file():
            waiting=waiting or ("AGUARDA_MAPA_CONVERGENCIA",code,None)
            continue
        registro=ctrl/(code+"_"+stage+"_"+sig[:12]+"_RECIBO.json")
        if registro.is_file():
            previous=api.read(registro)
            p=Path(previous["recibo"])
            if p.is_file() and lote.sha(p)==previous["sha256"]: continue
            waiting=waiting or ("FALHA_RECIBO_MIDIA",code,None)
            continue
        return ("PREPARAR_PREVIA" if stage=="PREVIA" else "FECHAR_ENTREGA"),code,None
    return waiting or ("TRABALHO_CONCLUIDO",None,None)


def executar(data,order,code):
    import entrega_audiovisual as media
    ep,ctrl,_,_=lote.dados(code)
    gate=mat.portao(code,api); sig=gate["checkpoint_sha256"]
    stage="PREVIA" if order["ate"]=="PREVIA" else "ENTREGA"
    plan=ctrl/(code+"_PLANO_CONVERGENCIA_"+sig[:12]+".json")
    if api.read(data/"ordem_audiovisual.json")!=order:raise ValueError("Ordem alterada antes da mídia.")
    api.require_active(data)
    import modos_producao as modos
    percurso=modos.obter(data,order["id"],code)
    res=media.executar(ep,plan if stage=="ENTREGA" else None,etapa=stage,obter_decisao=lambda c,h:obter_decisao(c,h,data),
                       trava=lambda:api.locked(data), zip_exigido=modos.precisa_zip(percurso) if percurso else None)
    name=ctrl/(code+"_"+stage+"_"+sig[:12]+"_RECIBO.json")
    # O próprio renderizador reabre todos os arquivos e confere a ordem e a decisão no fim.
    packet=ctrl/(code+"_"+stage+"_"+sig[:12]+"_RESULTADO.json")
    if packet.exists() and api.read(packet)!=res:raise ValueError("Edição anterior divergente.")
    if not packet.exists():api.write(packet,res)
    with api.locked(data):
        api.require_active(data)
        if api.read(data/"ordem_audiovisual.json") != order: raise ValueError("Ordem superada antes do recibo.")
        if stage=="ENTREGA": modos.entrega(data,order["id"],code,res)
        api.write(name,{"ordem":order["id"],"etapa":stage,"recibo":str(packet),"sha256":lote.sha(packet)})
    return api.read(name)

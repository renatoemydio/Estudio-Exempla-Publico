"""Aplica respostas somente à ordem e aos bytes examinados; registro por operação permite retomada."""
import json
import os
from pathlib import Path
import re
import subprocess
import time
import lote_audiovisual as lote
from caixa_producao import Caixa, conferir_decisao, digest
import materiais_conferencia as materiais
import diagnostico_ponte

def exigido(texto, minimo=1, maximo=4000):
    if not isinstance(texto,str) or not minimo<=len(texto.strip())<=maximo:
        raise ValueError("Campo de texto obrigatório ausente ou longo demais.")
    return texto.strip()

def chamar_nucleo(data,name,args):
    from controle_operador import locked
    from recuperacao_dados import registrar
    with locked(data):
        registrar(data)
        try:
            return _chamar_nucleo(data,name,args)
        finally:
            registrar(data)


def _chamar_nucleo(data,name,args):
    from estudio_v052 import migrar_config
    migrar_config(data)
    req={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":name,"arguments":args}}
    exe=Path(__file__).with_name("Estudio_Exempla_Core_v0.50.exe")
    proc=subprocess.run([str(exe)],input=json.dumps(req)+"\n",text=True,encoding="utf-8",
         cwd=exe.parent,env={**os.environ,"ESTUDIO_EXEMPLA_DATA_DIR":str(data)},capture_output=True,timeout=15,
         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if proc.returncode or not proc.stdout.strip(): raise ValueError("Núcleo não confirmou a operação.")
    envelope=json.loads(proc.stdout.strip().splitlines()[-1])
    if envelope.get("error") or envelope.get("result",{}).get("isError"):
        raise ValueError("O núcleo rejeitou o registro do portão: "+str(envelope)[:300])

def registrar_gate(data, api, detail, reply, ident):
    code=detail["episodio"]
    ref=exigido(reply.get("referencia_mensagem"),4,300)
    provas=[json.loads(r["dados"]).get("prova") for r in Caixa(data).eventos(ident) if r["tipo"]=="APRESENTADO"]
    fala=conferir_decisao(detail,reply,provas)
    result=reply.get("resultado")
    gate = detail["etapa"]
    script = gate == "SCRIPT_APPROVAL"
    bound = materiais.portao_roteiro(code, api.canonical(data)["episodios"][code]) if script else materiais.portao(code,api,leitura_integral=True)
    if bound["checkpoint_sha256"]!=detail["checkpoint_sha256"]: raise ValueError("O checkpoint apresentado mudou.")
    if script:
        ep=lote.episodio(code); ctrl=ep/"99_Work/01_Controle"
        ctrl.mkdir(parents=True,exist_ok=True)
        path=ctrl/(code+"_DECISAO_ROTEIRO_"+ident+".json")
    else:
        ep,ctrl,_,_=lote.dados(code)
        path=ctrl/(code+"_DECISAO_AUDIOVISUAL_"+ident+".json")
    from ambiente_execucao import ISOLADO
    origem = "HOMOLOGACAO" if ISOLADO else "Renato"
    value={"demanda":ident,"gate":gate,"episodio":code,"origem":origem,"resultado":result,
           "declaracao":fala,"referencia_mensagem":ref,"checkpoint_sha256":bound["checkpoint_sha256"],
           "manifesto_sha256":bound.get("manifesto_sha256"),"arquivos":bound["arquivos"],
           "alcance":bound["alcance"],"publicacao_autorizada":False}
    if path.exists():
        anterior = api.read(path)
        # Registro RC4 de uma réplica pode preexistir à identificação do ator de ensaio.
        if ISOLADO and anterior.get("origem") == "Renato" and anterior.get("demanda") == ident:
            anterior = {**anterior, "origem":origem}
        if anterior != value:
            raise ValueError("Conflito de decisão previamente registrada.")
    Caixa(data).intencao(ident, detail, reply, origem)
    # A decisão assinada pelos hashes permanece no histórico inclusive quando um arquivo é substituído.
    # O registro complementar do núcleo usa o mesmo identificador para reconciliar interrupção após o envio.
    link="Exempla/decisao/"+ident
    canonical=api.canonical(data)
    approvals=canonical["episodios"][code].get("aprovacoes",[])
    matching=[g for g in approvals if g.get("comentario","").split(" | ", 1)[0] == link]
    if script and result=="APROVADO":
        part=bound["arquivos"][0]
        src=materiais.material_roteiro(code, {"caminho_relativo":part["caminho"],"checksum":part["sha256"]})
        txt=src.read_text("utf-8-sig")
        if not txt.strip() or re.search(r"(?m)^\s*(?:#{1,6} |\[.*?\]|[-*] )", txt):
            raise ValueError("O arquivo aprovado precisa conter exclusivamente o texto pronunciável.")
        target=ep/"03_Audio"/(code+"_Texto-da-Narracao.txt")
        target.parent.mkdir(parents=True,exist_ok=True)
        lote.nova_copia(src,target,part["sha256"])
    if not path.exists(): api.write(path,value)
    if not matching:
        answer="APROVADO" if result=="APROVADO" else "REJEITADO"
        args={"episodio":code,"gate":gate,"resultado":answer,
              "comentario":f"{link} | {fala} | checkpoint SHA-256 {bound['checkpoint_sha256']} | {ref}"}
        chamar_nucleo(data,"exempla_registrar_aprovacao",args)
    after=api.canonical(data)["episodios"][code]["aprovacoes"]
    if len([g for g in after if g.get("comentario","").split(" | ", 1)[0] == link])!=1 or after[:len(approvals)]!=approvals:
        raise ValueError("O histórico canônico não confirmou uma decisão única.")
    if script and result=="APROVADO":
        artifact={"tipo":"ROTEIRO_APROVADO","caminho_relativo":str(target.relative_to(lote.ROOT)),"status":"APROVADO","checksum":part["sha256"]}
        def bound_artifact():
            return [a for a in api.canonical(data)["episodios"][code].get("artefatos",[]) if all(a.get(k)==v for k,v in artifact.items())]
        if not bound_artifact():
            chamar_nucleo(data,"exempla_registrar_artefato",{"episodio":code,**artifact})
        if len(bound_artifact())!=1: raise ValueError("Artefato do roteiro não confirmado.")
    return {"arquivo":str(path.relative_to(lote.ROOT)),"sha256":lote.sha(path),"registro_canonico":link,
            "resultado":result,"estado":"DECISAO_DE_ENSAIO_REGISTRADA" if ISOLADO else "DECISAO_HUMANA_REGISTRADA","origem":origem}

def insumos_retrabalho(ep, reply):
    prompt=exigido(reply.get("prompt_correcao"),35,4500)
    ref=lote.arquivo(ep,exigido(reply.get("referencia_correcao")),ep)
    if ref.suffix.lower()!=".png" or lote.sha(ref)!=reply.get("referencia_correcao_sha256"):
        raise ValueError("Referência de correção divergente.")
    return prompt,ref

def plano_retrabalho(ep, ctrl, row, request, reply, ident, api):
    code=request["episodio"]; cena=request["cena"]
    prompt,ref=insumos_retrabalho(ep,reply)
    catalog=ctrl/(code+"_PLANOS-DE-RETOMADA.json"); records=api.read(catalog,{})
    if records.get(cena,{}).get("demanda")==ident:
        return records[cena]
    classe=reply.get("classe","LEGADO")
    if request.get("classes_retrabalho") and classe not in request["classes_retrabalho"]:
        raise ValueError("Classifique a falha antes de solicitar o retrabalho.")
    estrategia=exigido(reply.get("estrategia",prompt if classe=="LEGADO" else ""),8,4500)
    chave=digest([classe," ".join(estrategia.casefold().split())])
    usadas=dict(records.get(cena,{}).get("uso_estrategias",{}))
    esgotada=usadas.get(chave,0)>=2
    if not esgotada: usadas[chave]=usadas.get(chave,0)+1
    versions=[int(m[1]) for p in ep.glob("99_Work/**/"+code+"_CENA"+cena+"_T*")
              if (m:=re.search(r"_T(\d+)(?:_|\.|$)",p.name))]
    ultima=records.get(cena,{}).get("tentativa","T00")
    proposed=max(versions+[int(request.get("tentativa","T00")[1:]),int(ultima[1:])])+1
    if proposed>999: raise ValueError("Numeração das tentativas esgotada.")
    hist=ctrl/(code+"_PLANOS_ANTES_"+ident+".json")
    if catalog.exists() and not hist.exists(): lote.nova_copia(catalog,hist,lote.sha(catalog))
    target={"tentativa":f"T{proposed:02d}","estado_anterior":row["estado"],"referencia":str(ref.relative_to(ep)),
            "referencia_sha256":lote.sha(ref),"prompt":prompt,"origem":"Revisão editorial ChatGPT","demanda":ident}
    target.update(classe=classe,estrategia=estrategia,uso_estrategias=usadas,situacao="EXIGE_NOVA_ESTRATEGIA" if esgotada else "PLANEJADA")
    records[cena]=target; api.write(catalog,records)
    if api.read(catalog)[cena]!=target: raise ValueError("Plano de correção não persistiu.")
    return target

def cena(data, api, request, reply, ident):
    code=request["episodio"]; num=request["cena"]; attempt=request["tentativa"]
    ep,ctrl,_,rows=lote.dados(code)
    for role in request["arquivos"]:
        if lote.sha(lote.arquivo(ep,role["caminho"],ep))!=role["sha256"]: raise ValueError("Material examinado mudou: "+role["papel"])
    expected={x["papel"]:x["sha256"] for x in request["arquivos"]}
    if (reply.get("tipo")!="PARECER_EDITORIAL" or reply.get("sha256")!=expected["imagem"] or
        reply.get("referencia_sha256")!=expected["referencia"] or reply.get("prompt_sha256")!=request["prompt_sha256"]):
        raise ValueError("Parecer não identifica a imagem, a referência e a direção examinadas.")
    diag=reply.get("diagnostico_avaliador")
    if diag not in {"FALHA_TECNICA","DUVIDA_INTERPRETATIVA","PARECER_VALIDO"}: raise ValueError("Classe de parecer inválida.")
    outcome=reply.get("resultado")
    if outcome not in {"CANDIDATA_INTERNA","RETRABALHAR","DILIGENCIA"}: raise ValueError("Resultado editorial inválido.")
    if outcome=="RETRABALHAR":
        insumos_retrabalho(ep,reply)
        if request.get("classes_retrabalho"):
            if reply.get("classe") not in request["classes_retrabalho"]: raise ValueError("Classe de retrabalho ausente.")
            exigido(reply.get("estrategia"),8,4500)
    observation=exigido(reply.get("observacao"),25)
    row=next(r for r in rows if r["cena"]==num)
    audit=ctrl/(f"{code}_CENA{num}_{attempt}_REVISAO_CHATGPT_{ident}.json")
    record={"demanda":ident,"pedido":request,"resposta":reply}
    if audit.is_file():
        if api.read(audit)!=record: raise ValueError("Parecer anterior divergente.")
    else:
        if digest(row)!=request["linha_sha256"]: raise ValueError("A linha da cena mudou antes do parecer.")
        api.write(audit,record)
    if outcome=="DILIGENCIA":
        return {"estado":"DILIGENCIA_EDITORIAL","orientacao":observation,"arquivo":str(audit.relative_to(lote.ROOT)),"sha256":lote.sha(audit)}
    local="CANDIDATA" if outcome=="CANDIDATA_INTERNA" else "REPROVADA"
    sig=lote.parecer(code,num,attempt,local,observation,api)
    row=next(r for r in lote.dados(code)[3] if r["cena"]==num)
    result={"estado":outcome,"arquivo":str(audit.relative_to(lote.ROOT)),"sha256":lote.sha(audit),
            "manifesto_sha256":sig,"aprovacao_humana":False}
    if outcome=="RETRABALHAR":
        result["plano"]=plano_retrabalho(ep,ctrl,row,request,reply,ident,api)
    elif not row["arquivo_candidato"] or lote.sha(lote.arquivo(ctrl,row["arquivo_candidato"],ep))!=expected["imagem"]:
        raise ValueError("Candidata divergente da bruta examinada.")
    return result

def aplicar(data,api,box,item):
    if item["estado"]!="RESPOSTA_AGUARDANDO_APLICACAO": return item
    req=item["corpo"]; rep=item["resposta"]; code=req["episodio"]; ident=item["id"]
    try:
        with api.locked(data):
            current=box.obter(ident)
            if current["estado"]!="RESPOSTA_AGUARDANDO_APLICACAO": return current
            box.vigente(req)
            order=api.read(data/"ordem_audiovisual.json",{})
            if req["ordem"]!=order.get("id"):
                raise ValueError("Ordem mudou; conferir autorização antes de aplicar.")
            if diagnostico_ponte.eh_servico(req):
                recebido_em = next(e["quando"] for e in box.eventos(ident) if e["tipo"]=="RESPONDIDO")
                return box.resultado(ident, recibo=diagnostico_ponte.conferir(req,rep,data,api,recebido_em))
            if code not in order.get("episodios",[]):
                raise ValueError("Episódio fora da ordem vigente.")
            if req.get("etapa")=="ENSAIO_TECNICO":
                from ambiente_execucao import ISOLADO, validar_area
                if not ISOLADO or req.get("escopo")!="FIXTURE":
                    raise ValueError("Ensaio fora da candidata isolada.")
                validar_area(data)
                expected=api.read(data/"controle_do_ensaio.json")
                target=lote.episodio(code)
                if "_FIXTURE_" not in target.name or req["arquivos"][0]["sha256"]!=expected["sha256"]:
                    raise ValueError("Material de ensaio divergente.")
                if rep.get("tipo")!="DIAGNOSTICO" or rep.get("sha256")!=expected["sha256"] or (rep.get("cor"),rep.get("posicao"))!=(expected["cor"],expected["posicao"]):
                    raise ValueError("A observação não corresponde aos pixels da fixture.")
                receipt={"estado":"ENSAIO_VISUAL_CONFERIDO","cor":rep["cor"],"posicao":rep["posicao"],"sha256":expected["sha256"],"producao_real":False}
                return box.resultado(ident,recibo=receipt)
            if api.control(data)["pausado"] or api.canonical(data).get("episodios",{}).get(code,{}).get("pausado"):
                return current
            if req["etapa"]=="PREPARAR_INSUMO_MODO":
                from modos_producao import operar
                if rep.get("tipo")!="INSUMO_DO_MODO" or req.get("execucao")=="OPERADOR" and not rep.get("referencia_operador"):
                    raise ValueError("Identifique o arquivo preparado e a devolução dos lotes pelo operador.")
                r=operar({"acao":"INSUMO","ordem":req["ordem"],"episodio":code,"revisao":req["revisao_modo"],
                          "papel":req["papel"],"caminho":rep["caminho"],"sha256":rep["sha256"],"comando":ident,"origem":req["execucao"],"auditoria":rep.get("auditoria")}, data)
                return box.resultado(ident,recibo={"revisao":r["revisao"],"insumo":r["insumos"][req["papel"]]})
            if req["etapa"]=="PORTAO_DO_MODO":
                from modos_producao import decidir
                return box.resultado(ident, recibo=decidir(data,current,box))
            preparacao=req["etapa"] in {"PESQUISA_E_DIRECAO","REDACAO_ROTEIRO","DOSSIE_E_LOTES"}
            if req["etapa"]=="SCRIPT_APPROVAL" or preparacao:
                ctrl=lote.episodio(code)/"99_Work/01_Controle"
                ctrl.mkdir(parents=True,exist_ok=True)
            else:
                ep,ctrl,_,_=lote.dados(code)
            with api.locked(ctrl):
                if req["etapa"] in {"AUDIOVISUAL_APPROVAL","SCRIPT_APPROVAL"}:
                    receipt=registrar_gate(data,api,req,rep,ident)
                elif preparacao:
                    import preparacao_editorial
                    receipt=preparacao_editorial.aplicar(data,req,rep,ident,api)
                else:
                    if req["etapa"]!="MAPA_CONVERGENCIA":
                        lote.conferir_roteiro(code,api.canonical(data))
                    if req["etapa"]=="AUDITORIA_VISUAL":
                        receipt=cena(data,api,req,rep,ident)
                        if receipt["estado"]=="DILIGENCIA_EDITORIAL":
                            n = int(req.get("numero_diligencia", 0)) + 1
                            if n > 2:
                                raise ValueError("Diligências editoriais esgotadas. A cena aguarda correção técnica identificada no parecer " + receipt["arquivo"])
                            follow = {**req, "numero_diligencia":n, "demanda_anterior":ident,
                                      "parecer_previo":receipt["orientacao"], "acao_esperada":
                                      "Examinar o ponto indicado no parecer anterior e confrontá-lo com a imagem, a direção e as referências."}
                            receipt["proxima_demanda"] = box.propor(item["chave"] + "/diligencia", follow)
                    elif req["etapa"]=="AVISO_CONCLUSAO":
                        if rep.get("tipo")!="AVISO_APRESENTADO":
                            raise ValueError("O aviso exige referência à apresentação no ChatGPT.")
                        receipt={"estado":"AVISO_APRESENTADO","mensagem":exigido(rep.get("referencia_mensagem"),4,400)}

                    elif req["etapa"]=="DIRECAO_DE_CENA":
                        from intercambio_estudio import aplicar_direcao
                        receipt=aplicar_direcao(req,rep,ident,api)
                    elif req["etapa"]=="MAPA_CONVERGENCIA":
                        import entrega_audiovisual as media
                        from etapas_midia import obter_decisao
                        body=rep.get("plano",{})
                        if rep.get("tipo")!="MAPA_CONVERGENCIA" or body.get("checkpoint_sha256")!=req["checkpoint_sha256"]:
                            raise ValueError("Mapa divergente do checkpoint.")
                        media.carregar(ep,body,"ENTREGA",lambda c,h:obter_decisao(c,h,data),False)
                        out=ctrl/(code+"_PLANO_CONVERGENCIA_"+req["checkpoint_sha256"][:12]+".json")
                        if out.exists() and api.read(out)!=body: raise ValueError("Mapa anterior divergente.")
                        if not out.exists(): api.write(out,body)
                        receipt={"estado":"MAPA_VERIFICADO","arquivo":str(out.relative_to(lote.ROOT)),"sha256":lote.sha(out)}
                    elif req["etapa"]=="REVISAO_SEQUENCIA":
                        from intercambio_estudio import aplicar_sequencia
                        receipt=aplicar_sequencia(req,rep,ident,api)
                    else:
                        if rep.get("tipo")!="DIAGNOSTICO": raise ValueError("Tipo de resposta técnica inválido.")
                        text=exigido(rep.get("orientacao"),25)
                        dest=ctrl/("DIAGNOSTICO_"+ident+".json")
                        val={"demanda":ident,"orientacao":text,"evidencias":rep.get("evidencias",[])}
                        if dest.is_file() and api.read(dest)!=val: raise ValueError("Diagnóstico divergente.")
                        if not dest.is_file(): api.write(dest,val)
                        receipt={"estado":"DIAGNOSTICO_REGISTRADO","arquivo":str(dest.relative_to(lote.ROOT)),"sha256":lote.sha(dest)}
                return box.resultado(ident,recibo=receipt)
    except (ValueError,RuntimeError,OSError,KeyError,StopIteration,subprocess.SubprocessError) as e:
        return box.resultado(ident,erro=str(e)[:900])

"""Intercâmbio autorizado de demandas, indicações de recebimento, respostas e recibos."""
import argparse
import json
import hashlib
import os
import re
import sys
import subprocess
import time
from pathlib import Path
from uuid import UUID
import controle_operador as api
import lote_audiovisual as lote
import auditoria_de_cena as auditoria
import materiais_conferencia as mat
import diagnostico_ponte
from caixa_producao import Caixa, digest, normal
from aplicacao_respostas import aplicar, exigido, plano_retrabalho
from ambiente_execucao import DATA, ISOLADO, PASTA_DRIVE, PERFIL

PASTA="Intercambio_ChatGPT"
DIRETORIO_URL=PERFIL.get("drive_url", str(PASTA_DRIVE / PASTA))
CLOSED={"APLICADA","SUPERADA","ARQUIVADA"}
def chave(req):
    return "/".join(str(x or "-") for x in (req["ordem"],req["episodio"],req.get("cena"),req["etapa"]))

def registrar(box,order,req):
    req={**req,"ordem":order["id"]}
    return box.propor(chave(req),req)

def detalhes_direcao(code,row):
    ep,ctrl,mf,_=lote.dados(code)
    trecho,doc=mat.trecho_dossie(ep,code,row["cena"])
    itens=[doc]
    if row.get("arquivo_bruto"): itens.append(mat.arq(ep,lote.arquivo(ctrl,row["arquivo_bruto"],ep),"ultima_bruta"))
    req=mat.pendencia(code,"DIRECAO_DE_CENA","Cena aberta sem plano executável correspondente ao estado atual.",itens,row["cena"])
    req.update(dossie_cena=trecho,linha_sha256=digest(row),estado_da_cena=row["estado"],
        acao_esperada="Conciliar planos e recibos já existentes antes de indicar prompt e referência identificados por hash.")
    return req

def coletar(data=DATA,box=None):
    box=box or Caixa(data); order=api.read(data/"ordem_audiovisual.json",{})
    if not order.get("id"): return []
    ids=[]
    diagnostico = diagnostico_ponte.demanda(data, api, order)
    if diagnostico:
        ids.append(registrar(box, order, diagnostico))
    else:
        sinal = api.read(data/"ponte_operacao_local.json",{}).get("ultimo_ok")
        if diagnostico_ponte.sinal_atual(sinal):
            box.encerrar_servico_restabelecido(chave({"ordem":order["id"],"episodio":None,"etapa":diagnostico_ponte.ETAPA}), sinal)
    if api.control(data)["pausado"]:
        return ids
    eps=api.canonical(data).get("episodios",{})
    bloqueia_expansao=False
    for code in order["episodios"]:
        if code not in order.get("prioridade_preservada",[]) and bloqueia_expansao: break
        import modos_producao as modos
        gates = modos.solicitar(data, order, code, box) if not eps.get(code,{}).get("pausado") else None
        if gates is not None:
            ids.extend(gates)
            continue
        epstate=eps.get(code,{})
        if epstate.get("pausado") or epstate.get("estado") in {"PUBLICADO","ARQUIVADO","FINALIZADO","CANCELADO","PACOTE_FINAL_ENTREGUE"}: continue
        try:
            scripts=[v for v in epstate.get("aprovacoes",[]) if v.get("gate")=="SCRIPT_APPROVAL"]
            if not scripts or scripts[-1].get("resultado")!="APROVADO":
                import preparacao_editorial
                request=preparacao_editorial.solicitar(code,epstate,order,api)
                ids.append(registrar(box,order,request))
                if code in order.get("prioridade_preservada",[]): bloqueia_expansao=True
                continue
            if order.get("ate")=="APROVACAO_ROTEIRO": continue
            controle=lote.episodio(code)/"99_Work/01_Controle"
            if not (controle/(code+"_MANIFESTO-DE-CENAS.csv")).is_file():
                import preparacao_editorial
                ids.append(registrar(box,order,preparacao_editorial.solicitar(code,epstate,order,api)))
                if code in order.get("prioridade_preservada",[]): bloqueia_expansao=True
                continue
            ep,ctrl,mf,rows=lote.dados(code)
            if order.get("ate") in {"PACOTE_FINAL","EMPACOTAMENTO","ENTREGA"} and (ctrl/(code+"_CHECKPOINT_AUDIOVISUAL.json")).is_file():
                import etapas_midia
                gate=mat.portao(code,api)
                sig=gate["checkpoint_sha256"]
                if not etapas_midia.obter_decisao(code,sig,data):
                    ids.append(registrar(box,order,gate))
                elif not (ctrl/(code+"_PLANO_CONVERGENCIA_"+sig[:12]+".json")).is_file():
                    req=mat.pendencia(code,"MAPA_CONVERGENCIA","Preparar o mapa verbal por cena para o alinhamento com o MP3.",gate["arquivos"])
                    req["checkpoint_sha256"]=sig
                    ids.append(registrar(box,order,req))
                continue
            approved=[v for v in epstate.get("aprovacoes",[]) if v.get("gate")=="AUDIOVISUAL_APPROVAL"]
            if approved and approved[-1].get("resultado")=="APROVADO":
                # Preservar decisão e sinalizar se algum dos materiais examinados muda mais tarde.
                import etapas_midia
                if not etapas_midia.decisao_vigente(code,data):
                    raise ValueError("O vínculo entre a última decisão e o material atual exige conciliação.")
                continue
            lote.conferir_roteiro(code,eps and {"episodios":eps})
            if all(r["arquivo_candidato"] for r in rows):
                if order.get("ate") not in {"APROVACAO_AUDIOVISUAL","PREVIA","PACOTE_FINAL","EMPACOTAMENTO","ENTREGA"}: continue
                check=ctrl/(code+"_CHECKPOINT_AUDIOVISUAL.json")
                if check.exists():
                    request=mat.portao(code,api)
                    ids.append(registrar(box,order,request))
                else:
                    arquivos=[mat.arq(ep,mf,"manifesto")]
                    indexes=list(ctrl.glob(code+"_INDICE_REVISAO_"+lote.sha(mf)[:12]+".json"))
                    if not indexes:
                        if api.control(data)["pausado"]:
                            continue
                        import revisao_audiovisual
                        indexes = [revisao_audiovisual.preparar(code)]
                    indice = api.read(indexes[0])
                    if indice["manifesto_sha256"] != lote.sha(mf):
                        raise ValueError("Índice de sequência desatualizado.")
                    arquivos.append(mat.arq(ep,indexes[0],"indice_sequencia"))
                    for papel in ("prancha", "audio", "roteiro", "dossie"):
                        arquivo = mat.arq(ep,lote.arquivo(ctrl,indice[papel],ep),papel)
                        if arquivo["sha256"] != indice[papel+"_sha256"]:
                            raise ValueError("Material de sequência modificado: "+papel)
                        arquivos.append(arquivo)
                    req=mat.pendencia(code,"REVISAO_SEQUENCIA","Cobertura completa; examinar continuidade e ressalvas antes de apresentar a Renato.",arquivos)
                    ids.append(registrar(box,order,req))
                continue
            if code in order.get("prioridade_preservada",[]): bloqueia_expansao=True
            catalog=api.read(ctrl/(code+"_PLANOS-DE-RETOMADA.json"),{})
            for row in rows:
                if row.get("arquivo_candidato") or row.get("master"): continue
                num=row["cena"]
                if row["auditoria"]=="AGUARDA_AUDITORIA_INTERNA":
                    status=auditoria.situacao_cena(code,num,api)
                    if status["estado"] in ("REVISAO_EDITORIAL","AVALIADA"):
                        ids.append(registrar(box,order,mat.cena_real(code,num,api)))
                elif catalog.get(num,{}).get("estado_anterior")!=row["estado"]:
                    ids.append(registrar(box,order,detalhes_direcao(code,row)))
        except (ValueError,KeyError,RuntimeError,StopIteration,OSError,subprocess.SubprocessError) as e:
            req=mat.pendencia(code,"BLOQUEIO_OPERACIONAL",str(e)[:600] or "Registro incompleto.",[])
            ids.append(registrar(box,order,req))
    service=api.read(data/"atividade_trabalhador.json",{})
    alert=api.read(data/"continuidade_producao.json",{}).get("alerta")
    failure=service.get("estado") in {"ENVIO_INCERTO","BLOQUEADO","BLOQUEADO_MOTOR","BLOQUEADO_MANIFESTO"}
    if failure or (alert and service.get("estado") not in ("AGUARDA_REVISAO_EDITORIAL","PAUSADO")):
        point=service.get("episodio") or order["episodios"][0]
        req=mat.pendencia(point,"FALHA_OPERACIONAL",(service.get("motivo") or alert or service["estado"])[:600],[],service.get("cena"))
        req["tentativa_motor"]=service.get("prompt_id"); ids.append(registrar(box,order,req))
    if service.get("estado") == "TRABALHO_CONCLUIDO" and service.get("ordem_execucao") == order["id"]:
        if order.get("ate") in {"ENTREGA", "EMPACOTAMENTO", "PACOTE_FINAL", "PREVIA"}:
            import etapas_midia
            if etapas_midia.proxima(data, order)[0] == "TRABALHO_CONCLUIDO":
                for code in order["episodios"]:
                    ep, ctrl, _, _ = lote.dados(code)
                    stage = "PREVIA" if order["ate"] == "PREVIA" else "ENTREGA"
                    cp = ctrl / (code + "_CHECKPOINT_AUDIOVISUAL.json")
                    final = ctrl / (code + "_" + stage + "_" + lote.sha(cp)[:12] + "_RECIBO.json")
                    req = mat.pendencia(code, "AVISO_CONCLUSAO", stage + " conferida no Estúdio.", [mat.arq(ep, final, "recibo")])
                    req["acao_esperada"] = "Informar a conclusão no ChatGPT e confirmar a apresentação com a referência da mensagem."
                    ids.append(registrar(box, order, req))
    return ids

def aplicar_direcao(req,rep,ident,api):
    ep,ctrl,_,rows=lote.dados(req["episodio"]); row=next(r for r in rows if r["cena"]==req["cena"])
    if rep.get("tipo")!="PLANO_DE_CENA" or digest(row)!=req["linha_sha256"]:
        raise ValueError("Plano fora da versão da cena.")
    from direcao_episodio import dossie_retomada
    fonte=dossie_retomada(req["episodio"],req["cena"],raiz=lote.ROOT)
    if not fonte.get("pode_planejar"): raise ValueError("Conciliação do histórico pendente: "+str(fonte.get("impedimento")))
    plan=plano_retrabalho(ep,ctrl,row,req,rep,ident,api)
    return {"estado":"PLANO_VERIFICADO","plano":plan}
def aplicar_sequencia(req,rep,ident,api):
    import revisao_audiovisual as av
    ep,ctrl,mf,rows=lote.dados(req["episodio"])
    antigo=next(a for a in req["arquivos"] if a["papel"]=="manifesto")
    if rep.get("tipo")!="REVISAO_SEQUENCIA" or lote.sha(mf)!=antigo["sha256"] or rep.get("manifesto_sha256")!=antigo["sha256"]:
        raise ValueError("A revisão diverge do manifesto atual.")
    plan=av.preparar(req["episodio"]); index=api.read(plan)
    if rep.get("prancha_sha256")!=index["prancha_sha256"]: raise ValueError("A prancha examinada diverge.")
    if rep.get("resultado")!="APRESENTAR": raise ValueError("A sequência requer revisão das cenas indicadas.")
    cp=av.apresentar(req["episodio"],exigido(rep.get("observacao"),45))
    return {"estado":"AGUARDA_DECISAO_HUMANA","arquivo":str(cp.relative_to(lote.ROOT)),"sha256":lote.sha(cp)}

def resumo_item(row):
    body=row["corpo"]
    return {k:row[k] for k in ("id","versao","estado","marca","erro","criada","tipo_resposta")}|{k:body.get(k) for k in ("ordem","escopo","episodio","cena","tentativa","etapa","responsavel","motivo","tentado","acao_esperada")}
def resumo(data=DATA):
    path=data/"intercambio_v1.sqlite3"
    if not path.exists(): return {"estado":"SEM_CAIXA_INICIALIZADA","pendentes":[],"quantidade":0}
    box=Caixa(data); rows=box.abertas(); canais=box.canais()
    counts={}
    for r in rows: counts[r["estado"]]=counts.get(r["estado"],0)+1
    with box.transacao() as db:
        recentes=[dict(r) for r in db.execute("SELECT id,versao,estado,marca,recibo,erro FROM demanda WHERE recibo IS NOT NULL OR estado='FALHA_OPERACIONAL' ORDER BY alterada DESC LIMIT 30")]
    for r in recentes:
        if r["recibo"]:
            recibo=json.loads(r["recibo"])
            r["recibo"]={k:recibo[k] for k in ("estado","sha256","resultado","registro_canonico","arquivo") if k in recibo}
    ultima_leitura=max(canais.get(k,{}).get("quando",0) for k in ("consumidor","sondagem"))
    ponte=api.read(data/"ponte_operacao_local.json",{})
    return {"estado":"LEITURA_CONFIRMADA" if ultima_leitura>time.time()-4200 else "AGUARDA_SINAL_DO_CHATGPT",
            "ultima_leitura_epoch":ultima_leitura or None,"desafio_canal":box.desafio_canal(),
            "avisos_editoriais_ponte":ponte.get("avisos_editoriais"),"ultimo_ok_ponte":ponte.get("ultimo_ok"),
            "quantidade":len(rows),"contagens":counts,"pendentes":[resumo_item(r) for r in rows],
            "recibos":recentes,"canais":canais,"materiais":DIRETORIO_URL}

def atender(packet,data=DATA,box=None):
    box=box or Caixa(data)
    if packet.get("acao")=="SINAL_CANAL":
        origem=exigido(packet.get("origem"),3,200)
        box.sinal_consumidor(packet.get("desafio"),origem)
        return {"estado":"LEITURA_DA_CAIXA_CONFIRMADA","desafio":packet["desafio"]}
    ident=str(UUID(packet["id"])); sig=packet["versao"]; action=packet["acao"]
    if not re.fullmatch(r"[a-f0-9]{64}",sig): raise ValueError("Assinatura da demanda inválida.")
    if action in ("RECEBIDO","APRESENTADO"):
        prova=exigido(packet.get("prova"),3,400)
        repetida=any(e["tipo"]==action and json.loads(e["dados"]).get("prova")==prova for e in box.eventos(ident))
        pedido=box.obter(ident)["corpo"]
        if not repetida:
            box.vigente(pedido)
        if not repetida and not diagnostico_ponte.eh_servico(pedido) and not (ISOLADO and pedido.get("escopo")=="FIXTURE"):
            pausa_episodio=api.canonical(data).get("episodios",{}).get(pedido["episodio"],{}).get("pausado")
            if api.control(data)["pausado"] or pausa_episodio:
                raise ValueError("O operador pausou a apresentação de demandas deste episódio.")
        r=box.marcar(ident,sig,action,prova,packet.get("apresentacao"))
        if not repetida:
            box.canal("consumidor",{"ultimo_id":ident,"confirmacao":action,"origem":packet.get("origem","ChatGPT")})
    elif action=="RESPONDER":
        item=box.obter(ident)
        if diagnostico_ponte.eh_servico(item["corpo"]) and item["resposta"] is None:
            diagnostico_ponte.conferir(item["corpo"],packet["resposta"],data,api)
        try:
            r=box.responder(ident,sig,packet["resposta"])
        except ValueError as erro:
            box.recusar_resposta(ident,sig,packet["resposta"],erro)
            raise
    elif action=="RENOVAR":
        r=box.renovar(ident,sig,packet["expira_em"])
        ident=r["id"]
    elif action=="REPROCESSAR": r=box.reprocessar(ident,sig)
    elif action=="CONSULTAR": r=box.obter(ident)
    else: raise ValueError("Ação não reconhecida.")
    return {"id":ident,"versao":r["versao"],"estado":r["estado"],"marca":r["marca"],"recibo":r["recibo"],"erro":r["erro"]}

def assinatura_materiais(req,assets,desktop):
    def stat(path):
        try:
            s=path.stat()
            return [s.st_ino,s.st_size,s.st_mtime_ns]
        except OSError:
            return None
    entradas=[]
    for part in req.get("arquivos",[]):
        try:
            ep=lote.episodio(req["episodio"])
            base=lote.ROOT if part.get("base")=="roteiro_registrado" else ep
            origem=(base/part["caminho"]).resolve()
            entradas.append(stat(origem) if origem.is_relative_to(base.resolve()) else None)
            if not desktop:
                entradas.append(stat(assets/(part["sha256"][:16]+"_"+origem.name)))
        except (ValueError,OSError):
            entradas.append(None)
    return digest(entradas)

def sem_redirecao(path):
    if path.absolute()!=path.resolve(): raise ValueError("Destino do espelho redirecionado: "+path.name)
    return path

def limpar_espelho(assets,proprios,ativos):
    pendentes=[]
    for nome,assinatura in list(proprios.items()):
        if nome in ativos: continue
        try:
            if Path(nome).name!=nome or not nome.startswith(assinatura[:16]+"_"): raise ValueError("Nome sem vínculo.")
            alvo=sem_redirecao(assets/nome)
            guarda=sem_redirecao(assets/".retirada-exempla"/(nome+".tmp"))
            if alvo.exists():
                if lote.sha(alvo)!=assinatura or guarda.exists():
                    pendentes.append({"arquivo":nome,"motivo":"EDICAO_CONCORRENTE"});continue
                guarda.parent.mkdir(exist_ok=True); alvo.rename(guarda)
            if guarda.exists():
                if lote.sha(guarda)!=assinatura:
                    if not alvo.exists(): guarda.rename(alvo)
                    pendentes.append({"arquivo":nome,"motivo":"EDICAO_CONCORRENTE"});continue
                guarda.unlink()
            if alvo.exists() or guarda.exists(): pendentes.append({"arquivo":nome,"motivo":"RESIDUO_SINCRONIZACAO"})
            else: del proprios[nome]
        except (OSError,ValueError) as erro:
            pendentes.append({"arquivo":nome,"motivo":"RETIRADA_PENDENTE","erro":str(erro)[:200]})
    return pendentes

def preparar_materiais(req,assets,desktop,registrar_copia=None):
    res=[]
    for part in req.get("arquivos",[]):
        source=mat.localizar_material(req,part)
        if desktop:
            nome=source.relative_to(lote.ROOT).as_posix()
        else:
            nome=part["sha256"][:16]+"_"+source.name
            dest=sem_redirecao(assets/nome)
            if not dest.is_file():
                if registrar_copia: registrar_copia(nome,part["sha256"])
                lote.nova_copia(source,dest,part["sha256"])
            elif not lote.conferir_assinatura(dest,part["sha256"]):
                raise ValueError("Cópia privada divergente: "+nome)
        res.append({"papel":part["papel"],"arquivo":nome,"sha256":part["sha256"]})
    return res

def sincronizar(data,folder,box,*,desktop=False):
    # O Desktop abre os originais dentro do projeto. O Drive recebe cópias verificadas.
    if not folder.is_dir(): raise OSError("Pasta privada de intercâmbio indisponível.")
    sem_redirecao(folder)
    for nome in ("Materiais","Respostas","Recibos"): sem_redirecao(folder/nome)
    cadastro=data/("copias_espelho_"+digest(str(folder.resolve()))[:16]+".json")
    proprios=api.read(cadastro,{}) if not desktop else {}
    ativos=set()
    def registrar_copia(nome,assinatura):
        if proprios.get(nome)!=assinatura:
            proprios[nome]=assinatura;api.write(cadastro,proprios)
    inbox=folder/"Respostas"; assets=folder/"Materiais"; receipts=folder/"Recibos"
    for d in (inbox,assets,receipts): d.mkdir(exist_ok=True)
    entradas_pendentes=[]
    for packet in sorted(inbox.glob("*.json")):
        key=hashlib.sha256(packet.name.encode()).hexdigest()[:16]
        anterior={}; contexto=""; chave_erro=key+"_leitura"
        try:
            info=packet.stat()
            chave_erro=key+"_"+digest([info.st_size,info.st_mtime_ns])[:16]
            if info.st_size>65536:
                raise ValueError("Pacote acima de 64 KiB.")
            raw=packet.read_bytes()
            chave_erro=key+"_"+hashlib.sha256(raw).hexdigest()[:16]
            erro=receipts/(chave_erro+"_ERRO.json")
            anterior=api.read(erro,{})
            if not raw: raise ValueError("O conteúdo do arquivo ainda não foi recebido.")
            command=json.loads(raw.decode("utf-8-sig"))
            if not isinstance(command,dict): raise ValueError("Resposta precisa ser um objeto JSON.")
            target=receipts/(key+"_"+digest(command)[:16]+".json")
            if target.is_file(): continue
            if command.get("id"):
                try:
                    item=box.obter(command["id"]); contexto=item["marca"]+" "+item["estado"]
                except ValueError: contexto="DEMANDA_AUSENTE"
            if (anterior.get("contexto")==contexto and (anterior.get("tentativas",0)>=3
                or anterior.get("proxima",0)>time.time())):
                entradas_pendentes.append({"arquivo":packet.name,"erro":anterior["erro"],"tentativas":anterior["tentativas"]})
                continue
            result=atender(command,data,box)
            antigas=sorted(p.name for p in receipts.glob(key+"_*_ERRO.json"))
            if antigas: result={**result,"falhas_anteriores_conciliadas":antigas}
            publicar(target,result)
        except (ValueError,KeyError,TypeError,OSError) as e:
            erro=receipts/(chave_erro+"_ERRO.json")
            anterior=api.read(erro,{})
            n=anterior.get("tentativas",0) if anterior.get("contexto")==contexto else 0
            if n<3 and (n==0 or anterior.get("proxima",0)<=time.time()):
                n+=1
                publicar(erro,{"arquivo":packet.name,"erro":str(e)[:400],"tentativas":n,
                               "contexto":contexto,"proxima":time.time()+[5,20,60][n-1]})
            entradas_pendentes.append({"arquivo":packet.name,"erro":str(e)[:400],"tentativas":n})
    controle = api.control(data)
    paused = controle["pausado"]
    episodios = api.canonical(data).get("episodios",{})
    ordem = api.read(data/"ordem_audiovisual.json",{})
    canal="desktop" if desktop else "saida"
    falhas=box.falhas_materiais(canal)
    rows=box.abertas(); published=[]; bloqueios=[]; human=False; suspensas=0
    for row in rows:
        req=row["corpo"]
        try:
            box.vigente(req)
        except ValueError as erro:
            bloqueios.append({**resumo_item(row), "erro":str(erro),"acao":"RENOVAR"})
            arquivo = folder / ("demanda_"+row["id"]+".json")
            if arquivo.is_file():
                publicar_consulta(arquivo,{"id":row["id"],"versao":row["versao"],"estado":"EXPIRADA","materiais":[]},desktop)
            continue
        episodio_pausado=episodios.get(req.get("episodio"),{}).get("pausado")
        if (paused or episodio_pausado) and not diagnostico_ponte.eh_servico(req) and not (ISOLADO and req.get("escopo") == "FIXTURE"):
            suspensas+=1
            continue
        if req["responsavel"]=="RENATO" and human: continue
        ident=row["id"]
        falha=falhas.get(ident)
        if falha and falha["assinatura"]!=assinatura_materiais(req,assets,desktop):
            box.recuperar_materiais(canal,ident)
            falha=None
        if falha and (falha["tentativas"]>=3 or falha["proxima"]>time.time()):
            bloqueios.append({**resumo_item(row),"erro":falha["erro"],"tentativas":falha["tentativas"]})
            continue
        try:
            partes=preparar_materiais(req,assets,desktop,registrar_copia)
            doc={"id":ident,"versao":row["versao"],"estado":row["estado"],"marca":row["marca"],"demanda":req,"materiais":partes}
            publicar_consulta(folder/("demanda_"+ident+".json"),doc,desktop)
        except (ValueError,OSError) as e:
            n=falha["tentativas"]+1 if falha else 1
            box.material_falhou(canal,ident,assinatura_materiais(req,assets,desktop),n,str(e))
            bloqueios.append({**resumo_item(row),"erro":str(e)[:400],"tentativas":n})
            continue
        if falha: box.recuperar_materiais(canal,ident)
        if req["responsavel"]=="RENATO": human=True
        published.append(resumo_item(box.obter(row["id"])))
    if not desktop:
        for row in rows:
            try: box.vigente(row["corpo"])
            except ValueError: continue
            for parte in row["corpo"].get("arquivos",[]):
                ativos.add(parte["sha256"][:16]+"_"+Path(parte["caminho"]).name)
    pendentes=limpar_espelho(assets,proprios,ativos) if not desktop else []
    if not desktop and proprios!=api.read(cadastro,{}): api.write(cadastro,proprios)
    with box.transacao() as db:
        done=db.execute("SELECT id,versao,estado,marca,recibo,erro FROM demanda WHERE recibo IS NOT NULL OR estado='FALHA_OPERACIONAL' ORDER BY alterada DESC LIMIT 50").fetchall()
    for r in done:
        obj=dict(r); obj["recibo"]=json.loads(obj["recibo"]) if obj["recibo"] else None
        publicar_consulta(receipts/(obj["id"]+".json"),obj,desktop)
    # Uma janela curta permite ao consumidor distinguir um arquivo antigo de uma fila viva.
    # Agrupar o sinal em intervalos evita criar uma revisão do Drive a cada consulta do painel.
    amostra = int(time.time()) // 30 * 30
    publicar_consulta(folder/"fila.json",{"versao":"1.0","pausado":paused,"revisao_operador":controle["revisao"],
             "ordem":ordem.get("id"),"emitida_epoch":amostra,"valida_ate_epoch":amostra+90,
             "pendencias_suspensas":suspensas,"ambiente":"ISOLADO" if ISOLADO else "OPERACIONAL","desafio_canal":box.desafio_canal(),
             "pendencias":published,"materiais_indisponiveis":bloqueios,"respostas_pendentes":entradas_pendentes,"limpeza_pendente":pendentes,
             "recibos":"Recibos","respostas":"Respostas","materiais":"Materiais"},desktop)
    valor={"estado":"DISPONIVEL_PARA_CONSULTA" if desktop else "SINCRONIZACAO_LOCAL","quantidade":len(published)}
    if bloqueios:
        valor.update(estado="COMUNICACAO_PENDENTE",materiais_indisponiveis=bloqueios,
                     erro=f"{len(bloqueios)} demanda(s) com arquivos indisponíveis")
    if entradas_pendentes:
        valor.update(estado="COMUNICACAO_PENDENTE",respostas_pendentes=entradas_pendentes,
                     erro=f"{len(entradas_pendentes)} resposta(s) aguardando conciliação")
    box.canal(canal,valor)

def publicar(path,value):
    sem_redirecao(path)
    if not path.exists() or api.read(path)!=value: api.write(path,value)

def publicar_consulta(path,value,desktop):
    publicar(path,value)
    if not desktop:
        # O leitor do Drive oferece texto simples mesmo quando omite a prévia de application/json.
        publicar(path.with_suffix(".txt"),value)

def assinatura_recurso(folder):
    try:
        return [folder.stat().st_mtime_ns, (folder / "Respostas").stat().st_mtime_ns]
    except OSError:
        return None

def ciclo(data=DATA,pasta=PASTA_DRIVE):
    box=Caixa(data)
    # Reconcilia primeiro as respostas recebidas antes de recalcular as demandas da cena.
    for item in box.abertas():
        if item["estado"]=="RESPOSTA_AGUARDANDO_APLICACAO" and time.time()>=item["proxima"]:
            aplicar(data,api,box,item)
    coletar(data,box)
    local = data / PASTA
    local.mkdir(exist_ok=True)
    try:
        sincronizar(data,local,box,desktop=True)
    except (OSError,ValueError,RuntimeError) as e:
        box.canal("desktop",{"estado":"COMUNICACAO_PENDENTE","erro":str(e)[:350]})
    rows=box.abertas()
    for item in rows:
        if item["estado"]=="RESPOSTA_AGUARDANDO_APLICACAO" and time.time()>=item["proxima"]: aplicar(data,api,box,item)
    state=box.canais().get("saida",{})
    destination = pasta / PASTA
    if state.get("repetir_depois",0)>time.time(): return
    if state.get("tentativas", 0) >= 5 and state.get("assinatura_recurso") == assinatura_recurso(destination):
        return
    try:
        sincronizar(data,destination,box)
    except (OSError,ValueError,RuntimeError) as e:
        failures=min(5,int(state.get("tentativas",0))+1)
        box.canal("saida",{"estado":"COMUNICACAO_PENDENTE","erro":str(e)[:350],"tentativas":failures,
                           "assinatura_recurso":assinatura_recurso(destination), "repetir_depois":time.time()+[15,30,60,120,900][failures-1]})

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("acao",choices=("listar","obter","historico","receber","aplicar","coletar","rever-canal","ciclo"))
    parser.add_argument("id",nargs="?")
    opts=parser.parse_args()
    box=Caixa(DATA)
    if opts.acao=="listar": value=resumo()
    elif opts.acao=="obter": value=box.obter(opts.id)
    elif opts.acao=="historico": value=box.eventos(opts.id)
    elif opts.acao=="receber": value=atender(json.load(sys.stdin))
    elif opts.acao=="aplicar": value=aplicar(DATA,api,box,box.obter(opts.id))
    elif opts.acao=="coletar": value=coletar()
    elif opts.acao=="rever-canal":
        for canal in ("saida","desktop"): box.recuperar_materiais(canal)
        box.canal("saida", {"estado":"RECONEXAO_SOLICITADA", "tentativas":0})
        ciclo(); value=resumo()
    else: ciclo(); value=resumo()
    print(json.dumps(value,ensure_ascii=False))
if __name__=="__main__": main()

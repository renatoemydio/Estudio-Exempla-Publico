"""Pesquisa, direção, roteiro e decupagem para episódios expressamente incluídos em uma ordem."""
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit

import lote_audiovisual as lote
import materiais_conferencia as mat

BANCOS={"fabulas modernas originais":"05","fabulas classicas adaptaveis":"06","matrizes literarias classicas":"07",
        "narrativas catolicas":"08","outras matrizes narrativas":"09"}
CRITERIOS=("causalidade","referencias","transicoes","visualizacao","oralidade","fidelidade")
CAMPOS_VISUAIS=("familia_pictorica","personagem","figurino","ambiente","objetos")

def contrato(req):
    from ambiente_execucao import ISOLADO, PERFIL
    if ISOLADO and not PERFIL: return req
    req["protocolo_editorial"]=2
    if req["etapa"]=="PESQUISA_E_DIRECAO":
        req["campos"]={"bancos":BANCOS,"ficha":["matriz","conflito","acao","consequencia","experiencia","risco"],
            "catolica":{"nucleo":["ESCRITURA","SANTOS_E_BEATOS","TRADICAO_DEVOCIONAL"],"campos":["contexto","estatuto","variantes"],
                        "fontes":"Uma fonte principal verificada (principal=true, acesso=VERIFICADA)."},
            "diligencia":"Para fonte essencial indisponível ou controvérsia, indicar impedimento e justificativa."}
    elif req["etapa"]=="REDACAO_ROTEIRO":
        req["campos"]={"auditorias":"ADVERSARIAL e RECONFERENCIA sobre o SHA-256 UTF-8 de texto.strip(), sem quebra final.",
                       "criterios":list(CRITERIOS),"pendencias":"Lista de dúvidas ou defeitos por passagem.",
                       "revisoes":"Até três revisões, cada uma com texto e parecer. Dúvida persistente abre diligência."}
    elif req["etapa"]=="DOSSIE_E_LOTES":
        req["campos"]={"cena":"Número sequencial a partir de 1.","direcao_visual":list(CAMPOS_VISUAIS),
                       "referencias":"Lista de estudos para a cena. Cada item identifica a cena destinatária e a descrição."}
    return req

def diligencia(data,req,rep,ident,api,motivos):
    code=req["episodio"]
    p=lote.episodio(code)/"99_Work/01_Controle"/(code+"_Diligencia_"+ident+".json")
    documento(p,json.dumps({"etapa":req["etapa"],"motivos":motivos,"versao_examinada":rep},ensure_ascii=False,indent=2))
    return registrar_artefato(data,code,p,"DILIGENCIA_EDITORIAL",api)

def texto(valor, minimo, maximo=50000):
    if not isinstance(valor,str) or not minimo<=len(valor.strip())<=maximo:
        raise ValueError("Conteúdo editorial ausente ou fora dos limites.")
    return valor.strip()

def palavras(s):
    return re.findall(r"\w+",s.casefold(),re.UNICODE)

def linha_editorial(valor):
    return " ".join("".join(c for c in unicodedata.normalize("NFD",valor.casefold())
                             if not unicodedata.combining(c)).split())

def documento(path, conteudo):
    dados=conteudo.encode("utf-8")
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        if path.read_bytes()!=dados: raise ValueError("Arquivo anterior divergente: "+path.name)
        return
    from tempfile import NamedTemporaryFile
    import os
    with NamedTemporaryFile(dir=path.parent,prefix=path.stem+".",suffix=".tmp",delete=False) as f:
        temp=Path(f.name)
        try:
            f.write(dados); f.flush(); os.fsync(f.fileno())
        except BaseException:
            f.close();temp.unlink(missing_ok=True);raise
    try:
        try: os.rename(temp,path)
        except FileExistsError:
            if path.read_bytes()!=dados: raise ValueError("Gravação concorrente divergente.")
    finally: temp.unlink(missing_ok=True)

def artefato(code,state,tipo):
    ep=lote.episodio(code)
    entrada=next((x for x in reversed(state.get("artefatos",[])) if x.get("tipo")==tipo),None)
    if not entrada: return None
    p=lote.arquivo(lote.ROOT,entrada["caminho_relativo"],ep)
    if lote.sha(p)!=entrada["checksum"]: raise ValueError("A versão registrada de "+tipo+" diverge do disco.")
    return mat.arq(ep,p,tipo.lower())

def solicitar(code,state,order,api):
    scripts=[v for v in state.get("aprovacoes",[]) if v.get("gate")=="SCRIPT_APPROVAL"]
    aprovada=bool(scripts and scripts[-1].get("resultado")=="APROVADO")
    if aprovada:
        roteiro=lote.conferir_roteiro(code,{"episodios":{code:state}})
        req=mat.pendencia(code,"DOSSIE_E_LOTES","O roteiro aprovado permite preparar a decupagem.",[mat.arq(lote.episodio(code),roteiro,"roteiro_aprovado")])
        req["acao_esperada"]="Entregar tipo DOSSIE_E_LOTES, dossie integral, duracao_prevista_segundos, justificativa_quantidade e cenas. Cada cena traz trecho, inicio, fim, acao, funcao, prompt, continuidade e lote. Para permanência acima de cinco segundos, justificar excecao."
        return contrato(req)
    anteriores=[v for v in state.get("artefatos",[]) if v.get("tipo")=="ROTEIRO_CANDIDATO"]
    recusado=bool(anteriores and scripts and scripts[-1].get("resultado") in {"REPROVADO","REJEITADO"} and anteriores[-1].get("checksum") in (scripts[-1].get("comentario") or ""))
    if anteriores and not recusado: return mat.portao_roteiro(code,state)
    direcao=artefato(code,state,"DIRECAO_NARRATIVA")
    if direcao:
        itens=[direcao]
        if recusado: itens.append(artefato(code,state,"ROTEIRO_CANDIDATO"))
        req=mat.pendencia(code,"REDACAO_ROTEIRO","O episódio precisa de um roteiro narrado para a decisão humana.",itens)
        req.update(acao_esperada="Entregar tipo REDACAO_ROTEIRO, texto integral pronunciável e auditorias documentando redação, revisão e conferência causal. Até três revisões. Incluir dúvida essencial em diligência antes de submeter.",
                   decisao_anterior=scripts[-1] if recusado else None)
    else:
        itens=[v for t in ("PAUTA","PESQUISA","FONTES") if (v:=artefato(code,state,t))]
        req=mat.pendencia(code,"PESQUISA_E_DIRECAO","A ordem requer direção documentada antes da redação.",itens)
        req.update(acao_esperada="Pesquisar fontes externas previamente em narrativas católicas. Entregar tipo PESQUISA_E_DIRECAO, linha_editorial, sintese, conflito e fontes com url, titulo e fato documentado.",
                   linha_de_origem=state.get("linha_editorial") or order.get("linha_editorial"))
    anterior=artefato(code,state,"DILIGENCIA_EDITORIAL")
    if anterior: req["arquivos"].append(anterior)
    req["titulo"]=state.get("titulo",code)
    return contrato(req)

def registrar_artefato(data,code,p,tipo,api):
    from aplicacao_respostas import chamar_nucleo
    item={"tipo":tipo,"caminho_relativo":str(p.relative_to(lote.ROOT)),"checksum":lote.sha(p),"status":"CANDIDATO"}
    def existe():
        return [a for a in api.canonical(data)["episodios"][code].get("artefatos",[]) if all(a.get(k)==v for k,v in item.items())]
    if not existe(): chamar_nucleo(data,"exempla_registrar_artefato",{"episodio":code,**item})
    if len(existe())!=1: raise ValueError("Registro editorial não foi confirmado.")
    return item

def gravar_roteiro(data,req,rep,ident,api):
    code=req["episodio"]; ep=lote.episodio(code)
    pasta=ep/"99_Work/01_Controle"
    if req["etapa"]=="PESQUISA_E_DIRECAO":
        linha=texto(rep.get("linha_editorial"),5,100)
        origem=req.get("linha_de_origem")
        linha_normal=linha_editorial(linha)
        if origem and linha_editorial(origem)!=linha_normal: raise ValueError("A linha editorial diverge da ordem.")
        sintese=texto(rep.get("sintese"),35); conflito=texto(rep.get("conflito"),15)
        fontes=rep.get("fontes",[])
        catolica=any(termo in linha_normal for termo in ("catolic","sagrada escritura","santos e beatos","tradicao devocional","revelacoes privadas","aparicoes marianas"))
        ficha={}
        if req.get("protocolo_editorial")==2:
            if rep.get("banco")!=BANCOS.get(linha_normal) or linha_normal not in BANCOS:
                raise ValueError("O banco de ideias não corresponde à linha editorial.")
            ficha={k:texto(rep.get(k),5) for k in ("matriz","acao","consequencia","experiencia","risco")}
            ficha["banco"]=rep["banco"]
            if rep.get("impedimento"):
                return diligencia(data,req,rep,ident,api,[texto(rep["impedimento"],3),texto(rep.get("justificativa"),15)])
            if catolica:
                if rep.get("nucleo") not in ("ESCRITURA","SANTOS_E_BEATOS","TRADICAO_DEVOCIONAL"):
                    raise ValueError("Núcleo da pesquisa católica ausente.")
                ficha.update({k:texto(rep.get(k),5) for k in ("nucleo","contexto","estatuto","variantes")})
                if not isinstance(fontes,list) or sum(1 for f in fontes if isinstance(f,dict) and f.get("principal") is True and f.get("acesso")=="VERIFICADA")!=1:
                    raise ValueError("Indique a fonte principal verificada ou registre a diligência.")
        if not isinstance(fontes,list) or len(fontes)>30 or (catolica and not fontes):
            raise ValueError("A linha editorial exige pesquisa documentada.")
        for f in fontes:
            url=urlsplit(texto(f.get("url"),8,2500))
            if url.scheme not in ("https","http") or not url.hostname: raise ValueError("Fonte sem endereço verificável.")
            texto(f.get("titulo"),3,500); texto(f.get("fato"),15,4000)
        p=pasta/(code+"_Direcao_"+ident+".json")
        documento(p,json.dumps({"linha_editorial":linha,"sintese":sintese,"conflito":conflito,"fontes":fontes,**ficha},ensure_ascii=False,indent=2)+"\n")
        return registrar_artefato(data,code,p,"DIRECAO_NARRATIVA",api)
    narrado=texto(rep.get("texto"),20,20000)
    if re.search(r"(?m)^\s*(?:#{1,6} |\[|[-*] )",narrado):
        raise ValueError("Rubricas ou marcação no texto pronunciável.")
    if req.get("decisao_anterior") and any(lote.sha(mat.localizar_material(req,f))==hashlib.sha256((narrado+"\n").encode()).hexdigest() for f in req["arquivos"] if f["papel"]=="roteiro_candidato"):
        raise ValueError("A versão rejeitada precisa incorporar a revisão.")
    auditorias=rep.get("auditorias",[])
    revisoes=rep.get("revisoes",[])
    if req.get("protocolo_editorial")==2:
        if not isinstance(revisoes,list) or len(revisoes)>3: raise ValueError("Limite de três revisões completas.")
        for r in revisoes:
            texto(r.get("texto"),20,20000);texto(r.get("parecer"),15,4000)
        if not isinstance(auditorias,list) or [a.get("passagem") for a in auditorias]!=["ADVERSARIAL","RECONFERENCIA"]:
            raise ValueError("A versão final exige auditoria adversarial e reconferência.")
        for a in auditorias:
            if a.get("texto_sha256")!=hashlib.sha256(narrado.encode()).hexdigest():
                raise ValueError("O parecer é de outra versão do roteiro.")
            for k in CRITERIOS: texto(a.get("criterios",{}).get(k),12,4000)
            if not isinstance(a.get("pendencias"),list): raise ValueError("Situação da auditoria ausente.")
            for falha in a["pendencias"]: texto(falha,4,4000)
        if auditorias[-1]["pendencias"]: return diligencia(data,req,rep,ident,api,auditorias[-1]["pendencias"])
    else:
        if not isinstance(auditorias,list) or not 1<=len(auditorias)<=3: raise ValueError("Documente a revisão causal do roteiro.")
        for a in auditorias: texto(a,20,4000)
    documento(pasta/(code+"_Revisoes_do_roteiro_"+ident+".json"),json.dumps({"revisoes":revisoes,"auditorias":auditorias},ensure_ascii=False,indent=2))
    p=pasta/(code+"_Roteiro_CANDIDATO_"+ident+".txt")
    documento(p,narrado+"\n")
    return registrar_artefato(data,code,p,"ROTEIRO_CANDIDATO",api)

def gravar_dossie(req,rep,api):
    code=req["episodio"]; ep=lote.episodio(code); ctrl=ep/"99_Work/01_Controle"
    roteiro=mat.localizar_material(req,req["arquivos"][0]).read_text("utf-8-sig").strip()
    dossie=texto(rep.get("dossie"),40)
    if roteiro not in dossie: raise ValueError("O dossiê deve conter o roteiro aprovado integral.")
    cenas=rep.get("cenas"); dur=rep.get("duracao_prevista_segundos")
    if not isinstance(cenas,list) or not 1<=len(cenas)<=75 or type(dur) not in (int,float) or not 0<dur<=180:
        raise ValueError("Duração ou número de cenas fora dos limites.")
    justificativa=texto(rep.get("justificativa_quantidade"),20)
    prev=0; lote_anterior=1; narracao=[]; ordem=[]; mapa=[]; prompts=[]
    for i,c in enumerate(cenas,1):
        direcao=""
        if req.get("protocolo_editorial")==2 or "cena" in c:
            if type(c.get("cena")) is not int or c["cena"]!=i: raise ValueError("Número da cena diverge da sequência.")
        if req.get("protocolo_editorial")==2:
            direcao="\n\n"+"\n".join(k.replace("_"," ")+": "+texto(c.get(k),3,500) for k in CAMPOS_VISUAIS)
            refs=c.get("referencias")
            if not isinstance(refs,list): raise ValueError("Indique as referências pertinentes ou uma lista vazia.")
            for ref in refs:
                if ref.get("cena")!=i: raise ValueError("Referência visual destinada a outra cena.")
                direcao+="\nReferência: "+texto(ref.get("descricao"),5,500)
        for campo in ("trecho","acao","funcao","continuidade","prompt"):
            texto(c.get(campo),20 if campo=="prompt" else 1,5000)
        if type(c.get("inicio")) not in (int,float) or type(c.get("fim")) not in (int,float) or c["inicio"]!=prev or not prev<c["fim"]<=dur:
            raise ValueError("Tempos previstos precisam ser contíguos.")
        if type(c.get("lote")) is not int or c["lote"] not in (lote_anterior,lote_anterior+1) or (i==1 and c["lote"]!=1):
            raise ValueError("Numeração dos lotes descontínua.")
        if c["fim"]-prev>5: texto(c.get("excecao"),12)
        if re.search(r"\b(?:contact sheet|storyboard|infographic|mockup|readme)\b",c["prompt"],re.I):
            raise ValueError("O prompt deve conter apenas a imagem individual da cena.")
        narracao.append(c["trecho"]); prev=c["fim"]
        if i==1 or c["lote"]!=lote_anterior: ordem.append("## Lote "+str(c["lote"]))
        lote_anterior=c["lote"]
        ordem.append(f"### Cena {i:02} — {c['acao']}\n\n{c['prompt']}{direcao}")
        prompts.append(f"### {i:02} — {c['acao']}\n\n{c['prompt']}{direcao}")
        valores=(f"{i:02}",c["trecho"],f"{c['inicio']:g}–{c['fim']:g}",c["acao"],c["funcao"],c["prompt"],c["continuidade"],c.get("excecao",""))
        mapa.append("| "+" | ".join(str(v).replace("|","\\|").replace("\n"," ") for v in valores)+" |")
    if prev!=dur or palavras(" ".join(narracao))!=palavras(roteiro): raise ValueError("Decupagem não cobre o roteiro integral.")
    calculo=f"Referência inicial de {math.ceil(dur/3.5)} a {math.ceil(dur/2)} imagens para {dur:g} s. Decupagem com {len(cenas)} cenas. {justificativa}"
    tab="| Cena | Trecho | Tempo previsto, s | Ação | Função | Prompt | Continuidade | Exceção |\n|---|---|---|---|---|---|---|---|\n"+"\n".join(mapa)
    docs=ep/"01_Dossie de Producao"
    previstos={docs/(code+"_Dossie-de-Producao_CANDIDATO.md"):dossie+"\n\n"+calculo+"\n\n## Mapa de montagem\n\n"+tab+"\n",
               docs/(code+"_Ordem-de-Geracao-Visual_CANDIDATA.md"):"\n\n".join(ordem)+"\n",
               docs/(code+"_Rascunhos-de-Prompts-Visuais.md"):"\n\n".join(prompts)+"\n"}
    saida=io.StringIO(newline="")
    gravador=csv.writer(saida,delimiter=";",lineterminator="\n")
    gravador.writerow(["cena","estado","arquivo_bruto","arquivo_candidato","auditoria","master","observacao"])
    for i in range(1,len(cenas)+1): gravador.writerow([f"{i:02}","PLANEJADA","","","","",""])
    previstos[ctrl/(code+"_MANIFESTO-DE-CENAS.csv")]=saida.getvalue()
    for path,s in previstos.items():
        if path.exists() and path.read_bytes()!=s.encode(): raise ValueError("Conciliar material prévio: "+path.name)
    for sub in ("Brutas","Candidatas"): (ep/"99_Work/02_Visual"/sub).mkdir(exist_ok=True,parents=True)
    historico=ctrl/(code+"_REGISTRO-DE-TENTATIVAS.md")
    if not historico.exists(): documento(historico,"# Registro de tentativas de "+code+"\n")
    for path,s in previstos.items(): documento(path,s)
    return {"cenas":len(cenas),"lotes":lote_anterior,"arquivos":{p.name:lote.sha(p) for p in previstos}}

def aplicar(data,req,rep,ident,api):
    if rep.get("tipo")!=req["etapa"]: raise ValueError("Resposta editorial de outra etapa.")
    for f in req.get("arquivos",[]):
        if lote.sha(mat.localizar_material(req,f))!=f["sha256"]: raise ValueError("Insumo editorial alterado.")
    r=gravar_dossie(req,rep,api) if req["etapa"]=="DOSSIE_E_LOTES" else gravar_roteiro(data,req,rep,ident,api)
    estado="DILIGENCIA_EDITORIAL" if r.get("tipo")=="DILIGENCIA_EDITORIAL" else "PREPARACAO_VERIFICADA"
    return {"estado":estado,"etapa":req["etapa"],"resultado_editorial":r,"aprovacao_humana":False}

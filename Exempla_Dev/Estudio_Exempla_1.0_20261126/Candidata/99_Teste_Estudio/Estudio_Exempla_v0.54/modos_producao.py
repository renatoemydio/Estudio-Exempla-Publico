"""Percursos editoriais por episódio e ordem. As decisões passam pela caixa oficial."""
from pathlib import Path
import re
import os
import tempfile
from uuid import UUID
from caixa_producao import Caixa, digest
import controle_operador as api
import lote_audiovisual as lote

PORTOES = {"ASSISTIDO": ("DIRECAO","ROTEIRO","DOSSIE","PRANCHA"),
           "DIRETO": ("PRANCHA",), "SEMIAUTONOMO": ("ROTEIRO","PRANCHA")}
ETAPAS = ("DIRECAO","ROTEIRO","DOSSIE","LOTES","PRANCHA")
PAPEIS = (*ETAPAS, "AUDIO")
DEPENDENCIAS = {"DIRECAO":(), "ROTEIRO":("DIRECAO",), "DOSSIE":("ROTEIRO","DIRECAO"),
                "LOTES":("DOSSIE",), "PRANCHA":("ROTEIRO","DOSSIE","LOTES"), "AUDIO":("ROTEIRO",)}


def arquivo(data, ordem, code):
    return data / "modos" / (digest([ordem, code])+".json")


def obter(data, ordem, code):
    p = arquivo(data, ordem, code)
    return api.read(p, {}) if p.is_file() else {}


def escopo(state, etapa):
    roles = [*DEPENDENCIAS[etapa], etapa]
    if etapa == "PRANCHA" and state["ordem"]["escutar"]:
        roles.append("AUDIO")
    return {k:state["insumos"][k] for k in roles if k in state["insumos"]}


def verificar_insumos(code, materiais):
    ep = lote.episodio(code)
    for row in materiais.values():
        for doc in [row]+[row[k] for k in ("auditoria","original") if row.get(k)]:
            if lote.sha(lote.arquivo(ep, doc["caminho"], ep)) != doc["sha256"]:
                raise ValueError("O insumo ou seu parecer mudou desde o registro: " + row["papel"])


def ancoras(state, papel):
    return {k:state["insumos"][k]["sha256"] for k in DEPENDENCIAS[papel] if k in state["insumos"]}

def receber_audio(code,args):
    import json
    import entrega_audiovisual as entrega
    ep=lote.episodio(code)
    fonte=lote.arquivo(ep,args["caminho"],ep)
    assinatura=lote.sha(fonte)
    if fonte.suffix.lower() not in (".wav",".mp3") or assinatura!=args["sha256"]:
        raise ValueError("Identifique um WAV ou MP3 pelo caminho e SHA-256 do original.")
    _,ff,probe=entrega.ferramentas()
    pasta=entrega.dentro(ep,ep/"99_Work/03_Audio/Recebidos"/assinatura)
    pasta.mkdir(parents=True,exist_ok=True)
    origem=pasta/("origem"+fonte.suffix.lower())
    lote.nova_copia(fonte,origem,assinatura)
    mp3=origem if origem.suffix==".mp3" else pasta/"escuta.mp3"
    recibo=pasta/"recibo.json"
    if recibo.exists():
        anterior=entrega.dados(recibo)
        verificar_insumos(code,{"AUDIO":anterior})
        return anterior
    dados=json.loads(entrega.rodar([probe,"-v","error","-show_streams","-show_format","-of","json",origem]).stdout)
    streams=dados["streams"]
    if len(streams)!=1 or streams[0]["codec_type"]!="audio" or not 0<float(dados["format"]["duration"])<=180:
        raise ValueError("A narração requer uma faixa identificada, com duração entre zero e 180 segundos.")
    if origem!=mp3:
        with tempfile.TemporaryDirectory(dir=pasta,prefix=".audio-") as temp:
            q=Path(temp)/"voz.mp3"
            entrega.rodar([ff,"-nostdin","-v","error","-n","-i",origem,"-map","0:a:0","-map_metadata","-1","-c:a","libmp3lame","-q:a","2",q])
            lote.nova_copia(q,mp3,lote.sha(q))
    entregue=json.loads(entrega.rodar([probe,"-v","error","-show_streams","-show_format","-of","json",mp3]).stdout)
    if entregue["streams"][0]["codec_name"]!="mp3": raise ValueError("A escuta precisa ser MP3.")
    entrega.rodar([ff,"-nostdin","-v","error","-xerror","-i",mp3,"-map","0:a:0","-f","null","-"])
    row={"papel":"audio","caminho":mp3.relative_to(ep).as_posix(),"sha256":lote.sha(mp3),
         "duracao_ms":round(float(entregue["format"]["duration"])*1000),
         "original":{"caminho":origem.relative_to(ep).as_posix(),"sha256":assinatura}}
    entrega.gravar(recibo,row)
    return row

def consolidar_roteiro(code,state):
    ep=lote.episodio(code)
    row=state["insumos"]["ROTEIRO"]
    source=lote.arquivo(ep,row["caminho"],ep)
    assinatura=row["sha256"]
    if lote.sha(source)!=assinatura: raise ValueError("O roteiro mudou antes de entregar o TXT.")
    texto=source.read_text("utf-8-sig")
    if not texto.strip() or re.search(r"(?m)^\s*(?:#{1,6} |\[.*?\]|[-*] )",texto):
        raise ValueError("O TXT exige apenas o texto pronunciável.")
    from entrega_audiovisual import dentro
    target=dentro(ep,ep/"03_Audio"/(code+"_Texto-da-Narracao.txt"))
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists() and lote.sha(target)!=assinatura:
        anterior=state.get("txt_consolidado")
        if not anterior or lote.sha(target)!=anterior: raise ValueError("O TXT recebeu uma edição externa.")
        historico=dentro(ep,ep/"99_Work/01_Controle/Versoes_de_narracao"/(anterior+".txt"))
        historico.parent.mkdir(parents=True,exist_ok=True)
        lote.nova_copia(target,historico,anterior)
        with tempfile.TemporaryDirectory(dir=target.parent,prefix=".roteiro-") as tmp:
            pronto=Path(tmp)/"consolidado.txt"
            lote.nova_copia(source,pronto,assinatura)
            if lote.sha(target)!=anterior: raise ValueError("O TXT mudou durante a consolidação.")
            os.replace(pronto,target)
    else:
        lote.nova_copia(source,target,assinatura)
    if lote.sha(target)!=assinatura: raise ValueError("Falhou a verificação do TXT consolidado.")
    state["txt_consolidado"]=assinatura
    audio=state["insumos"].get("AUDIO")
    if audio and not audio.get("ancoras"): audio["ancoras"]={"ROTEIRO":assinatura}


def proximo(state):
    for etapa in ETAPAS:
        if state["ordem"].get("ate")=="APROVACAO_ROTEIRO" and etapa=="DOSSIE":
            return "CHECKPOINT_ATINGIDO", "ROTEIRO"
        row = state["insumos"].get(etapa)
        if not row or "ancoras" in row and row["ancoras"] != ancoras(state, etapa):
            if etapa == "LOTES" and state["ordem"]["modo"] != "SEMIAUTONOMO":
                return "AGUARDA_LOTES_DO_OPERADOR", etapa
            return "AGUARDA_INSUMO", etapa
        if etapa not in PORTOES[state["ordem"]["modo"]]:
            continue
        if etapa == "PRANCHA" and state["ordem"]["escutar"] and "AUDIO" not in state["insumos"]:
            return "AGUARDA_INSUMO", "AUDIO"
        versao = digest(escopo(state, etapa))
        status = state["decisoes"].get(etapa, {})
        if status.get("versao") != versao:
            return "AGUARDA_DECISAO_HUMANA", etapa
        if status["resultado"] != "APROVADO":
            return status["resultado"], etapa
    audio = state["insumos"].get("AUDIO",{})
    if not audio or (audio.get("ancoras") and audio["ancoras"] != ancoras(state,"AUDIO")):
        return "AGUARDA_INSUMO", "AUDIO"
    return "PRONTO_PARA_CONVERGENCIA", None


def atual(data, ident, code):
    order = api.read(data/"ordem_audiovisual.json", {})
    if order.get("id") != ident or code not in order.get("episodios", []):
        raise ValueError("Ordem superada ou episódio fora de alcance.")
    return order


def salvar(data, state):
    state["revisao"] += 1
    p = arquivo(data, state["ordem"]["id"], state["ordem"]["episodio"])
    p.parent.mkdir(exist_ok=True)
    api.write(p, state)


def operar(args, data):
    ident, code, acao = args["ordem"], args["episodio"], args["acao"]
    with api.locked(data):
        ordem_vigente = atual(data, ident, code)
        state = obter(data, ident, code)
        if acao == "CONSULTAR":
            return {"percursos":list(PORTOES),"estado":state,"proximo":proximo(state) if state else None}
        chave = str(UUID(args["comando"]))
        impressao = digest(args)
        if chave in state.get("comandos", {}):
            if state["comandos"][chave] != impressao:
                raise ValueError("Identificador de comando reutilizado com dados diferentes.")
            return state
        if args.get("revisao") != state.get("revisao", 0):
            raise ValueError("Revisão do percurso mudou. Releia a ordem.")
        if acao == "CONFIGURAR":
            if state or args["modo"] not in PORTOES or any(type(args.get(k)) != bool for k in ("acesso_pasta","zip_solicitado","escutar")):
                raise ValueError("A configuração exige ordem nova e condições explícitas.")
            if args["modo"] == "SEMIAUTONOMO" and not args["acesso_pasta"]:
                raise ValueError("O semiautônomo exige acesso à pasta canônica.")
            cfg = {k:args[k] for k in ("modo","acesso_pasta","zip_solicitado","escutar")}
            state = {"ordem":{"id":ident,"episodio":code,"ate":ordem_vigente.get("ate"),**cfg},"revisao":0,"insumos":{},"eventos":[],"decisoes":{},"comandos":{}}
        elif acao in ("INSUMO","RECEBER_AUDIO") and state:
            api.require_active(data)
            if api.canonical(data).get("episodios",{}).get(code,{}).get("pausado"):
                raise ValueError("Episódio pausado.")
            role = "AUDIO" if acao=="RECEBER_AUDIO" else args["papel"]
            if role not in PAPEIS:
                raise ValueError("Papel desconhecido.")
            if role == "LOTES" and state["ordem"]["modo"] != "SEMIAUTONOMO" and args.get("origem") != "OPERADOR":
                raise ValueError("Este modo aguarda a execução dos lotes pelo operador.")
            gate, etapa = proximo(state)
            if gate=="CHECKPOINT_ATINGIDO" and role not in ("ROTEIRO","DIRECAO"):
                raise ValueError("O alcance desta ordem termina no roteiro.")
            if role != "AUDIO" and role not in state["insumos"] and role != etapa:
                raise ValueError("Conclua a etapa anterior: " + str(etapa))
            row = {"papel":role.lower(),"caminho":args["caminho"],"sha256":args["sha256"]}
            if acao=="RECEBER_AUDIO": row=receber_audio(code,args)
            if role in ("DIRECAO","ROTEIRO","DOSSIE") and role not in PORTOES[state["ordem"]["modo"]]:
                parecer = args.get("auditoria") or {}
                if not parecer.get("caminho") or not parecer.get("sha256") or parecer["caminho"]==row["caminho"]:
                    raise ValueError("A preparação interna exige o parecer distinto vinculado por caminho e SHA-256.")
                row["auditoria"] = {"caminho":parecer["caminho"],"sha256":parecer["sha256"]}
            row["ancoras"] = ancoras(state,role)
            old = state["insumos"].get(role,{})
            row["edicao"] = old.get("edicao",0) + int(any(old.get(k)!=v for k,v in row.items()))
            verificar_insumos(code, {role:row})
            state["insumos"][role] = row
            if role=="ROTEIRO" and role not in PORTOES[state["ordem"]["modo"]]:
                consolidar_roteiro(code,state)
            state["eventos"].append({"tipo":"INSUMO","ordem":ident,"episodio":code,"etapa":role,**row})
        else:
            raise ValueError("Configure o percurso antes de registrar insumos.")
        state["comandos"][chave] = impressao
        salvar(data, state)
        return state


def solicitar(data, order, code, box):
    state = obter(data, order["id"], code)
    if not state:
        return None
    status, etapa = proximo(state)
    if status == "PRONTO_PARA_CONVERGENCIA":
        import materiais_conferencia as mat
        ep = lote.episodio(code)
        ctrl = ep / "99_Work/01_Controle"
        if not (ctrl/(code+"_CHECKPOINT_AUDIOVISUAL.json")).is_file(): return []
        gate = mat.portao(code,api)
        sig = gate["checkpoint_sha256"]
        if (ctrl/(code+"_PLANO_CONVERGENCIA_"+sig[:12]+".json")).is_file(): return []
        req = mat.pendencia(code,"MAPA_CONVERGENCIA","Preparar o mapa verbal de cada cena ligado ao áudio.",gate["arquivos"])
        return [box.propor("/".join([order["id"],code,"MAPA_CONVERGENCIA"]),{**req,"ordem":order["id"],"checkpoint_sha256":sig})]
    if status == "AJUSTES_SOLICITADOS":
        voto=state["decisoes"][etapa]
        mats=escopo(state,etapa)
        req={"ordem":order["id"],"episodio":code,"cena":None,"etapa":"PREPARAR_INSUMO_MODO","papel":etapa,
             "responsavel":"CHATGPT","execucao":"CHATGPT","modo":state["ordem"]["modo"],"arquivos":list(mats.values()),
             "revisao_modo":state["revisao"],"decisao_anterior":voto["referencia"],"acao_esperada":voto["declaracao"]}
        return [box.propor("/".join([order["id"],code,"RETRABALHO",etapa]),req)]
    if status in {"AGUARDA_INSUMO","AGUARDA_LOTES_DO_OPERADOR"}:
        mats = escopo(state,etapa)
        verificar_insumos(code,mats)
        quem = "OPERADOR" if status == "AGUARDA_LOTES_DO_OPERADOR" else "CHATGPT"
        req = {"ordem":order["id"],"episodio":code,"cena":None,"etapa":"PREPARAR_INSUMO_MODO","papel":etapa,
               "responsavel":"CHATGPT","execucao":quem,"modo":state["ordem"]["modo"],"arquivos":list(mats.values()),
               "acao_esperada":("Entregar os lotes ao operador para execução e registrar as imagens retornadas." if quem == "OPERADOR"
                 else "Preparar este insumo com os documentos do projeto, conferir e registrar o arquivo com caminho e SHA-256."),
               "revisao_modo":state["revisao"]}
        return [box.propor("/".join([order["id"],code,"PREPARAR",etapa]),req)]
    if status != "AGUARDA_DECISAO_HUMANA":
        return []
    mats = escopo(state, etapa)
    verificar_insumos(code, mats)
    req = {"ordem":order["id"],"episodio":code,"cena":None,"etapa":"PORTAO_DO_MODO","portao":etapa,
           "responsavel":"RENATO","modo":state["ordem"]["modo"],"arquivos":list(mats.values()),
           "checkpoint_sha256":digest(mats),"alcance":etapa,"acao_esperada":"Examinar os materiais desta etapa e registrar a manifestação vinculada."}
    return [box.propor("/".join([order["id"],code,"MODO",etapa]),req)]


def decidir(data, item, box):
    req, rep = item["corpo"], item["resposta"]
    ordem, code, etapa = req["ordem"], req["episodio"], req["portao"]
    state = obter(data, ordem, code)
    old = state["decisoes"].get(etapa, {})
    if old.get("referencia") == item["id"]:
        return old
    mats = escopo(state, etapa)
    verificar_insumos(code, mats)
    if proximo(state) != ("AGUARDA_DECISAO_HUMANA", etapa) or digest(mats) != req["checkpoint_sha256"]:
        raise ValueError("O escopo ou os bytes do portão mudaram.")
    from ambiente_execucao import ISOLADO
    origem = "HOMOLOGACAO" if ISOLADO else "Renato"
    box.intencao(item["id"], req, rep, origem)
    event = {"tipo":"PORTAO","ordem":ordem,"episodio":code,"etapa":etapa,"origem":origem,"resultado":rep["resultado"],
             "versao":req["checkpoint_sha256"],"apresentado_sha256":req["checkpoint_sha256"],"decidido_sha256":rep["checkpoint_sha256"],
             "referencia":item["id"],"mensagem":rep["referencia_mensagem"],"declaracao":rep["declaracao"]}
    state["eventos"].append(event)
    state["decisoes"][etapa] = event
    if etapa=="ROTEIRO" and event["resultado"]=="APROVADO":
        consolidar_roteiro(code,state)
    salvar(data, state)
    return event


def precisa_zip(state):
    cfg = state["ordem"]
    return cfg["zip_solicitado"] or (cfg["modo"] != "SEMIAUTONOMO" and not cfg["acesso_pasta"])


def vincular_convergencia(data, order, code, cp, resumo):
    state = obter(data, order, code)
    if not state:
        return None
    if proximo(state)[0] != "PRONTO_PARA_CONVERGENCIA":
        raise ValueError("O percurso ainda possui etapas abertas.")
    verificar_insumos(code, state["insumos"])
    apresentados = {r["papel"]:r["sha256"] for r in resumo["arquivos"]}
    for role in ("PRANCHA","ROTEIRO","DOSSIE","AUDIO"):
        if apresentados.get(role.lower()) != state["insumos"][role]["sha256"]:
            raise ValueError("O checkpoint audiovisual diverge do percurso em " + role)
    voto = state["decisoes"]["PRANCHA"]
    return {"id":voto["referencia"],"origem":"OPERADOR","episodio":code,"gate":"AUDIOVISUAL_APPROVAL",
            "resultado":voto["resultado"],"declaracao":voto["declaracao"],"checkpoint_sha256":cp}


def entrega(data, order, code, result):
    state = obter(data, order, code)
    if not state:
        return
    if result.get("estado") != "ENTREGA_VERIFICADA" or bool(result.get("pacotes")) != precisa_zip(state) or result.get("publicado") is not False:
        raise ValueError("A entrega verificada diverge da ordem do modo.")
    event = {"tipo":"ENTREGA","episodio":code,"ordem":order,"zip":bool(result["pacotes"]),"publicado":False,"recibo":digest(result)}
    if event not in state["eventos"]:
        state["eventos"].append(event)
        salvar(data, state)


TOOL = {"name":"exempla_modo_producao","description":"Configura e consulta o percurso editorial e registra insumos verificados por SHA-256.",
        "inputSchema":{"type":"object","additionalProperties":False,"required":["acao","ordem","episodio"],"properties":{
            **{k:{"type":"string"} for k in ("ordem","episodio","caminho","comando","sha256","origem")},
            "auditoria":{"type":"object","properties":{"caminho":{"type":"string"},"sha256":{"type":"string"}},"required":["caminho","sha256"]},
            "revisao":{"type":"integer","minimum":0},"modo":{"enum":list(PORTOES)},"papel":{"enum":list(PAPEIS)},
            "acao":{"enum":["CONSULTAR","CONFIGURAR","INSUMO","RECEBER_AUDIO"]},
            **{k:{"type":"boolean"} for k in ("acesso_pasta","zip_solicitado","escutar")}}}}

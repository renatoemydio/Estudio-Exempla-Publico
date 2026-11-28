"""Executor do mesmo lote e motor do Estúdio, com retomada por recibo do ComfyUI."""
import json
import os
from pathlib import Path
import threading
import time
from urllib.error import HTTPError
from uuid import uuid4

from gpu_global_lock import GpuGlobalLock, MutexBusy
import lote_audiovisual as lote
import auditoria_de_cena as auditoria
import acompanhamento_producao as acompanhamento

ORDEM = "ordem_audiovisual.json"
PASSO = "execucao_audiovisual.json"
PERSISTENCIA = "ultima_persistencia_audiovisual.json"
SINAL = "atividade_trabalhador.json"
PONTE = "atividade_ponte.json"


def vivo(sinal, prazo=18):
    return bool(sinal.get("pid")) and 0 <= time.time()-sinal.get("epoch", 0) <= prazo


def sinal(data, api, estado, **dados):
    try:
        acompanhamento.registrar(data, api, estado, dados)
    except (OSError, ValueError, KeyError, TypeError) as error:
        dados["aviso_monitor"] = "Medição de avanço indisponível: " + str(error)[:300]
    api.write(data/SINAL, {"pid": os.getpid(), "thread": threading.get_native_id(), "epoch": time.time(),
                            "quando": api.utc(), "estado": estado, **dados})


def situacao(data, api):
    ordem = api.read(data/ORDEM, {})
    beat = api.read(data/SINAL, {})
    online = vivo(beat)
    estado = beat.get("estado") if online else "TRABALHADOR_INATIVO"
    if estado in ("RENDERIZANDO","PERSISTINDO"):
        job = api.read(data/PASSO,{})
        atribuido=beat.get("ordem_execucao")==ordem.get("id") and beat.get("episodio") in ordem.get("episodios",[])
        if not beat.get("prompt_id") or not atribuido or (job and (beat["prompt_id"]!=job.get("prompt_id") or job.get("ordem")!=ordem.get("id"))):
            estado = "CONCILIANDO"
    return {"lote": lote.LOTE, "ordem": ordem.get("id"), "prioridade": ordem.get("episodios", []),
            "ate": ordem.get("ate"), "vivo": online,
            **{k:v for k,v in beat.items() if k not in {"epoch","estado"}},
            "estado": estado,
            "ultimo_sinal": beat.get("quando"),
            **acompanhamento.resumo(estado, ordem,
                                  api.read(data/acompanhamento.ARQUIVO,{}))}


def bloqueio_auditoria(code, cenas, api):
    estados = [auditoria.situacao_cena(code, cena, api) for cena in cenas]
    editorial = next((x for x in estados if x["estado"] in {"REVISAO_EDITORIAL","AVALIADA"}), None)
    if editorial:
        return "AGUARDA_REVISAO_EDITORIAL", code, editorial["cena"]
    if any(x["estado"] in {"EM_AVALIACAO", "RECUPERACAO_PROGRAMADA", "RESERVA_EXPIRADA"} for x in estados):
        return "RECUPERANDO_AUDITORIA", code, cenas[0]
    return "AGUARDA_AUDITORIA_INTERNA", code, cenas[0]


def escolher(data, api, ordem):
    if api.control(data)["pausado"] or ordem.get("suspensa"):
        return "PAUSADO", None, None
    import modos_producao as modos
    episodios = ordem.get("episodios", [])
    if len(episodios) > 1 and any(modos.obter(data, ordem.get("id"), c) for c in episodios):
        return escolher_entre_percursos(data, api, ordem)
    for code in episodios:
        percurso = modos.obter(data,ordem.get("id"),code)
        if percurso:
            ep = api.canonical(data).get("episodios", {}).get(code, {})
            if ep.get("pausado"):
                return "EPISODIO_PAUSADO", code, None
            if ep.get("estado") in {"PUBLICADO","FINALIZADO","PACOTE_FINAL_ENTREGUE","CANCELADO","ARQUIVADO"}:
                return "TRABALHO_CONCLUIDO", None, None
            status, etapa = modos.proximo(percurso)
            if status != "PRONTO_PARA_CONVERGENCIA": return status,code,etapa
            if len(ordem.get("episodios",[])) == 1 and ordem.get("ate") in {"PREVIA","EMPACOTAMENTO","ENTREGA","PACOTE_FINAL"}:
                import etapas_midia
                return etapas_midia.proxima(data,ordem)
    if ordem.get("ate") in {"PREVIA","EMPACOTAMENTO","ENTREGA","PACOTE_FINAL"}:
        import etapas_midia
        midia=etapas_midia.proxima(data,ordem)
        if midia[0] in {"PREPARAR_PREVIA","FECHAR_ENTREGA","TRABALHO_CONCLUIDO"}:
            return midia
        visual=escolher(data,api,{**ordem,"ate":"APROVACAO_AUDIOVISUAL"})
        return midia if visual[0] in {"CHECKPOINT_ATINGIDO","AGUARDA_APROVACAO_HUMANA","TRABALHO_CONCLUIDO"} else visual
    registros = api.canonical(data).get("episodios", {})
    primeiro_bloqueio = None
    prioritarios = set(ordem.get("prioridade_preservada", []))
    for code in ordem["episodios"]:
        if prioritarios and code not in prioritarios and primeiro_bloqueio:
            return primeiro_bloqueio
        ep = registros.get(code, {})
        if ep.get("pausado"):
            primeiro_bloqueio = primeiro_bloqueio or ("EPISODIO_PAUSADO", code, None)
            continue
        decisoes = [x for x in ep.get("aprovacoes", []) if x.get("gate") == "SCRIPT_APPROVAL"]
        humanas = [x for x in ep.get("aprovacoes", []) if x.get("gate") == "AUDIOVISUAL_APPROVAL"]
        if ep.get("estado") in {"PUBLICADO", "FINALIZADO", "PACOTE_FINAL_ENTREGUE", "CANCELADO", "ARQUIVADO"}:
            continue
        if humanas and humanas[-1].get("resultado") == "APROVADO":
            import etapas_midia
            try:
                vigente = etapas_midia.decisao_vigente(code,data)
            except (OSError, ValueError, KeyError, StopIteration):
                vigente = False
            if not vigente:
                primeiro_bloqueio = primeiro_bloqueio or ("VINCULO_APROVACAO_PENDENTE",code,None)
            continue
        if not decisoes or decisoes[-1].get("resultado") != "APROVADO":
            from preparacao_editorial import solicitar
            try:
                etapa=solicitar(code,ep,ordem,api)["etapa"]
            except (ValueError,OSError,KeyError):
                etapa="PESQUISA_E_DIRECAO"
            estado="AGUARDA_APROVACAO_HUMANA" if etapa=="SCRIPT_APPROVAL" else "AGUARDA_PREPARACAO_EDITORIAL"
            primeiro_bloqueio = primeiro_bloqueio or (estado,code,None)
            continue
        if ordem.get("ate")=="APROVACAO_ROTEIRO": continue
        try:
            progresso = lote.progresso(code)
            abertas = progresso["abertas"]
            brutas = progresso["brutas_para_auditoria"]
            if ordem["ate"] == "CENAS_GERADAS":
                abertas = [n for n in abertas if n not in brutas]
            if abertas:
                if ordem["ate"] == "APROVACAO_AUDIOVISUAL" and len(brutas) >= 2:
                    primeiro_bloqueio = primeiro_bloqueio or bloqueio_auditoria(code, brutas, api)
                    continue  # Limite por episódio; procurar trabalho independente na prioridade vigente.
                _, ctrl, _, linhas = lote.dados(code)
                planos = api.read(ctrl / (code + "_PLANOS-DE-RETOMADA.json"), {})
                for row in linhas:
                    cena = row["cena"]
                    if cena not in abertas or cena in brutas:
                        continue
                    if planos.get(cena, {}).get("estado_anterior") == row["estado"]:
                        try:
                            lote.plano(code, cena)  # Confere existência e assinatura da referência.
                        except (OSError, ValueError, KeyError):
                            primeiro_bloqueio = primeiro_bloqueio or ("BLOQUEADO_DIRECAO_VISUAL", code, cena)
                            continue
                        return "PREPARANDO", code, cena
                    primeiro_bloqueio = primeiro_bloqueio or ("BLOQUEADO_DIRECAO_VISUAL", code, cena)
                if brutas and ordem["ate"] == "APROVACAO_AUDIOVISUAL":
                    primeiro_bloqueio = primeiro_bloqueio or bloqueio_auditoria(code, brutas, api)
                continue
            if ordem["ate"] == "APROVACAO_AUDIOVISUAL" and not progresso["checkpoint"]:
                primeiro_bloqueio = primeiro_bloqueio or ("AGUARDA_REVISAO_SEQUENCIA", code, None)
        except (OSError, ValueError, KeyError, StopIteration):
            primeiro_bloqueio = primeiro_bloqueio or ("BLOQUEADO_MANIFESTO", code, None)
    if primeiro_bloqueio:
        return primeiro_bloqueio
    if ordem["ate"] == "APROVACAO_AUDIOVISUAL":
        for code in ordem["episodios"]:
            episode = registros.get(code, {})
            if episode.get("estado") in {"PUBLICADO","FINALIZADO","PACOTE_FINAL_ENTREGUE","CANCELADO","ARQUIVADO"}:
                continue
            gates = [g for g in episode.get("aprovacoes", []) if g.get("gate") == "AUDIOVISUAL_APPROVAL"]
            if not gates or gates[-1].get("resultado") != "APROVADO":
                return "AGUARDA_APROVACAO_HUMANA", code, None
        return "TRABALHO_CONCLUIDO", None, None
    return "CHECKPOINT_ATINGIDO", None, None


def escolher_entre_percursos(data, api, ordem):
    """Uma espera editorial só retém o grupo que o operador reservou expressamente."""
    espera = None
    reserva = set(ordem.get("prioridade_preservada", []))
    for code in ordem["episodios"]:
        if espera and reserva and code not in reserva:
            return espera
        try:
            proxima = escolher(data, api, {**ordem, "episodios": [code]})
        except (OSError, ValueError, KeyError, StopIteration):
            proxima = ("BLOQUEADO_MANIFESTO", code, None)
        if proxima[0] in {"PREPARANDO", "PREPARAR_PREVIA", "FECHAR_ENTREGA", "PAUSADO"}:
            return proxima
        if proxima[0] not in {"CHECKPOINT_ATINGIDO", "TRABALHO_CONCLUIDO"} and espera is None:
            espera = proxima
    if espera:
        return espera
    if ordem.get("ate") in {"PREVIA","EMPACOTAMENTO","ENTREGA","PACOTE_FINAL","APROVACAO_AUDIOVISUAL"}:
        return "TRABALHO_CONCLUIDO", None, None
    return "CHECKPOINT_ATINGIDO", None, None


def consultar(api, endpoint, job):
    pid = job["prompt_id"]
    result = api.local_json(endpoint, "/history/" + pid).get(pid)
    if result is not None:
        info = result.get("status", {})
        if info.get("status_str") == "error":
            errors = [s[1].get("exception_message","") for s in info.get("messages",[])
                      if len(s)>1 and s[0]=="execution_error"]
            raise ValueError("ComfyUI rejeitou a execução: " + " ".join(errors)[:550])
        imgs = [v for n in result.get("outputs",{}).values() for v in n.get("images",[]) if v.get("type")=="output"]
        if not imgs:
            return "CONCILIANDO", None
        if len(imgs)!=1 or Path(imgs[0]["filename"]).name!=imgs[0]["filename"] or not imgs[0]["filename"].startswith(job["nome"]+"_"):
            raise ValueError("Resultado do motor diverge da tentativa individual.")
        return "PERSISTINDO", imgs[0]
    fila = api.local_json(endpoint, "/queue")
    for key, estado in (("queue_running","RENDERIZANDO"),("queue_pending","NA_FILA_DO_MOTOR")):
        if any(len(r)>1 and r[1]==pid for r in fila[key]):
            return estado, None
    return "ENVIO_INCERTO", None

def saida_interrompida(data,job):
    # Um arquivo de outro envio, mesmo com nome parecido, nunca pode concluir esta tentativa.
    import hashlib
    from direcao_episodio import dados_png
    base=data/"ComfyUI/output"
    candidates=list(base.glob(job["nome"]+"_*.png"))
    if len(candidates)!=1: return None
    path=candidates[0]
    meta={}
    _,graph=dados_png(path,meta)
    if not job.get("prompt_id") or meta.get("prompt_id")!=job["prompt_id"]: return None
    if not isinstance(graph,dict) or graph.get("1010",{}).get("inputs",{}).get("filename_prefix")!=job["nome"]: return None
    seed=int(hashlib.sha256(job["nome"].encode()).hexdigest()[:12],16)
    if graph.get("1007",{}).get("inputs",{}).get("noise_seed")!=seed: return None
    recorded=graph.get("1003",{}).get("inputs",{}).get("text","")
    if not recorded.endswith(job["prompt"]): return None
    ref=graph.get("1020",{}).get("inputs",{}).get("image")
    if ref!="EXEMPLA_REF_"+job["referencia_sha256"]+".png": return None
    return {"filename":path.name,"subfolder":"","type":"output"}


def render(data, api, ordem, code, cena, previous):
    endpoint = api.visual_endpoint(data)
    if not endpoint:
        raise ValueError("Motor local sem endereço configurado.")
    job = previous or lote.plano(code, cena)
    tag = {"ordem_execucao": job.get("ordem",ordem["id"]), "episodio": code, "cena": cena}
    lock = GpuGlobalLock(data, "producao_local")
    try:
        with api.locked(data):
            if not previous:
                api.require_active(data)
                if api.read(data/ORDEM,{}) != ordem:
                    return
            try:
                lock.acquire("producao_visual", job.get("prompt_id") or job["nome"])
            except MutexBusy:
                sinal(data,api,"AGUARDA_GPU",**tag)
                return
        if not previous:
            with api.locked(data):
                api.require_active(data)
                if any(api.visual_counts(endpoint)) or api.read(data/ORDEM,{}) != ordem:
                    sinal(data,api,"AGUARDA_MOTOR",**tag)
                    return
                lote.conferir_roteiro(code,api.canonical(data))
                api.prior_visual_finished(data)
                graph = lote.workflow(job,data)
                job = {**job,"ordem":ordem["id"],"revisao_operador":api.control(data)["revisao"],"prompt_id":str(uuid4()),"preparado_em":api.utc(),"estado":"ENVIO_INICIADO"}
                import tentativas_workers as tentativas
                tentativas.registrar(data,"IMAGEM",job["prompt_id"],"ADMITIDA",{"ordem":ordem["id"],"episodio":code,"cena":cena,"nome":job["nome"]})
                # Persistir o ID antes do POST permite consultar um envio cuja resposta se perdeu.
                api.write(data/PASSO,job)
                try:
                    resposta = api.local_json(endpoint,"/prompt",{"prompt":graph,"prompt_id":job["prompt_id"],
                                                                "client_id":"exempla_producao_local",
                                                                "extra_data":{"extra_pnginfo":{"exempla_tentativa":job["prompt_id"]}}})
                except HTTPError as e:
                    info = e.read(4096).decode("utf-8",errors="replace")
                    job.update(estado="ERRO_VALIDACAO",erro=info[:1000])
                    api.write(data/PASSO,job)
                    raise ValueError("Validação do ComfyUI: " + info[:500]) from e
                if resposta.get("prompt_id") != job["prompt_id"]:
                    raise ValueError("Motor devolveu outro ID; conciliar a tentativa antes de repetir.")
                tentativas.registrar(data,"IMAGEM",job["prompt_id"],"ACEITA",saida={"prompt_id":job["prompt_id"]})
                job.update(estado="ACEITA_PELO_MOTOR",recebida_motor_em=api.utc())
                api.write(data/PASSO,job)
            api.record_visual(job["prompt_id"],data,endpoint)
        tag["prompt_id"] = job["prompt_id"]
        while True:
            estado, img = consultar(api,endpoint,job)
            if estado=="ENVIO_INCERTO":
                img=saida_interrompida(data,job)
                if img: estado="PERSISTINDO"
                else:
                    n=int(job.get("consultas_incertas",0))+1
                    job.update(consultas_incertas=n,proxima_consulta=time.time()+min(60,n*5))
                    if n>=3: job.update(estado="ENVIO_SEM_RESULTADO",erro="Histórico e saída identificável ausentes após três conciliações.")
                    api.write(data/PASSO,job)
            sinal(data,api,estado,**tag)
            if img:
                output = lote.arquivo(data/"ComfyUI/output",Path(img.get("subfolder",""))/img["filename"],data/"ComfyUI/output")
                with api.locked(data):
                    controle = api.control(data)
                    atual = api.read(data/ORDEM,{})
                    pausado = controle["pausado"] or api.canonical(data).get("episodios",{}).get(code,{}).get("pausado")
                    if atual.get("id") != job["ordem"] or pausado or controle["revisao"] != job.get("revisao_operador",controle["revisao"]):
                        job.update(estado="RESULTADO_RETIDO", saida=str(output), sha256=lote.sha(output))
                        api.write(data/("tentativa_"+job["prompt_id"]+".json"),job)
                        api.write(data/PASSO,job)
                        api.record_visual(job["prompt_id"],data,endpoint,finished=True)
                        return
                    execucao = lote.guardar(data,api,job,output)
                api.record_visual(job["prompt_id"],data,endpoint,finished=True)
                prova={"estado":"PERSISTIDA","ordem":job["ordem"],
                       **{k:execucao[k] for k in ("episodio","cena","nome","prompt_id","arquivo","sha256","manifesto_persistido","persistida_em")}}
                import tentativas_workers as tentativas
                # Tentativas iniciadas na versão antiga chegam pela reconciliação da fila.
                tentativas.registrar(data,"IMAGEM",job["prompt_id"],"ADMITIDA",{"ordem":job["ordem"],"episodio":code,"cena":cena,"nome":job["nome"]})
                tentativas.registrar(data,"IMAGEM",job["prompt_id"],"PERSISTIDA",saida=prova)
                api.write(data/PERSISTENCIA,prova)
                api.write(data/PASSO,prova)
                return
            if estado=="ENVIO_INCERTO":
                return
            time.sleep(2)
    finally:
        lock.close()


def trabalhar(data, api):
    while not (data/"encerramento_sessao.json").is_file():
        tag = {}
        try:
            ordem = api.read(data/ORDEM,{})
            job = api.read(data/PASSO,{})
            if job.get("estado") == "RESULTADO_RETIDO" and ordem.get("id") == job["ordem"]:
                if api.control(data)["pausado"]:
                    sinal(data,api,"PAUSADO")
                else:
                    # Reconciliar os mesmos bytes sob a revisão retomada sem fazer outro POST.
                    with api.locked(data):
                        api.require_active(data)
                        if api.read(data/ORDEM,{}) == ordem and lote.sha(Path(job["saida"])) == job["sha256"]:
                            api.write(data/PASSO,{**job,"estado":"ACEITA_PELO_MOTOR",
                                                  "revisao_operador":api.control(data)["revisao"]})
            elif job.get("estado") in {"ERRO_VALIDACAO","ENVIO_SEM_RESULTADO"}:
                sinal(data,api,"BLOQUEADO_MOTOR",episodio=job["episodio"],cena=job["cena"],motivo=job.get("erro","")[:550])
            elif job.get("estado") in {"ENVIO_INICIADO","ACEITA_PELO_MOTOR"}:
                tag = {"episodio":job["episodio"],"cena":job["cena"],"prompt_id":job["prompt_id"]}
                if time.time()>=job.get("proxima_consulta",0):
                    render(data,api,ordem,job["episodio"],job["cena"],job)
                else: sinal(data,api,"CONCILIANDO",**tag)
            elif api.control(data)["pausado"]:
                sinal(data,api,"PAUSADO")
            elif not ordem:
                sinal(data,api,"SEM_ORDEM")
            else:
                estado, code, cena = escolher(data,api,ordem)
                tag = {"ordem_execucao":ordem["id"],"episodio":code,"cena":cena}
                sinal(data,api,estado,**tag)
                if estado in {"PREPARAR_PREVIA","FECHAR_ENTREGA"}:
                    import etapas_midia
                    etapas_midia.executar(data,ordem,code)
                if estado=="PREPARANDO":
                    render(data,api,ordem,code,cena,{})
        except (OSError,ValueError,RuntimeError,KeyError,StopIteration) as erro:
            sinal(data,api,"BLOQUEADO",motivo=str(erro)[:640],**tag)
        time.sleep(3)

"""Ponte da operação. Ordens e recibos usam as identidades existentes no Drive."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import hashlib
import msvcrt
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread
import time

import lote_audiovisual as lote
import trabalhador_audiovisual as prod
import auditoria_de_cena
from ambiente_execucao import ISOLADO, PASTA_DRIVE, ROOT

PASTA = PASTA_DRIVE
REGISTRO = "projetos_exempla_local.json"
LOTE = lote.LOTE
ORDEM = re.compile(r"^exempla-(web|gepeto)-(\d{8}T\d{6}Z)-([a-f0-9]{12})-(.+)$")
FINALIZADOS = {"PUBLICADO","FINALIZADO","PACOTE_FINAL_ENTREGUE","CANCELADO","ARQUIVADO"}
CHECKPOINTS = {"cenas":"CENAS_GERADAS","audiovisual":"APROVACAO_AUDIOVISUAL","previa":"PREVIA","pacote":"EMPACOTAMENTO"}
PRODUCAO = {"priorizar","concluir","produzir","iniciar","retomar"}
DOC = "Manual_da_Ponte_Exempla.md"
REVISOES = "Aprovação audiovisual"
URL_REVISOES = "https://drive.google.com/drive/folders/CONFIGURAR_DRIVE_FE582491"


def elegiveis(canon):
    result = []
    for code, ep in sorted(canon.get("episodios", {}).items(), key=lambda item: (item[1].get("prioridade", 0), item[0])):
        ultima = [g for g in ep.get("aprovacoes",[]) if g.get("gate")=="SCRIPT_APPROVAL"]
        av = [g for g in ep.get("aprovacoes",[]) if g.get("gate")=="AUDIOVISUAL_APPROVAL"]
        if (not ep.get("pausado") and ep["estado"] not in FINALIZADOS and ultima
                and ultima[-1].get("resultado")=="APROVADO" and not (av and av[-1].get("resultado")=="APROVADO")):
            result.append(code)
    return result


def analisar(acao, disponiveis, anterior):
    roteiro=re.fullmatch(r"preparar-roteiro-(EP[0-9]{3})",acao)
    if roteiro:
        if roteiro[1] not in disponiveis: raise ValueError("Episódio indisponível para esta ordem.")
        return "preparar_roteiro",[roteiro[1]],"APROVACAO_ROTEIRO"
    if acao in {"pausar","retomar","iniciar","estado"}:
        return acao, anterior.get("episodios") or disponiveis, anterior.get("checkpoint","APROVACAO_AUDIOVISUAL")
    if re.fullmatch(r"progresso-EP[0-9]{3}",acao):
        return "progresso",[acao[10:]],None
    q = re.fullmatch(r"produzir-([0-9]{1,2})",acao)
    if q and 1<=int(q[1])<=30:
        prioridade = [k for k in anterior.get("episodios",[]) if k in disponiveis]
        return "produzir",(prioridade+[k for k in disponiveis if k not in prioridade])[:int(q[1])],"APROVACAO_AUDIOVISUAL"
    cmd = re.fullmatch(r"(priorizar|concluir)-(EP[0-9]{3}(?:-EP[0-9]{3})*)(?:-ate-(audiovisual|cenas|previa|pacote))?",acao)
    if not cmd or (cmd[1]=="concluir" and not cmd[3]) or (cmd[1]=="priorizar" and cmd[3]):
        raise ValueError("Ação ou checkpoint inválido. Consulte "+DOC)
    ids = cmd[2].split("-")
    if len(ids)>30 or len(set(ids))!=len(ids) or not set(ids)<=set(disponiveis):
        raise ValueError("Episódio repetido, inexistente, pausado ou sem roteiro aprovado.")
    return cmd[1],ids,CHECKPOINTS.get(cmd[3],"APROVACAO_AUDIOVISUAL")


def aplicar(match,data,api):
    with api.locked(data):
        return aplicar_sob_trava(match, data, api)


def aplicar_sob_trava(match,data,api):
    origem, instante, codigo, acao = match.groups()
    dt = datetime.strptime(instante,"%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    if (dt-datetime.now(timezone.utc)).total_seconds()>300:
        raise ValueError("Hora UTC futura em mais de cinco minutos.")
    canon = api.canonical(data)
    anterior = api.read(data/prod.ORDEM,{})
    if acao not in {"estado", "pausar"} and not acao.startswith("progresso-"):
        if (anterior.get("instante", ""), anterior.get("id", "")) > (instante, codigo):
            return {"estado":"SUPERADA","ordem_atual":anterior["id"]}
    disponiveis=elegiveis(canon)
    if acao.endswith(("-ate-pacote","-ate-previa")) or acao.startswith("preparar-roteiro-"):
        disponiveis=[c for c,e in canon.get("episodios",{}).items() if not e.get("pausado") and e.get("estado") not in FINALIZADOS]
    tipo, ids, checkpoint = analisar(acao,disponiveis,anterior)
    if tipo=="progresso":
        if ids[0] not in canon.get("episodios",{}):
            raise ValueError("Episódio inexistente.")
        return {"estado":"CONSULTADA","episodio":ids[0],"progresso":lote.progresso(ids[0])}
    if tipo=="estado":
        return {"estado":"CONSULTADA","trabalhador":prod.situacao(data,api),"revisao":api.control(data)["revisao"]}
    if tipo in {"pausar","retomar","iniciar"}:
        ctrl = api.control(data)
        if ctrl.get("quando") and dt < datetime.fromisoformat(ctrl["quando"]).replace(microsecond=0):
            return {"estado":"SUPERADA","revisao":ctrl["revisao"]}
        if tipo=="pausar":
            ctrl = api.change(True,"chatgpt",ctrl["revisao"],data)
            return {"estado":"APLICADA","pausado":True,"revisao":ctrl["revisao"]}
    if not ids or (tipo!="preparar_roteiro" and LOTE not in canon.get("tarefas_operacionais",{})):
        raise ValueError("Nenhum episódio elegível ou lote audiovisual ausente.")
    if tipo in {"iniciar","retomar"}:
        api.change(False,"chatgpt",ctrl["revisao"],data)
    if tipo in {"iniciar","retomar"} and anterior:
        if anterior.get("suspensa"):
            api.write(data/prod.ORDEM,{**anterior,"suspensa":False})
        return {"estado":"ACEITA","ordem":anterior["id"],"episodios":ids,"checkpoint":checkpoint,"tarefa":LOTE}
    ordem = {"id":codigo,"origem":origem,"instante":instante,"episodios":ids,"ate":checkpoint,"checkpoint":checkpoint,"tarefa":LOTE}
    if tipo=="produzir" and anterior:
        grupo=anterior.get("prioridade_preservada") or anterior.get("episodios",[])
        if grupo and ids[:len(grupo)]==grupo and len(ids)>len(grupo):
            ordem["prioridade_preservada"]=grupo
    if anterior != ordem:
        api.write(data/prod.ORDEM,ordem)
    return {"estado":"ACEITA","ordem":codigo,"episodios":ids,"checkpoint":checkpoint,"tarefa":LOTE,
            "prioridade_preservada":ordem.get("prioridade_preservada",[])}


def progresso_da_fila(canon, ordem, data, api):
    eps = canon.get("episodios",{})
    ordem_ids = ordem.get("episodios",[])
    ids = ordem_ids+[k for k in sorted(eps) if k not in ordem_ids]
    itens = []
    for code in ids:
        if code not in eps:
            continue
        item = {"id":code,"estado":eps[code].get("estado"),"estado_editorial":eps[code].get("estado"),
                "prioridade_na_ordem":ordem_ids.index(code)+1 if code in ordem_ids else None}
        try:
            item.update(lote.progresso(code))
            item["auditorias_pendentes"] = [auditoria_de_cena.situacao_cena(code, cena, api)
                                            for cena in item.get("brutas_para_auditoria", [])]
        except (OSError,ValueError,KeyError) as e:
            item["erro_manifesto"]=str(e)
        itens.append(item)
    return itens


def projetar(consulta, canon, data, api):
    ordem = api.read(data/prod.ORDEM,{})
    trabalhador = prod.situacao(data,api)
    ultimo = api.read(data/prod.PASSO,{})
    prova = {k:ultimo.get(k) for k in ("estado","ordem","episodio","cena","nome","prompt_id","arquivo","sha256","manifesto_persistido","persistida_em") if ultimo.get(k)}
    controle = consulta["controle"]
    itens = consulta.get("episodios_da_fila")
    if itens is None:
        itens = progresso_da_fila(canon,ordem,data,api)
    filas = [dict(row) for row in consulta["tarefas"]]
    for fila in filas:
        if fila["id"]==LOTE:
            fila.update(status_administrativo=fila.get("status_administrativo",fila["status"]),
                        status=trabalhador["estado"],worker_atribuido=fila.get("worker_atribuido",fila.get("worker")),
                        worker=trabalhador.get("pid") if trabalhador["estado"] not in {"SEM_ORDEM","TRABALHADOR_INATIVO"} else None)
    counts={}
    for row in filas:
        counts[row["status"]]=counts.get(row["status"],0)+1
    return {"schema":"EXEMPLA_OPERACAO_V2","estudio":"Estúdio Exempla","manual":DOC,
            "sincronizada":True,"atualizado_em":consulta["atualizado_em"],
            "operacao":"PAUSADO" if controle["pausado"] else "ATIVO","revisao":controle["revisao"],
            "ultima_mudanca":controle["eventos"][-1] if controle["eventos"] else None,
            "ultima_retomada":next((v for v in reversed(controle["eventos"]) if not v["pausado"]),None),
            "ordem":ordem,"trabalhador":trabalhador,"ultima_execucao":prova,"fila":filas,"contagens":counts,
             "situacao_producao":trabalhador.get("situacao_producao"),
             "alerta":trabalhador.get("alerta"),
             "fonte_estado":"espelho_da_operacao_local",
            "ultima_persistencia":api.read(data/prod.PERSISTENCIA,prova if prova.get("estado")=="PERSISTIDA" else {}),
            "pasta_aprovacao":URL_REVISOES,
            "liberacao_gpu":controle.get("liberacao"),"manual_drive":"https://docs.google.com/document/d/CONFIGURAR_DRIVE_A5C246A7/edit",
            "intercambio":consulta.get("intercambio",{}),"episodios_da_fila":itens,"visual":consulta["visual"],"gpu":consulta["gpu"]}


def evoluir(resp,publico):
    if not resp.get("ordem") or resp["estado"] in {"SUPERADA","REJEITADA"}:
        return
    w=publico["trabalhador"]
    atual=publico["ordem"].get("id")
    if resp["estado"]=="CONCLUIDA":
        if (atual!=resp["ordem"] or publico["ordem"].get("ate")!="APROVACAO_AUDIOVISUAL"
            or w.get("estado")!="AGUARDA_APROVACAO_HUMANA" or w.get("ordem_execucao")!=atual):
            return
        resp.setdefault("retificacao",{"estado_anterior":"CONCLUIDA","motivo":"O marco de apresentação ainda aguarda decisão vinculada."})
    if atual!=resp["ordem"]:
        resp.update(estado="SUPERADA",ordem_atual=atual)
        return
    prova=publico.get("ultima_persistencia") or publico["ultima_execucao"]
    if prova.get("ordem")==atual and prova.get("estado")=="PERSISTIDA":
        resp["ultima_persistencia"]=prova
    if w.get("ordem_execucao")!=atual and w["estado"] not in {"TRABALHADOR_INATIVO","PAUSADO","SEM_ORDEM"}:
        return
    resp["fase"]=w["estado"]
    if w.get("motivo"):
        resp["motivo"]=w["motivo"]
    else:
        resp.pop("motivo",None)
    if w["estado"] in {"CHECKPOINT_ATINGIDO","TRABALHO_CONCLUIDO"}:
        resp["estado"]="CONCLUIDA"
    elif w["estado"]=="AGUARDA_APROVACAO_HUMANA":
        resp["estado"]="AGUARDA_APROVACAO_HUMANA"
    elif w["estado"]=="RENDERIZANDO" and w.get("prompt_id"):
        resp.update(estado="EM_EXECUCAO",execucao={"prompt_id":w["prompt_id"],"pid":w["pid"],"episodio":w["episodio"],"cena":w["cena"]})
    elif w["estado"] in {"ENVIO_INCERTO","BLOQUEADO","BLOQUEADO_MOTOR","BLOQUEADO_ROTEIRO","BLOQUEADO_MANIFESTO","EPISODIO_PAUSADO","TRABALHADOR_INATIVO"}:
        resp["estado"]="BLOQUEADA"
    elif w["estado"] in {"AGUARDA_REVISAO_EDITORIAL","AGUARDA_PREPARACAO_EDITORIAL","AGUARDA_REVISAO_SEQUENCIA","BLOQUEADO_DIRECAO_VISUAL","AGUARDA_MAPA_CONVERGENCIA"}:
        resp["estado"]="AGUARDA_CHATGPT"
    elif w["estado"] in {"AGUARDA_AUDITORIA_INTERNA","RECUPERANDO_AUDITORIA"}:
        resp["estado"]="AGUARDA_REVISAO_INTERNA"
    elif w["estado"]=="PAUSADO":
        resp["estado"]="PAUSADA"
    else:
        resp["estado"]="ACEITA"


def publicar(path, value):
    # Sobrescrever o conteúdo conserva o ID remoto de estado.txt e dos recibos.
    text=json.dumps(value,ensure_ascii=False)
    if path.is_file() and path.read_text(encoding="utf-8-sig")==text:
        return
    with path.open("w",encoding="utf-8",newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def atualizar_manual(data,pasta,reg):
    local=data/DOC
    remoto=pasta/DOC
    if not local.is_file() or not remoto.is_file():
        return
    novo=local.read_bytes()
    assinatura=hashlib.sha256(novo).hexdigest()
    if reg.get("manual_sha256")==assinatura:
        return
    atual=lote.sha(remoto)
    if atual==assinatura:
        reg["manual_sha256"]=assinatura
    elif atual==reg.get("manual_sha256"):
        with remoto.open("wb") as f:
            f.write(novo)
            f.flush()
            os.fsync(f.fileno())
        reg["manual_sha256"]=assinatura
    else:
        reg["manual_aviso"]="O manual do Drive tem edição externa. Conciliar antes de substituir."


def disponibilizar_revisoes(publico,pasta,api):
    destino=pasta/REVISOES
    for item in publico["episodios_da_fila"]:
        if not item.get("checkpoint"):
            continue
        try:
            if not destino.is_dir():
                raise ValueError("Pasta de aprovação indisponível no Drive.")
            ep=lote.episodio(item["id"])
            marco=lote.arquivo(lote.ROOT,item["checkpoint"],ep)
            base=marco.parent
            dados=api.read(marco)
            arquivos={}
            for k in ("prancha","audio"):
                fonte=lote.arquivo(base,dados[k],ep)
                nome=fonte.name if k=="prancha" else fonte.stem+"_"+dados["audio_sha256"][:12]+fonte.suffix
                alvo=destino/nome
                if not alvo.exists() or not lote.conferir_assinatura(alvo,dados[k+"_sha256"]):
                    lote.nova_copia(fonte,alvo,dados[k+"_sha256"])
                arquivos[k]=nome
            item["revisao_drive"]={"pasta":URL_REVISOES,**arquivos}
        except (ValueError,OSError,KeyError) as erro:
            item["erro_publicacao_revisao"]=str(erro)[:400]


def ciclo(data,api,pasta=PASTA):
    with api.locked(data/"projetos_exempla"):
        reg=api.read(data/REGISTRO,{})
        recibos=reg.setdefault("pedidos",{})
        try:
            estado = pasta/"estado.txt"
            if not estado.is_file():
                if not ISOLADO:
                    estado.stat()
                else:
                    from isolamento_validacao import espelho_vinculado
                    raiz = pasta.resolve()
                    if not pasta.is_dir() or raiz!=PASTA_DRIVE.resolve() or not (raiz.is_relative_to(ROOT) or espelho_vinculado(raiz)):
                        raise OSError("Pasta privada de estado indisponível ou sem vínculo com o perfil.")
            atualizar_manual(data,pasta,reg)
            ordens=[(m,p.name) for p in pasta.iterdir() if p.is_dir() and (m:=ORDEM.fullmatch(p.name))]
            for m,nome in sorted(ordens,key=lambda v:(v[0][2],v[1])):
                codigo=m[3]
                r=recibos.get(codigo)
                if r and (r.get("nome",nome)!=nome or r.get("acao")!=m[4]):
                    conflitos=r.setdefault("conflitos",[])
                    if nome not in conflitos:
                        conflitos.append(nome)
                        api.write(data/REGISTRO,reg)
                    continue
                if r and r["estado"]!="RECEBIDA":
                    continue
                if not r:
                    r={"id":codigo,"nome":nome,"acao":m[4],"estado":"RECEBIDA","recebida_em":api.utc(),"historico":[]}
                    recibos[codigo]=r
                    r["historico"].append({"estado":"RECEBIDA","quando":r["recebida_em"]})
                    api.write(data/REGISTRO,reg)
                publicar(pasta/("recibo-"+codigo+".txt"),r)
                try:
                    resposta=aplicar(m,data,api)
                except ValueError as erro:
                    resposta={"estado":"REJEITADA","motivo":str(erro)}
                r.update(**resposta,quando=api.utc())
                r["historico"].append({"estado":r["estado"],"quando":r["quando"]})
                api.write(data/REGISTRO,reg)
            publico=projetar(api.snapshot(data),api.canonical(data),data,api)
            disponibilizar_revisoes(publico,pasta,api)
            for codigo,r in recibos.items():
                antes=r["estado"]
                evoluir(r,publico)
                if antes!=r["estado"]:
                    r["quando"]=api.utc()
                    r.setdefault("historico",[]).append({"estado":r["estado"],"quando":r["quando"]})
                publicar(pasta/("recibo-"+codigo+".txt"),r)
            if reg.get("schema_publicado")!=2 or time.time()-reg.get("publicado_epoch",0)>=16:
                publico["confirmacao_nuvem"]="A hora acima identifica a amostra local. Confira sua atualidade lendo este arquivo no Drive."
                publicar(pasta/"estado.txt",publico)
                reg.update(ultimo_ok=api.utc(),revisao_publicada=publico["revisao"],publicado_epoch=time.time(),schema_publicado=2)
            reg["erro"]=None
            api.write(data/REGISTRO,reg)
        except (OSError,ValueError,RuntimeError,KeyError) as error:
            reg["erro"]=f"{type(error).__name__}: {error}"[:600]
            api.write(data/REGISTRO,reg)


def conexao(data,api):
    r=api.read(data/REGISTRO,{})
    return {k:r.get(k) for k in ("ultimo_ok","erro")}


@contextmanager
def exclusivo(path):
    with path.open("a+b") as f:
        if not path.stat().st_size:
            f.write(b"0")
            f.flush()
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)


def retomar_local(data,api):
    with api.locked(data):
        if not api.read(data/prod.ORDEM,{}):
            canon=api.canonical(data)
            ids=elegiveis(canon)
            if ids and LOTE in canon.get("tarefas_operacionais",{}):
                agora=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                ordem={"id":"painel-"+agora,"instante":agora,"origem":"painel","episodios":ids,
                       "ate":"APROVACAO_AUDIOVISUAL","checkpoint":"APROVACAO_AUDIOVISUAL","tarefa":LOTE}
                api.write(data/prod.ORDEM,ordem)
    assegurar(data,api)


def assegurar(data,api):
    if (data/"encerramento_sessao.json").is_file(): return
    if prod.vivo(api.read(data/prod.PONTE,{}),30):
        return
    with api.locked(data/"iniciar_ponte"):
        if prod.vivo(api.read(data/prod.PONTE,{}),30):
            return
        script=Path(__file__).with_name("controle_operador.py")
        with (data/"servico_producao.log").open("ab") as log:
            subprocess.Popen([sys.executable,"-B","-u",str(script),"servir"],cwd=script.parent,
                             stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)


def servir(data,api):
    with exclusivo(data/"ponte_producao.lock") as acquired:
        if not acquired:
            return
        worker=None
        auditor=None
        from intercambio_estudio import ciclo as intercambiar
        next_motor=0
        proxima_caixa=0
        fontes = [Path(__file__), Path(api.__file__), Path(prod.__file__), Path(lote.__file__),Path(auditoria_de_cena.__file__)]
        versao = [p.stat().st_mtime_ns for p in fontes]
        while True:
            if (data/"encerramento_sessao.json").is_file():
                if worker and worker.is_alive(): worker.join(2)
                if auditor and auditor.is_alive(): auditor.join(2)
                if (worker and worker.is_alive()) or (auditor and auditor.is_alive()): continue
                api.try_release(data)
                with api.locked(data):
                    pedido=api.read(data/"encerramento_sessao.json",{})
                    if not pedido: continue
                    api.write(data/"recibo_encerramento.json",{**pedido,"estado":"ENCERRADA","pid":os.getpid(),"fim":api.utc(),
                              "tentativa_final":api.read(data/prod.PASSO,{})})
                return
            if [p.stat().st_mtime_ns for p in fontes] != versao and api.read(data/prod.PASSO,{}).get("estado") not in {"ENVIO_INICIADO","ACEITA_PELO_MOTOR"}:
                with (data/"servico_producao.log").open("ab") as log:
                    subprocess.Popen([sys.executable,"-B","-u",api.__file__,"servir","--revezar"],
                                     cwd=Path(api.__file__).parent,stdout=log,stderr=subprocess.STDOUT,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
                return
            api.write(data/prod.PONTE,{"pid":os.getpid(),"epoch":time.time(),"quando":api.utc()})
            if worker is None or not worker.is_alive():
                worker=Thread(target=prod.trabalhar,args=(data,api),daemon=True)
                worker.start()
            if auditor is None or not auditor.is_alive():
                auditor=Thread(target=auditoria_de_cena.acompanhar,args=(data,api),daemon=True)
                auditor.start()
            try:
                if not api.control(data)["pausado"] and time.time()>=next_motor:
                    next_motor=time.time()+60
                    api.iniciar_motor(data)
                if api.control(data)["pausado"]:
                    api.try_release(data)
            except (OSError,ValueError,RuntimeError,KeyError) as error:
                print(api.utc(),"motor",type(error).__name__,str(error)[:500],flush=True)
            try:
                if time.monotonic()>=proxima_caixa:
                    proxima_caixa=time.monotonic()+15
                    intercambiar(data,PASTA)
            except (OSError,ValueError,RuntimeError,KeyError) as error:
                print(api.utc(),"intercâmbio",type(error).__name__,str(error)[:500],flush=True)
            try:
                ciclo(data,api)
            except (OSError,ValueError,RuntimeError,KeyError) as error:
                print(api.utc(),type(error).__name__,str(error)[:500],flush=True)
            time.sleep(4)

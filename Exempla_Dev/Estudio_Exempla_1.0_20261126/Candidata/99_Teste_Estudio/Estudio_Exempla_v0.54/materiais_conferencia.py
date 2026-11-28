"""Identifica a demanda a partir da cena real, com referências e escopo por arquivo."""
import hashlib
import mimetypes
import re
from pathlib import Path
import lote_audiovisual as lote
import auditoria_de_cena as auditoria
from caixa_producao import digest

def arq(ep, path, role):
    p=lote.arquivo(ep,path,ep)
    return {"papel":role,"caminho":p.relative_to(ep).as_posix(),"sha256":lote.sha(p)}
def trecho_dossie(ep, code, cena):
    arquivo=lote.arquivo(ep,"01_Dossie de Producao/"+code+"_Dossie-de-Producao_CANDIDATO.md",ep)
    texto=arquivo.read_text(encoding="utf-8-sig")
    tabelas={"cena":{}, "batida":{}}
    cabecalho=[]
    for linha in texto.splitlines():
        if not linha.lstrip().startswith("|"):
            cabecalho=[]
            continue
        campos=[p.strip() for p in re.split(r"(?<!\\)\|",linha.strip().strip("|"))]
        if not campos[0].isdigit():
            if campos[0].casefold() in tabelas: cabecalho=[c.casefold() for c in campos]
            elif not re.fullmatch(r"[-: ]+",campos[0]): cabecalho=[]
            continue
        if cabecalho and len(campos)==len(cabecalho):
            tabelas[cabecalho[0]][int(campos[0])]=(dict(zip(cabecalho,campos)),linha.strip())
    mapa,linha_cena=tabelas["cena"].get(int(cena),({},""))
    linhas=[linha_cena] if linha_cena else []
    batida=mapa.get("batida","")
    if batida.isdigit() and int(batida) in tabelas["batida"]:
        linhas.append(tabelas["batida"][int(batida)][1])
    return "\n".join(linhas)[:4000],arq(ep,arquivo,"dossie")
def cena_real(code, cena, api):
    ep, ctrl, _, rows=lote.dados(code)
    row=next(r for r in rows if r["cena"]==cena)
    tag=f'{code}_CENA{cena}_{row["estado"].split("_")[0]}'
    execfile=ctrl/(tag+"_EXECUCAO.json")
    job=api.read(execfile)
    raw,ref=auditoria.conferir_entradas(job,ep)
    if job["episodio"]!=code or job["cena"]!=cena or job["nome"]!=tag:
        raise ValueError("Identidade do recibo não corresponde à cena.")
    hist=auditoria.historico(ctrl,tag,api,job)
    report=hist[-1] if hist else {}
    dossie,doc=trecho_dossie(ep,code,cena)
    files=[arq(ep,raw,"imagem"),arq(ep,ref,"referencia"),arq(ep,execfile,"execucao"),doc]
    for index,role in [(int(cena)-1,"cena_anterior"),(int(cena)+1,"cena_seguinte")]:
        if 1<=index<=len(rows) and rows[index-1]["arquivo_candidato"]:
            files.append(arq(ep,ctrl/rows[index-1]["arquivo_candidato"],role))
    if report.get("numero"):
        path=ctrl/(tag+("_OBSERVACAO_LOCAL.json" if report.get("legado") else f'_AUDITORIA_A{report["numero"]:03}_RESULTADO.json'))
        if path.is_file(): files.append(arq(ep,path,"parecer_local"))
    return {"episodio":code,"cena":cena,"etapa":"AUDITORIA_VISUAL","responsavel":"CHATGPT",
            "classes_retrabalho":["ESTRUTURAL","SEMANTICA","ESTETICA","FERRAMENTA"],
            "instrucao_retrabalho":"Ao retrabalhar, indique classe, estrategia, prompt_correcao e a referência pelo caminho e SHA. Duas tentativas da mesma estratégia exigem outra direção.",
            "tentativa":job["tentativa"],"prompt_id":job["prompt_id"],"pedido":job["prompt"],
            "prompt_sha256":hashlib.sha256(job["prompt"].encode("utf-8")).hexdigest(),
            "dossie_cena":dossie,"arquivos":files,"linha_sha256":digest(row),
            "motivo":report.get("tipo_erro") or "CONFERENCIA_SEMANTICA",
            "tentativas_anteriores":len(hist),"parecer":report.get("observacoes"),"erro_avaliador":report.get("erro"),
            "acao_esperada":"Examinar os pixels, pedido, dossiê e referências. Registrar candidata interna ou retrabalho com correção executável."}

def material_roteiro(code, entry):
    ep = lote.episodio(code)
    p = lote.arquivo(lote.ROOT, entry["caminho_relativo"], lote.ROOT)
    if not (p.is_relative_to(ep) or p.is_relative_to(lote.ROOT / "99_Work")):
        raise ValueError("O roteiro não pertence à área editorial.")
    if not p.name.startswith(code + "_") or p.suffix.lower() not in {".md", ".txt"}:
        raise ValueError("Identidade do arquivo de roteiro divergente.")
    if not lote.conferir_assinatura(p, entry["checksum"]):
        raise ValueError("O roteiro diverge da versão submetida.")
    return p

def portao_roteiro(code, state):
    candidates = [x for x in state.get("artefatos", []) if x.get("tipo") == "ROTEIRO_CANDIDATO"]
    if not candidates:
        raise ValueError("Falta uma versão registrada do roteiro narrado.")
    entry = candidates[-1]
    p = material_roteiro(code, entry)
    if lote.sha(p)!=entry["checksum"]: raise ValueError("O roteiro submetido foi alterado.")
    return {"episodio":code, "cena":None, "etapa":"SCRIPT_APPROVAL", "responsavel":"RENATO",
            "titulo":state.get("titulo", code), "motivo":"O roteiro narrado aguarda sua decisão.",
            "checkpoint_sha256":entry["checksum"], "arquivos":[{"papel":"roteiro_candidato",
            "caminho":p.relative_to(lote.ROOT).as_posix(), "sha256":entry["checksum"], "base":"roteiro_registrado"}],
            "acao_esperada":"Ler o texto integral e decidir sobre esta versão do roteiro.",
            "alcance":"Roteiro narrado desta versão.", "tentado":"O Estúdio conferiu o arquivo com o registro editorial."}

def portao(code, api, *, leitura_integral=False):
    ep,ctrl,mf,rows=lote.dados(code)
    dest=ctrl/(code+"_CHECKPOINT_AUDIOVISUAL.json")
    cp=api.read(dest)
    if cp["episodio"]!=code or cp["manifesto_sha256"]!=lote.sha(mf):
        raise ValueError("Manifesto divergente do checkpoint.")
    if cp.get("estado")!="AGUARDA_APROVACAO_AUDIOVISUAL" or not cp.get("revisao_interna"):
        raise ValueError("Revisão interna de sequência ausente.")
    if [x["cena"] for x in cp["cenas"]]!=[r["cena"] for r in rows]:
        raise ValueError("Sequência de cenas alterada.")
    def confere(path, esperado):
        return lote.sha(path)==esperado if leitura_integral else lote.conferir_assinatura(path,esperado)
    files=[]
    for k in ("prancha","audio","roteiro","dossie"):
        p=lote.arquivo(ctrl,cp[k],ep)
        if not confere(p,cp[k+"_sha256"]): raise ValueError("Material alterado: "+k)
        files.append({"papel":k,"caminho":p.relative_to(ep).as_posix(),"sha256":cp[k+"_sha256"]})
    for r,c in zip(rows,cp["cenas"]):
        cand=lote.arquivo(ctrl,c["arquivo"],ep)
        if not r["arquivo_candidato"] or cand!=lote.arquivo(ctrl,r["arquivo_candidato"],ep) or not confere(cand,c["sha256"]):
            raise ValueError("Imagem alterada: "+c["cena"])
    return {"episodio":code,"cena":None,"etapa":"AUDIOVISUAL_APPROVAL","responsavel":"RENATO",
            "titulo":cp["titulo"],"checkpoint_sha256":lote.sha(dest),"manifesto_sha256":cp["manifesto_sha256"],
            "arquivos":files+[arq(ep,dest,"checkpoint")],"cenas":len(rows),"duracao":cp["duracao_mp3_segundos"],
            "motivo":"Prancha e narração disponíveis para decisão audiovisual individual.",
            "tentado":cp["revisao_interna"],"acao_esperada":"Examinar a prancha e ouvir o MP3. Aprovar o conjunto ou indicar ajustes.",
            "alcance":"Imagens e narração desta versão. Publicação requer autorização própria."}

def pendencia(code, etapa, motivo, arquivos, cena=None):
    return {"episodio":code,"cena":cena,"etapa":etapa,"responsavel":"CHATGPT","motivo":motivo,
            "arquivos":arquivos,"acao_esperada":"Conferir a pendência e devolver orientação executável dentro da ordem."}

def localizar_material(req, part):
    if part.get("base")=="roteiro_registrado" and req["etapa"]=="SCRIPT_APPROVAL":
        return material_roteiro(req["episodio"], {"caminho_relativo":part["caminho"],"checksum":part["sha256"]})
    ep=lote.episodio(req["episodio"])
    source=lote.arquivo(ep,part["caminho"],ep)
    if not lote.conferir_assinatura(source,part["sha256"]):
        raise ValueError("Material divergente: "+part["papel"])
    return source

def pacote_da_demanda(item, versao):
    from caixa_producao import Caixa, normal
    Caixa.vigente(item["corpo"])
    if item["versao"]!=versao or item["estado"] in {"SUPERADA","ARQUIVADA"}:
        raise ValueError("Demanda desatualizada.")
    docs=[]
    for part in item["corpo"].get("arquivos",[]):
        path=localizar_material(item["corpo"],part)
        mime=mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        docs.append({"papel":part["papel"],"sha256":part["sha256"],"nome":path.name,
                     "mime":mime,"bytes":path.stat().st_size,"local":str(path)})
    return {"id":item["id"],"versao":versao,"assinavel":normal(item["corpo"]),"materiais":docs}

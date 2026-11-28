"""Manifestos, planos de cena e registro recuperável no lote audiovisual em produção."""
import csv
from functools import lru_cache
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile
from ambiente_execucao import PERFIL, validar_area
from persistencia_arquivos import publicar_temporario

ROOT = Path(__file__).resolve().parents[2]
validar_area(ROOT)
PRODUCAO = ROOT / "01_Episódios em Produção"
LOTE = PERFIL.get("lote_audiovisual", "LOTE_AUDIOVISUAL")
if not re.fullmatch(r"[A-Za-z0-9_-]+", LOTE):
    raise ValueError("Nome do lote inválido no perfil.")
from perfil_recursos import perfil, recurso
MODELO = recurso("workflow", "recursos/workflow.json")
EP = re.compile(r"EP[0-9]{3}")


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=4096)
def sha_verificado(path, tamanho, alteracao_ns, identidade):
    return sha(path)


def conferir_assinatura(path, esperado):
    info=path.stat()
    return sha_verificado(path,info.st_size,info.st_mtime_ns,info.st_ino)==esperado


def episodio(code):
    if not EP.fullmatch(code):
        raise ValueError("Código de episódio inválido.")
    dirs = [p for p in PRODUCAO.glob(code + "_*") if p.is_dir()]
    if len(dirs) != 1:
        raise ValueError("Pasta do episódio ausente ou ambígua: " + code)
    return dirs[0]


def dados(code):
    ep = episodio(code)
    ctrl = ep / "99_Work/01_Controle"
    mf = ctrl / (code + "_MANIFESTO-DE-CENAS.csv")
    content = mf.read_bytes()
    rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig")), delimiter=";"))
    if not rows or [r["cena"] for r in rows] != [f"{i:02}" for i in range(1, len(rows)+1)]:
        raise ValueError("Numeração inválida no manifesto de " + code)
    return ep, ctrl, mf, rows


def arquivo(base, rel, limite):
    p = (base / rel).resolve()
    if not p.is_relative_to(limite.resolve()) or not p.is_file():
        raise ValueError("Arquivo ausente ou fora do episódio: " + str(rel))
    return p


def progresso(code):
    ep, ctrl, mf, rows = dados(code)
    abertas, brutas = [], []
    for r in rows:
        if r["arquivo_candidato"]:
            arquivo(ctrl, r["arquivo_candidato"], ep)
        else:
            abertas.append(r["cena"])
            if r["auditoria"] == "AGUARDA_AUDITORIA_INTERNA":
                arquivo(ctrl, r["arquivo_bruto"], ep)
                brutas.append(r["cena"])
    check = ctrl / (code + "_CHECKPOINT_AUDIOVISUAL.json")
    sig = sha(mf)
    marco = None
    if not abertas and check.is_file():
        index = json.loads(check.read_text(encoding="utf-8-sig"))
        if index.get("manifesto_sha256") == sig and index.get("estado")=="AGUARDA_APROVACAO_AUDIOVISUAL":
            partes=[(index[k],index[k+"_sha256"]) for k in ("prancha","audio","roteiro","dossie")]
            arquivos=[(r["arquivo"],r["sha256"]) for r in index["cenas"]]
            if ([r["cena"] for r in index["cenas"]]==[r["cena"] for r in rows] and
                    all(conferir_assinatura(arquivo(ctrl,n,ep),s) for n,s in partes+arquivos)):
                marco = str(check.relative_to(ROOT))
    if marco:
        etapa="AGUARDA_APROVACAO_AUDIOVISUAL"
    elif not abertas:
        etapa="AGUARDA_REVISAO_SEQUENCIA"
    elif brutas:
        etapa="AGUARDA_AUDITORIA_INTERNA"
    else:
        etapa="CENAS_EM_PREPARACAO"
    return {"etapa_producao":etapa,"cenas": len(rows), "candidatas": len(rows)-len(abertas), "abertas": abertas,
            "brutas_para_auditoria": brutas, "manifesto_sha256": sig, "checkpoint": marco}


def nova_copia(source, target, expected):
    if target.exists():
        if sha(target) != expected:
            raise ValueError("Conflito de conteúdo em " + str(target))
        return
    fd, tmp = tempfile.mkstemp(prefix=target.stem + ".", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as out, source.open("rb") as src:
            shutil.copyfileobj(src, out)
            out.flush()
            os.fsync(out.fileno())
        if sha(Path(tmp)) != expected:
            raise ValueError("Hash divergente na cópia.")
        try:
            publicar_temporario(tmp, target, substituir=False)
        except FileExistsError:
            if sha(target) != expected:
                raise
    finally:
        Path(tmp).unlink(missing_ok=True)


def linha(mf, anterior, nova, backup):
    content = mf.read_bytes()
    text = content.decode("utf-8-sig")
    lines = text.splitlines(keepends=True)
    matches = [i for i,x in enumerate(lines) if x.startswith(anterior["cena"]+";")]
    if len(matches) != 1:
        raise ValueError("Cena ambígua.")
    idx = matches[0]
    atual = next(csv.DictReader([lines[0], lines[idx]], delimiter=";"))
    if atual == nova:
        return
    if atual != anterior:
        raise ValueError("Linha alterada externamente. Conferência necessária.")
    old = hashlib.sha256(content).hexdigest()
    nova_copia(mf, backup, old)
    end = "\r\n" if lines[idx].endswith("\r\n") else "\n"
    output = io.StringIO(newline="")
    csv.DictWriter(output, fieldnames=list(atual), delimiter=";", lineterminator=end).writerow(nova)
    lines[idx] = output.getvalue()
    enc = "utf-8-sig" if content.startswith(b"\xef\xbb\xbf") else "utf-8"
    fd, tmp = tempfile.mkstemp(dir=mf.parent, prefix=mf.stem+".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write("".join(lines).encode(enc))
            f.flush()
            os.fsync(f.fileno())
        if sha(mf) != old:
            raise ValueError("Manifesto alterado durante a inscrição.")
        os.replace(tmp, mf)
    finally:
        Path(tmp).unlink(missing_ok=True)


def png(path):
    with path.open("rb") as f:
        header = f.read(33)
    if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("A saída não é PNG.")
    w, h, depth, color = struct.unpack(">IIBB", header[16:26])
    if w*16 != h*9 or depth != 8 or color != 2:
        raise ValueError("A saída diverge de PNG RGB vertical 9:16.")
    return w, h


def plano(code, cena):
    ep, ctrl, mf, rows = dados(code)
    row = next(r for r in rows if r["cena"] == cena)
    if row["arquivo_candidato"] or row["master"]:
        raise ValueError("Cena já possui candidata ou master.")
    catalogo = ctrl / (code + "_PLANOS-DE-RETOMADA.json")
    refs = json.loads(catalogo.read_text(encoding="utf-8-sig")) if catalogo.is_file() else {}
    regra = refs.get(cena)
    if regra and regra.get("situacao")=="EXIGE_NOVA_ESTRATEGIA":
        raise ValueError("A estratégia da cena "+cena+" atingiu duas tentativas. Solicite outra direção.")
    if not regra or regra.get("estado_anterior") != row["estado"]:
        raise ValueError("Falta direção de retrabalho atual para a cena " + cena)
    ref = arquivo(ep, regra["referencia"], ep)
    if sha(ref) != regra["referencia_sha256"]:
        raise ValueError("A referência visual foi alterada.")
    name = f'{code}_CENA{cena}_{regra["tentativa"]}'
    if not re.fullmatch(code + r"_CENA[0-9]{2}_T[0-9]{2,3}", name):
        raise ValueError("Identificador de tentativa inválido.")
    for path in ((ep / "99_Work/02_Visual/Brutas").glob(name + "_*")):
        raise ValueError("A tentativa já possui arquivo. Conciliar antes de reenviar: " + path.name)
    return {**regra, "episodio": code, "cena": cena, "nome": name, "linha_anterior": row,
            "manifesto_envio": sha(mf), "referencia": str(ref.relative_to(ROOT))}


def conferir_roteiro(code, canonico):
    ep=canonico["episodios"][code]
    decisoes=[g for g in ep.get("aprovacoes",[]) if g.get("gate")=="SCRIPT_APPROVAL"]
    humanas=[g for g in ep.get("aprovacoes",[]) if g.get("gate")=="AUDIOVISUAL_APPROVAL"]
    if not decisoes or decisoes[-1].get("resultado")!="APROVADO":
        raise ValueError("Falta aprovação humana vigente do roteiro.")
    if humanas and humanas[-1].get("resultado")=="APROVADO":
        raise ValueError("Episódio com aprovação audiovisual humana; alteração automática bloqueada.")
    itens=[a for a in ep.get("artefatos",[]) if a.get("tipo")=="ROTEIRO_APROVADO" and a.get("status")=="APROVADO"]
    if not itens or not itens[-1].get("checksum"):
        raise ValueError("Falta a impressão digital do roteiro aprovado para "+code)
    item=itens[-1]
    path=arquivo(ROOT,item["caminho_relativo"],episodio(code))
    if sha(path)!=item["checksum"]:
        raise ValueError("O texto em disco diverge do roteiro aprovado de "+code)
    return path


def workflow(job, data):
    esperado = perfil().get("recursos",{}).get("workflow_sha256")
    if not esperado or not MODELO.is_file() or sha(MODELO) != esperado:
        raise ValueError("Workflow do perfil indisponível ou com SHA-256 divergente.")
    source = arquivo(ROOT, job["referencia"], episodio(job["episodio"]))
    basename = "EXEMPLA_REF_" + job["referencia_sha256"] + ".png"
    nova_copia(source, data / "ComfyUI/input" / basename, job["referencia_sha256"])
    graph = json.loads(MODELO.read_text(encoding="utf-8-sig"))
    graph["1020"]["inputs"]["image"] = basename
    graph["1003"]["inputs"]["text"] = ("One full-frame vertical 9:16 adult historical painting, "
            "matte pigment, visible fine brushwork and natural anatomy. " + job["prompt"])
    graph["1007"]["inputs"]["noise_seed"] = int(hashlib.sha256(job["nome"].encode()).hexdigest()[:12], 16)
    graph["1010"]["inputs"]["filename_prefix"] = job["nome"]
    return graph


def guardar(data, api, job, output):
    code, nome = job["episodio"], job["nome"]
    ep, ctrl, mf, rows = dados(code)
    visual = ep / "99_Work/02_Visual"
    sig = sha(output)
    width, height = png(output)
    raw = visual / "Brutas" / (nome + "_BRUTA.png")
    nova_copia(output, raw, sig)
    anterior = job["linha_anterior"]
    atual = {**anterior, "estado": job["tentativa"]+"_BRUTA_PARA_AUDITORIA",
             "arquivo_bruto": "../02_Visual/Brutas/"+raw.name,
             "auditoria": "AGUARDA_AUDITORIA_INTERNA", "observacao": "CONFERIR_ACAO_E_CONTINUIDADE"}
    with api.locked(ctrl):
        linha(mf, anterior, atual, ctrl/(nome+"_MANIFESTO_ANTES.csv"))
        record = {**job, "arquivo": str(raw.relative_to(ROOT)), "sha256": sig,
                  "dimensoes": [width,height], "manifesto_persistido": sha(mf), "persistida_em": api.utc()}
        path = ctrl/(nome+"_EXECUCAO.json")
        if not path.exists():
            api.write(path, record)
        return api.read(path)


def parecer(code, cena, tentativa, destino, texto, api):
    if destino not in {"CANDIDATA","REPROVADA"} or len(texto.strip()) < 25:
        raise ValueError("Parecer interno sem justificativa.")
    ep, ctrl, mf, rows = dados(code)
    nome = code + "_CENA" + cena + "_" + tentativa
    if not re.fullmatch(r"EP[0-9]{3}_CENA[0-9]{2}_T[0-9]{2,3}", nome):
        raise ValueError("Cena/tentativa inválida.")
    job = api.read(ctrl / (nome+"_EXECUCAO.json"))
    raw = arquivo(ROOT, job["arquivo"], ep)
    if sha(raw) != job["sha256"]:
        raise ValueError("A bruta mudou desde o recibo.")
    visual = ep / "99_Work/02_Visual"
    rel = "../02_Visual/Brutas/"+raw.name
    anterior = {**job["linha_anterior"],"estado":tentativa+"_BRUTA_PARA_AUDITORIA",
                "arquivo_bruto":rel,"auditoria":"AGUARDA_AUDITORIA_INTERNA","observacao":"CONFERIR_ACAO_E_CONTINUIDADE"}
    candidate = visual/"Candidatas"/(nome+"_CANDIDATA.png")
    ok = destino == "CANDIDATA"
    atual = {**anterior,"estado":tentativa+("_CANDIDATA_INTERNA" if ok else "_REPROVADA"),
             "arquivo_candidato":"../02_Visual/Candidatas/"+candidate.name if ok else "",
             "auditoria":"REVISADA_INTERNA" if ok else "REPROVADA_INTERNA","observacao":texto.strip()}
    with api.locked(ctrl):
        _, _, _, fresh = dados(code)
        if next(r for r in fresh if r["cena"] == cena) not in (anterior, atual):
            raise ValueError("Manifesto diverge da tentativa em revisão.")
        audit = visual/(nome+"_AUDITORIA.md")
        msg = (f"# {code} · cena {cena} · {tentativa}\n\n{texto.strip()}\n\n"
               f"Decisão interna {destino}. Execução {job['prompt_id']}. SHA-256 {job['sha256']}.\n")
        if audit.exists():
            if audit.read_text(encoding="utf-8") != msg:
                raise ValueError("Parecer anterior divergente.")
        else:
            with audit.open("x", encoding="utf-8", newline="\n") as f:
                f.write(msg)
        if ok:
            nova_copia(raw, candidate, job["sha256"])
        linha(mf, anterior, atual, ctrl/(nome+"_MANIFESTO_ANTES_PARECER.csv"))
        hist = ctrl/(code+"_REGISTRO-DE-TENTATIVAS.md")
        if job["prompt_id"] not in hist.read_text(encoding="utf-8-sig"):
            with hist.open("a", encoding="utf-8") as f:
                f.write(f"\n## {api.utc()} · {nome}\n\n{texto.strip()} Execução {job['prompt_id']}. {audit.name}\n")
    return sha(mf)

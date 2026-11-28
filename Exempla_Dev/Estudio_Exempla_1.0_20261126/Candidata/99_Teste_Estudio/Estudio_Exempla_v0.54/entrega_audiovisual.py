"""Convergência e entrega audiovisual com arquivos, ordem e decisão vinculados.

A origem de uma decisão real é o serviço de controle. O plano é apenas editorial.
A saída canônica é instalada a partir de uma edição imutável e recuperável.
"""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

import tentativas_workers as tentativas
from perfil_recursos import APP, ROOT as PROJETO, perfil, recurso
INTEGRACAO = PROJETO / "Exempla_Dev/Integracao_Motor_Visual_v1_20261106"
ESTAGIOS_FINAIS = {"CONVERGENCIA_FINAL", "EXPORTACAO", "EMPACOTAMENTO", "PACOTE_FINAL", "ENTREGA", "FINALIZADO"}
LIMITE_ZIP = 180_000_000
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for data in iter(lambda: f.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def ler(path):
    return Path(path).read_text(encoding="utf-8-sig")


def dados(path):
    return json.loads(ler(path))


def gravar(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


from validacao_entrega import conferir_conteudo, conferir_documentos


def media():
    local = str(APP / "motor_v21" if (APP / "motor_v21").is_dir() else INTEGRACAO / "Distribuicao_Operacional")
    if local not in sys.path:
        sys.path.append(local)
    import pipeline_media
    return pipeline_media


def imagem(operation, work, **args):
    """O lançador usa Python 3.10; o interpretador do ComfyUI já inclui Pillow."""
    try:
        import PIL
    except ImportError:
        dependency = Path(media().__file__)
        python = recurso("python_imagem", sys.executable)
        if not python.is_file():
            raise RuntimeError("Interpretador de imagens indisponível.")
        with tempfile.TemporaryDirectory(dir=work, prefix="_imagem_") as tmp:
            request, result = Path(tmp) / "pedido.json", Path(tmp) / "retorno.json"
            payload = {k: [str(p) for p in v] if isinstance(v, list) else str(v) for k, v in args.items()}
            gravar(request, {"operation": operation, "result": str(result), **payload})
            rodar([python, "-B", dependency, request])
            return dados(result)
    return media().master(args["source"], args["target"]) if operation == "master" else media().contact_sheet(args["sources"], args["target"])


def dentro(root, path):
    path = Path(path).resolve()
    if not path.is_relative_to(Path(root).resolve()) or path == Path(root).resolve():
        raise ValueError("Caminho fora da área do episódio: " + str(path))
    return path


def vinculo(base, root, name, expected):
    if not isinstance(name, str) or Path(name).is_absolute() or not re.fullmatch("[a-f0-9]{64}", str(expected)):
        raise ValueError("Vínculo de arquivo malformado.")
    path = dentro(root, Path(base) / name)
    if not path.is_file() or sha(path) != expected:
        raise ValueError("Arquivo ausente ou diferente da versão examinada: " + name)
    return path


@contextlib.contextmanager
def exclusivo(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if stream.seek(0, 2) == 0:
            stream.write(b"x")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def rodar(command, *, cwd=None, timeout=1800):
    result = subprocess.run([str(x) for x in command], cwd=cwd, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=timeout, creationflags=FLAGS)
    if result.returncode:
        raise RuntimeError(Path(command[0]).name + ": " + result.stderr.decode("utf-8", "replace")[-1500:])
    return result


def plano_de_previa(ep, ensaio=False):
    """Lê os cortes previstos do dossiê vinculado. Este plano serve apenas à prévia."""
    ep = Path(ep).resolve()
    code = ep.name if ensaio else ep.name.split("_", 1)[0]
    ctrl = ep / "99_Work/01_Controle"
    checkpoint = ctrl / (code + "_CHECKPOINT_AUDIOVISUAL.json")
    cp_bytes = checkpoint.read_bytes()
    cp = json.loads(cp_bytes.decode("utf-8-sig"))
    dossier = vinculo(ctrl, ep, cp["dossie"], cp["dossie_sha256"])
    lines = ler(dossier).splitlines()
    headings = [i for i, line in enumerate(lines) if re.match(r"^##\s+(?:\d+\.\s*)?Mapa de montagem\b", line, re.I)]
    if len(headings) != 1:
        raise ValueError("Mapa de montagem ausente ou ambíguo no dossiê apresentado.")
    header, result = [], []
    for line in lines[headings[0]+1:]:
        if line.startswith("## "):
            break
        if not line.startswith("|"):
            continue
        fields = [v.strip() for v in line.strip().strip("|").split("|")]
        if fields[0].casefold() == "cena":
            if header:
                raise ValueError("Mais de uma tabela de cenas no mapa.")
            header = [s.casefold() for s in fields]
            continue
        if not header or not re.fullmatch(r"\d+", fields[0]):
            continue
        columns = [i for i, name in enumerate(header) if name.startswith("intervalo ")]
        if len(columns) != 1 or len(fields) != len(header):
            raise ValueError("O intervalo previsto da cena não é inequívoco.")
        bounds = re.fullmatch(r"(\d+(?:[,.]\d+)?)\s*[-–—]\s*(\d+(?:[,.]\d+)?)", fields[columns[0]])
        if not bounds:
            raise ValueError("Linha de cena sem intervalo numérico no dossiê.")
        start = round(float(bounds[1].replace(",", "."))*1000)
        end = round(float(bounds[2].replace(",", "."))*1000)
        if end <= start or (result and start < result[-1]["previa_inicio_ms"]):
            raise ValueError("Cortes previstos fora de ordem.")
        result.append({"n": int(fields[0]), "previa_inicio_ms": start})
    if len(result) != len(cp["cenas"]):
        raise ValueError("O mapa previsto não cobre as candidatas.")
    return {"checkpoint_sha256": hashlib.sha256(cp_bytes).hexdigest(), "cenas": result,
            "tipo": "TEMPOS_PROVISORIOS_DO_DOSSIE", "zip_solicitado": False}


def carregar(ep, plano, etapa, obter_decisao, ensaio):
    import csv
    ctrl = ep / "99_Work/01_Controle"
    if ensaio:
        if not ep.name.startswith("EP_FIXTURE_") or not (ep / "ENSAIO_ISOLADO.json").is_file():
            raise ValueError("Ensaios exigem episódio e marcador sintéticos.")
        if ep.is_relative_to(PROJETO / "01_Episódios em Produção") or ep.is_relative_to(PROJETO / "02_Episódios Publicados"):
            raise ValueError("Ensaio fora da área isolada.")
        if dados(ep / "ENSAIO_ISOLADO.json") != {"escopo": "FIXTURE", "episodio": ep.name}:
            raise ValueError("Marcador de teste divergente.")
        code, order_path = ep.name, ctrl / "ordem_ensaio.json"
    else:
        if ep.parent != PROJETO / "01_Episódios em Produção" or not re.fullmatch(r"EP\d{3}_.+", ep.name):
            raise ValueError("Episódio real fora do acervo em produção.")
        code = ep.name.split("_", 1)[0]
        control = PROJETO / perfil().get("dados","99_Work/01_Controle/Estudio")
        order_path = control / "ordem_audiovisual.json"
        state = dados(control / "estudio_exempla_estado.json")
        if dados(control / "controle_operador.json").get("pausado") is not False or state["episodios"][code].get("pausado"):
            raise ValueError("Pausa operacional ou do episódio.")
    order = dados(order_path)
    if code not in order.get("episodios", []) or not order.get("id"):
        raise ValueError("Episódio ausente da ordem vigente.")
    permitted = ESTAGIOS_FINAIS | ({"APROVACAO_AUDIOVISUAL", "PREVIA"} if etapa == "PREVIA" else set())
    if order.get("ate") not in permitted:
        raise ValueError("Alcance da ordem não autoriza a etapa " + etapa + ".")
    cp_path = ctrl / (code + "_CHECKPOINT_AUDIOVISUAL.json")
    cp_bytes = cp_path.read_bytes()
    cp = json.loads(cp_bytes.decode("utf-8-sig"))
    checkpoint_sha = hashlib.sha256(cp_bytes).hexdigest()
    if cp.get("episodio") != code or plano.get("checkpoint_sha256") != checkpoint_sha:
        raise ValueError("Plano ou checkpoint corresponde a outro material.")
    artifacts = {k: vinculo(ctrl, ep, cp[k], cp[k + "_sha256"]) for k in ("prancha", "audio", "roteiro", "dossie")}
    if artifacts["audio"].suffix.lower() != ".mp3":
        raise ValueError("O áudio apresentado no checkpoint deve ser o MP3 a entregar.")
    mf = ctrl / (code + "_MANIFESTO-DE-CENAS.csv")
    if sha(mf) != cp.get("manifesto_sha256"):
        raise ValueError("Manifesto mudou desde a revisão.")
    with mf.open(encoding="utf-8-sig", newline="") as stream:
        manifest_rows = list(csv.DictReader(stream, delimiter=";"))
    rows = cp.get("cenas", [])
    frames = [vinculo(ctrl, ep, row["arquivo"], row["sha256"]) for row in rows]
    for ix, (row, mrow) in enumerate(zip(rows, manifest_rows), 1):
        if row["cena"] != f"{ix:02}" or mrow["cena"] != row["cena"] or dentro(ep, ctrl / mrow["arquivo_candidato"]) != frames[ix-1]:
            raise ValueError("Ordem ou seleção visual diverge do manifesto.")
    if not 1 <= len(rows) <= 75 or len(manifest_rows) != len(rows) or len({r["sha256"] for r in rows}) != len(rows):
        raise ValueError("Sequência incompleta, duplicada ou fora do limite.")
    script = ler(artifacts["roteiro"]).strip()
    if script not in ler(artifacts["dossie"]):
        raise ValueError("O dossiê não conserva o texto integral do roteiro.")
    percurso = {}
    if not ensaio:
        import modos_producao as modos
        percurso = modos.obter(control,order["id"],code)
        if percurso:
            if modos.proximo(percurso)[0] != "PRONTO_PARA_CONVERGENCIA" or percurso["insumos"]["ROTEIRO"]["sha256"] != cp["roteiro_sha256"]:
                raise ValueError("O roteiro ou o percurso divergem da ordem desta montagem.")
    if not ensaio and not percurso:
        episode = state["episodios"][code]
        approvals = [x for x in episode.get("aprovacoes", []) if x.get("gate") == "SCRIPT_APPROVAL"]
        scripts = [x for x in episode.get("artefatos", []) if x.get("tipo") == "ROTEIRO_APROVADO" and x.get("status") == "APROVADO"]
        if not approvals or approvals[-1].get("resultado") != "APROVADO" or not scripts or scripts[-1].get("checksum") != cp["roteiro_sha256"]:
            raise ValueError("Roteiro divergente da aprovação canônica vigente.")
    scenes = plano.get("cenas", [])
    if [row.get("n") for row in scenes] != list(range(1, len(rows) + 1)):
        raise ValueError("O plano não corresponde à sequência apresentada.")
    if etapa == "ENTREGA" and any(not str(row.get(k, "")).strip() for row in scenes for k in ("action", "function", "prompt", "continuity")):
        raise ValueError("Mapa sem ação, função, prompt ou continuidade.")
    decision = None
    if etapa == "ENTREGA":
        if not callable(obter_decisao):
            raise ValueError("Decisão humana expressa ainda pendente.")
        decision = obter_decisao(code, checkpoint_sha)
        if not (isinstance(decision, dict) and decision.get("id") and decision.get("episodio") == code and
                decision.get("gate") == "AUDIOVISUAL_APPROVAL" and decision.get("resultado") == "APROVADO" and
                decision.get("origem") == ("FIXTURE" if ensaio else "OPERADOR") and
                decision.get("checkpoint_sha256") == checkpoint_sha and str(decision.get("declaracao", "")).strip()):
            raise ValueError("Decisão ausente, revogada ou referente a outros arquivos.")
        pub = plano.get("publicacao", {})
        artifacts["publicacao"] = vinculo(ep, ep, pub.get("arquivo"), pub.get("sha256"))
        if not ensaio:
            conferir_documentos(ler(artifacts["dossie"]),ler(artifacts["publicacao"]))
    return code, checkpoint_sha, order["id"], artifacts, frames, decision


def ferramentas():
    config = dados(recurso("processamento", INTEGRACAO / "Estado_Operacao_Local/processamento_config.json"))
    ff = shutil.which(config.get("ffmpeg", "ffmpeg"))
    probe = shutil.which(config.get("ffprobe", "ffprobe"))
    if not ff or not probe:
        raise RuntimeError("FFmpeg ou FFprobe indisponível.")
    return config, ff, probe


def duracao_pcm(ffmpeg, mp3, dest):
    rodar([ffmpeg, "-hide_banner", "-loglevel", "error", "-n", "-i", mp3,
           "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", dest])
    return media().pcm_silences(dest)


def alinhar(config, ffmpeg, audio, roteiro, evidence):
    """Conserva cada envio e recupera a saída previamente concluída quando íntegra."""
    cli, model = Path(config["whisper_cli"]), Path(config["whisper_model"])
    if sha(cli) != config.get("whisper_cli_sha256") or sha(model) != config.get("whisper_model_sha256"):
        raise ValueError("O modelo ou o executável de alinhamento divergem das assinaturas.")
    evidence.mkdir(parents=True, exist_ok=True)
    wav, raw_file = evidence / "voz.wav", evidence / "reconhecimento.json"
    status = evidence / "execucao.json"
    signature = {"audio": sha(audio), "roteiro": sha(roteiro), "modelo": sha(model), "executavel": sha(cli)}
    diario = PROJETO / perfil().get("dados","99_Work/01_Controle/Estudio") if (PROJETO/"perfil_estudio.json").is_file() else evidence.parent
    token = hashlib.sha256(json.dumps([str(evidence),signature],sort_keys=True).encode()).hexdigest()
    tentativas.registrar(diario,"ALINHAMENTO",token,"ADMITIDA",signature)
    before = dados(status) if status.exists() else {}
    if before and before.get("entradas") != signature:
        raise ValueError("Reconciliação de alinhamento exige as mesmas entradas.")
    if not wav.exists():
        duracao_pcm(ffmpeg, audio, wav)
    if before.get("pcm") and sha(wav) != before["pcm"]:
        raise ValueError("PCM de análise alterado.")
    pauses, duration = media().pcm_silences(wav)
    if not before or before.get("estado")=="ENVIADO" and not raw_file.exists():
        if before.get("tentativas",0) >= 3:
            raise ValueError("Três execuções locais sem retorno. Evidências preservadas no alinhamento.")
        if raw_file.exists():
            raise ValueError("Reconhecimento sem registro de envio.")
        tent = before.get("tentativas",0) + 1
        gravar(status, {"estado": "ENVIADO", "entradas": signature, "pcm": sha(wav), "tentativas":tent})
        args = [cli, "--no-gpu", "--threads", str(config.get("threads", 4)), "--model", model,
                "--file", wav.name, "--language", config.get("language", "pt"), "--output-json-full",
                "--output-file", raw_file.stem, "--no-flash-attn", "--dtw", "small"]
        # CreateProcess rejects a working directory longer than MAX_PATH on Windows.
        with tempfile.TemporaryDirectory(prefix="exav-") as short:
            short = Path(short)
            shutil.copyfile(wav, short / wav.name)
            result = rodar(args, cwd=short)
            instalar(short / raw_file.name, raw_file)
        (evidence / ("whisper_%02d.log" % tent)).write_bytes(result.stderr + b"\n" + result.stdout)
    if not raw_file.exists():
        raise ValueError("Envio anterior sem retorno recuperável. Conferir o identificador antes de repetir.")
    if before.get("reconhecimento") and before["reconhecimento"] != sha(raw_file):
        raise ValueError("Resultado acústico diverge do registro.")
    words = media().align_words(ler(roteiro).strip(), dados(raw_file), duration, pauses, require_dtw=True)
    proof = {"estado": "CONFERIDO", "entradas": signature, "pcm": sha(wav), "reconhecimento": sha(raw_file),
             "duracao_ms": duration, "pausas_ms": pauses, "metodo": "WHISPER_CPP_DTW_SMALL_PCM", "palavras": words}
    gravar(status, proof)
    tentativas.registrar(diario,"ALINHAMENTO",token,"PERSISTIDA",saida=tentativas.arquivo(status))
    return proof


def render(ff, probe, images, audio, starts, duration, dest, *, work_dir, final=False, legenda=None):
    from fractions import Fraction
    fps = 30
    if not 0 < duration <= 180000:
        raise ValueError("A duração medida está fora do intervalo admitido pelo projeto.")
    cuts = [round(x * fps / 1000) for x in starts] + [round(duration * fps / 1000)]
    if not starts or starts[0] != 0 or len(cuts) != len(images) + 1 or any(a >= b for a, b in zip(cuts, cuts[1:])):
        raise ValueError("O mapa precisa cobrir a narração com quadros contíguos.")
    w, h = (2160, 3840) if final else (540, 960)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # CreateProcess do Windows limita o comprimento de cwd mesmo com paths longos habilitados.
    with tempfile.TemporaryDirectory(dir=work_dir, prefix="_render_") as task:
        task = Path(task)
        lines = ["ffconcat version 1.0"]
        for k, img in enumerate(images):
            name = f"cena_{k:02}.png"
            try:
                os.link(img, task / name)
            except OSError:
                shutil.copyfile(img, task / name)
            lines.extend(["file " + name, "option framerate 30", f"duration {(cuts[k+1]-cuts[k])/fps:.9f}"])
        lines.extend(["file " + name, "option framerate 30"])
        (task / "cenas.ffconcat").write_text("\n".join(lines) + "\n", encoding="utf-8")
        vf = f"fps=30,scale={w}:{h}:flags=lanczos,setsar=1,format=yuv420p"
        if legenda:
            shutil.copyfile(legenda, task / "legenda.srt")
            vf += ",subtitles=legenda.srt:force_style='FontName=Arial,FontSize=17,Alignment=2,MarginV=24,Outline=1'"
        result = task / "video.mp4"
        local_audio = task / "narracao.mp3"
        try:
            os.link(audio, local_audio)
        except OSError:
            shutil.copyfile(audio, local_audio)
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-n", "-f", "concat", "-safe", "0", "-i", "cenas.ffconcat",
               "-i", local_audio.name, "-map", "0:v:0", "-map", "1:a:0", "-vf", vf, "-c:v", "libx264", "-threads", "4",
               "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-ac", "2", "-ar", "48000",
               "-b:a", "192k", "-t", f"{duration/1000:.6f}", "-movflags", "+faststart", result]
        rodar(cmd, cwd=task)
        streams = json.loads(rodar([probe, "-v", "error", "-show_streams", "-show_format", "-of", "json", result]).stdout)
        video = next((x for x in streams["streams"] if x["codec_type"] == "video"), {})
        sound = next((x for x in streams["streams"] if x["codec_type"] == "audio"), {})
        if (video.get("codec_name"), video.get("width"), video.get("height"), video.get("avg_frame_rate")) != ("h264", w, h, "30/1"):
            raise ValueError("Formato ou resolução da exportação divergente.")
        if (sound.get("codec_name") != "aac" or sound.get("channels") != 2 or
                abs(float(streams["format"]["duration"]) - duration/1000) > 0.08 or
                abs(int(video["nb_frames"]) - cuts[-1]) > 1 or float(Fraction(video["r_frame_rate"])) != fps):
            raise ValueError("Cobertura audiovisual ou quantidade de quadros divergente.")
        rodar([ff, "-v", "error", "-xerror", "-i", result, "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"])
        os.replace(result, dest)
    return {"arquivo": dest.name, "sha256": sha(dest), "largura": w, "altura": h, "quadros": int(video["nb_frames"]),
            "duracao_mp4_s": float(streams["format"]["duration"]), "duracao_mp3_ms": duration, "cortes_quadros": cuts,
            "decodificacao_integral": True, "legenda_incorporada": legenda is not None}


def catalogar(folder):
    return [{"arquivo": p.relative_to(folder).as_posix(), "bytes": p.stat().st_size, "sha256": sha(p)}
            for p in sorted(folder.rglob("*")) if p.is_file()]


def pactos(root, rows):
    for row in rows:
        vinculo(root, root, row["arquivo"], row["sha256"])
        if (root / row["arquivo"]).stat().st_size != row["bytes"]:
            raise ValueError("Tamanho divergente no manifesto.")


def partes(folder, code, edicao, docs):
    """ZIPs independentes; cada parte contém o dossiê integral. Os bytes são reabertos."""
    dossier = [x["arquivo"] for x in docs if x["arquivo"].startswith("01_Dossie de Producao/")]
    if not dossier:
        raise ValueError("Dossiê integral ausente.")
    reserva = 64_000 + sum((folder / item).stat().st_size + 2 * len(item.encode()) + 256 for item in dossier)
    if reserva >= LIMITE_ZIP:
        raise ValueError("Dossiê integral excede o limite de um volume.")
    # 07_Final é a exportação separada do operador (Manual 5.5, §20.6).
    files = [x["arquivo"] for x in docs if x["arquivo"] not in dossier and not x["arquivo"].startswith("07_Final/")]
    groups, current = [], []
    size = reserva
    for name in files:
        length = (folder / name).stat().st_size + 2 * len(name.encode()) + 256
        if length + reserva > LIMITE_ZIP:
            raise ValueError("Um componente excede o teto de um ZIP independente: " + name)
        if current and size + length > 150_000_000:
            groups.append(current)
            current = []
            size = reserva
        current.append(name)
        size += length
    if current or not groups:
        groups.append(current)
    receipts = []
    for n, group in enumerate(groups, 1):
        name = f"{code}_Pacote_de_Producao" + (f"_Parte_{n:02}" if len(groups) > 1 else "") + ".zip"
        path = edicao / name
        with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_STORED) as out:
            for rel in dossier + group:
                out.write(folder / rel, rel)
        if path.stat().st_size > LIMITE_ZIP:
            raise ValueError("Pacote supera o limite de 180 MB.")
        with zipfile.ZipFile(path) as archive:
            if archive.namelist() != dossier + group or archive.testzip():
                raise ValueError("Diretório do ZIP inconsistente.")
            for rel in archive.namelist():
                with archive.open(rel) as stream:
                    digest = hashlib.sha256()
                    for chunk in iter(lambda: stream.read(1024*1024), b""):
                        digest.update(chunk)
                if digest.hexdigest() != sha(folder / rel):
                    raise ValueError("Arquivo alterado no empacotamento: " + rel)
        receipts.append({"arquivo": name, "bytes": path.stat().st_size, "sha256": sha(path)})
    return receipts


def instalar(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if not dest.is_file() or sha(source) != sha(dest):
            raise ValueError("Conflito com versão canônica existente: " + str(dest))
        return
    fd, temp = tempfile.mkstemp(dir=dest.parent, suffix=".parcial")
    os.close(fd)
    try:
        shutil.copyfile(source, temp)
        if sha(source) != sha(temp):
            raise ValueError("Cópia divergente.")
        if os.name == "nt":
            os.rename(temp, dest)
        else:
            os.link(temp, dest)
    except FileExistsError:
        if sha(source) != sha(dest):
            raise
    finally:
        Path(temp).unlink(missing_ok=True)


def promover_edicao(ep, release, result):
    area = ep/"99_Work/Entrega_Audiovisual_v1"
    ativo, pendente = area/"edicao_ativa.json",area/"promocao_pendente.json"
    anterior = dados(ativo) if ativo.exists() else {"entrada":None,"arquivos":{}}
    zips = [{**r,"arquivo":"07_Final/"+r["arquivo"]} for r in result["pacotes"]]
    rows = [*result["arquivos"],*zips]
    fontes = {r["arquivo"]:release/"Conteudo"/r["arquivo"] for r in result["arquivos"]}
    fontes.update({"07_Final/"+r["arquivo"]:release/r["arquivo"] for r in result["pacotes"]})
    novo = {r["arquivo"]:r["sha256"] for r in rows}
    pend = {"entrada":result["entrada"],"arquivos":novo}
    if pendente.exists() and dados(pendente)!=pend:
        raise ValueError("Concilie a promoção anterior antes de substituir a edição.")
    anteriores = anterior["arquivos"]
    for rel in sorted(novo.keys() | anteriores.keys()):
        target = dentro(ep,ep/rel)
        if target.exists() and sha(target) not in (anteriores.get(rel),novo.get(rel)):
            raise ValueError("Arquivo canônico já existente e divergente: "+rel)
    gravar(pendente,pend)
    for rel in sorted(novo.keys() | anteriores.keys()):
        target = dentro(ep,ep/rel)
        existe = sha(target) if target.exists() else None
        if existe == novo.get(rel): continue
        if existe and existe != anteriores.get(rel):
            raise ValueError("Alteração externa durante a promoção: "+rel)
        if existe:
            destino = dentro(area,area/"versoes_substituidas"/anterior["entrada"]/rel)
            instalar(target,destino)
            if sha(target)!=existe: raise ValueError("Arquivo alterado após o backup: "+rel)
        if rel not in novo:
            # Os mesmos bytes já foram conferidos no arquivo histórico.
            target.unlink()
        elif not existe:
            instalar(fontes[rel],target)
        else:
            fd,temp=tempfile.mkstemp(dir=target.parent,suffix=".nova-edicao")
            try:
                with os.fdopen(fd,"wb") as dst, fontes[rel].open("rb") as src:
                    shutil.copyfileobj(src,dst)
                    dst.flush();os.fsync(dst.fileno())
                if sha(temp)!=novo[rel] or sha(target)!=existe: raise ValueError("Edição concorrente: "+rel)
                os.replace(temp,target)
            finally:
                Path(temp).unlink(missing_ok=True)
    pactos(ep,rows)
    gravar(ativo,pend)
    pendente.unlink(missing_ok=True)
    return rows


def executar(episodio_dir, plano_path=None, *, etapa="PREVIA", obter_decisao=None, ensaio=False, trava=None, zip_exigido=None):
    """Retorna comprovante com arquivos e hashes; a implantação chama com callback próprio."""
    if etapa not in {"PREVIA", "ENTREGA"}:
        raise ValueError("Etapa desconhecida.")
    ep = Path(episodio_dir).resolve()
    if plano_path is None and etapa != "PREVIA":
        raise ValueError("A entrega requer o mapa editorial ligado às palavras e o material de publicação.")
    def plano_atual():
        if plano_path is None:
            return json.dumps(plano_de_previa(ep, ensaio), ensure_ascii=False, sort_keys=True).encode()
        raw = dentro(ep, ep / Path(plano_path)).read_bytes()
        if zip_exigido is None: return raw
        return json.dumps({**json.loads(raw),"zip_solicitado":zip_exigido},sort_keys=True).encode()
    plan_bytes = plano_atual()
    plan_hash = hashlib.sha256(plan_bytes).hexdigest()
    plano = json.loads(plan_bytes.decode("utf-8-sig"))
    code, cp, order, assets, frames, decision = carregar(ep, plano, etapa, obter_decisao, ensaio)
    key = hashlib.sha256(json.dumps(["ENTREGA_AV_1.0", cp, plan_hash, order, etapa], sort_keys=True).encode()).hexdigest()
    work = dentro(ep, ep / "99_Work/Entrega_Audiovisual_v1" / key)
    receipt = work / "recibo.json"
    diario = PROJETO / perfil().get("dados","99_Work/01_Controle/Estudio") if not ensaio else work.parent
    tentativas.registrar(diario,"MONTAGEM",key,"ADMITIDA",{"checkpoint":cp,"mapa":plan_hash,"ordem":order,"etapa":etapa})
    with exclusivo(work / "entrega.lock"):
        if receipt.is_file():
            result = dados(receipt)
            if result["entrada"] != key or result["checkpoint_sha256"] != cp:
                raise ValueError("Recibo de outro trabalho.")
            pactos(ep, result["arquivos"])
            tentativas.registrar(diario,"MONTAGEM",key,"PERSISTIDA",saida=tentativas.arquivo(receipt))
            return result
        config, ff, probe = ferramentas()
        release = work / "Edicao"
        if not (release / "resultado.json").is_file():
            with tempfile.TemporaryDirectory(dir=work, prefix="_montagem_") as scratch:
                staging = Path(scratch)
                output = staging / "Conteudo"
                output.mkdir()
                scenes = plano["cenas"]
                text = ler(assets["roteiro"]).strip()
                if etapa == "PREVIA":
                    _, duration = duracao_pcm(ff, assets["audio"], staging / "previa.wav")
                    starts = [s["previa_inicio_ms"] for s in scenes]
                    if any(type(v) is not int for v in starts):
                        raise ValueError("Início provisório inválido.")
                    video = output / (code + "_Previa_AV.mp4")
                    report = render(ff, probe, frames, assets["audio"], starts, duration, video, work_dir=ep / "99_Work")
                    (staging / "previa.wav").unlink()
                    gravar(output / "Verificacao_Previa.json", report)
                    zips = []
                else:
                    alignment = alinhar(config, ff, assets["audio"], assets["roteiro"], work / "Alinhamento")
                    duration = alignment["duracao_ms"]
                    bound = media().bind_scene_words(scenes, text)
                    mapped = media().real_map(bound, alignment["palavras"], duration)
                    legend, _ = media().make_srt(alignment["palavras"])
                    cues = media().validate_candidate_srt(legend, alignment["palavras"])
                    for path in ("01_Dossie de Producao", "02_Imagens/01_Masters_2160x3840", "02_Imagens/02_Contact-Sheet",
                                 "03_Audio", "04_Legendas", "05_Edicao", "06_Publicacao", "07_Final"):
                        (output / path).mkdir(parents=True)
                    narrative = output / "03_Audio" / (code + "_Narracao_FINAL.mp3")
                    script_file = output / "03_Audio" / (code + "_Texto-da-Narracao.txt")
                    shutil.copyfile(assets["audio"], narrative)
                    shutil.copyfile(assets["roteiro"], script_file)
                    srt = output / "04_Legendas" / (code + "_Legenda_FINAL.srt")
                    srt.write_text(legend, encoding="utf-8", newline="\n")
                    dossier = output / "01_Dossie de Producao" / (code + "_Dossie-de-Producao_COMPLETO.md")
                    updated = media().update_dossier_map(ler(assets["dossie"]), mapped, duration)
                    # As observações e pendências da preparação conservam sua data e contexto.
                    history_headings = {"Estado dos ramos e áudio", "Legendas e SRT", "Estrutura, forma de entrega e arquivos temporários",
                                        "Controle de revisões aprovadas", "Checklist do dossiê", "Regra de transição"}
                    updated = re.sub(r"(?m)^(## (?:\d+\.\s*)?)([^\n]+)$",
                                     lambda m: m[1] + ("Registro durante a preparação — " if m[2].strip() in history_headings else "") + m[2], updated)
                    status = (f"\n\n## Convergência audiovisual verificada\n\nO MP3 final tem {duration} ms e o mapa atualizado "
                              f"cobre {len(mapped)} cenas. A decisão {decision['id']} abrange a versão {cp} do checkpoint. "
                              "O áudio, o roteiro, a legenda e a sequência estão identificados na auditoria anexada. "
                              "A exportação é local, com legenda incorporada.\n")
                    dossier.write_text(updated.rstrip() + status, encoding="utf-8")
                    if text not in ler(dossier):
                        raise ValueError("O dossiê definitivo perdeu o roteiro.")
                    gravar(output / "05_Edicao" / (code + "_Mapa_Real.json"), mapped)
                    masters = []
                    normalizacoes = []
                    for n, frame in enumerate(frames, 1):
                        master = output / "02_Imagens/01_Masters_2160x3840" / f"{code}_Cena-{n:02}_MASTER-2160x3840.png"
                        normalizacao = imagem("master", staging, source=frame, target=master)
                        normalizacoes.append({"cena":n,"fonte":frame.relative_to(ep).as_posix(),
                                              "arquivo":master.relative_to(output).as_posix(),**normalizacao})
                        masters.append(master)
                    board = output / "02_Imagens/02_Contact-Sheet" / (code + "_Contact-Sheet_FINAL.png")
                    recibo_prancha = imagem("contact", staging, sources=masters, target=board)
                    video = output / "07_Final" / (code + "_Video_FINAL_2160x3840.mp4")
                    report = render(ff, probe, masters, narrative, [s["start_real_ms"] for s in mapped], duration, video,
                                    work_dir=ep / "99_Work", final=True, legenda=srt)
                    publicacao = output / "06_Publicacao" / (code + "_Publicacao-YouTube.md")
                    shutil.copyfile(assets["publicacao"], publicacao)
                    audit = {"checkpoint_sha256": cp, "decisao": decision, "ordem": order,
                             "roteiro_sha256": sha(script_file), "audio_sha256": sha(narrative), "srt_sha256": sha(srt),
                             "prancha_examinada": assets["prancha"].relative_to(ep).as_posix(),
                             "prancha_examinada_sha256": sha(assets["prancha"]), "quadros_examinados": [sha(x) for x in frames],
                             "masters": [sha(x) for x in masters], "normalizacoes": normalizacoes, "prancha_final": recibo_prancha,
                             "dossie_original": sha(assets["dossie"]),
                             "dossie_final": sha(dossier), "mapa": mapped, "verificacao_srt": cues,
                             "metodo_alinhamento": alignment["metodo"], "alinhamento_sha256": sha(work / "Alinhamento/execucao.json"),
                             "exportacao": report, "publicado": False}
                    gravar(output / (code + "_Auditoria_Final.json"), audit)
                    (output / (code + "_LEIA-ME.md")).write_text(
                        f"# {code}\n\nNarração de {duration/1000:.3f} s. O mapa cobre {len(masters)} cenas. "
                        "O vídeo local tem legendas incorporadas. A transcrição acústica e as pausas medidas fundamentam "
                        "os tempos. Os limites de palavras são aproximados. O material para publicação fica em 06_Publicacao.\n",
                        encoding="utf-8")
                    records = catalogar(output)
                    gravar(output / (code + "_Inventario.json"), records)
                    gravar(output / (code + "_Manifesto.json"), {"episodio": code, "checkpoint_sha256": cp,
                           "arquivos": records, "exportacao_separada": "07_Final",
                           "autorreferencia": "As assinaturas do inventário e do manifesto constam no recibo externo."})
                    zips = partes(output, code, staging, catalogar(output)) if plano.get("zip_solicitado") is True else []
                result = {"etapa": etapa, "entrada": key, "episodio": code, "ordem": order, "checkpoint_sha256": cp,
                          "origem_decisao": (decision or {}).get("origem"), "decisao": (decision or {}).get("id"),
                          "escopo": "FIXTURE" if ensaio or (PROJETO/"ISOLATED_VALIDATION.json").exists() else "REAL", "arquivos": catalogar(output), "pacotes": zips}
                gravar(staging / "resultado.json", result)
                if release.exists():
                    raise ValueError("Edição anterior incompleta exige conciliação.")
                staging.rename(release)
        result = dados(release / "resultado.json")
        pactos(release / "Conteudo", result["arquivos"])
        if etapa=="ENTREGA":
            conferir_conteudo(release/"Conteudo",result["arquivos"],code)
        pactos(release, result["pacotes"])
        with (trava() if trava else contextlib.nullcontext()):
            again = carregar(ep, plano, etapa, obter_decisao, ensaio)
            if (again[1], again[2], (again[-1] or {}).get("id")) != (cp, order, (decision or {}).get("id")) or hashlib.sha256(plano_atual()).hexdigest() != plan_hash:
                raise ValueError("A autorização, o plano ou os arquivos mudaram durante o trabalho.")
            if etapa == "ENTREGA":
                final_files = promover_edicao(ep, release, result)
            else:
                final_files = [{**row, "arquivo": (release / "Conteudo" / row["arquivo"]).relative_to(ep).as_posix()}
                               for row in result["arquivos"]]
            result.update(estado="PREVIA_VERIFICADA" if etapa == "PREVIA" else "ENTREGA_VERIFICADA",
                          arquivos=final_files, publicado=False)
            pactos(ep, final_files)
            last = carregar(ep, plano, etapa, obter_decisao, ensaio)
            if (last[1], last[2], (last[-1] or {}).get("id")) != (cp, order, (decision or {}).get("id")):
                raise ValueError("A decisão ou a ordem mudou antes de confirmar a entrega.")
            gravar(receipt, result)
            tentativas.registrar(diario,"MONTAGEM",key,"PERSISTIDA",saida=tentativas.arquivo(receipt))
            return result


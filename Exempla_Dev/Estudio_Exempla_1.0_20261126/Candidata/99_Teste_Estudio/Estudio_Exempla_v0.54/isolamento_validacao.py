"""Trava obrigatória: sem rede, processos ou escrita na instalação ativa."""
import os
import json
from pathlib import Path
import re
import sys
import tempfile
import subprocess
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
VALIDACAO = ROOT.parent / "Validacao"
ALLOWED = (ROOT.resolve(), VALIDACAO.resolve())
perfil_local = ROOT / "perfil_estudio.json"
ESPELHO_DO_PERFIL = None
IDENTIDADE_ESPELHO = None
if perfil_local.is_file():
    config = json.loads(perfil_local.read_bytes())
    espelho = Path(config.get("espelho", ""))
    if config.get("ambiente") == "HOMOLOGACAO" and espelho.is_absolute():
        ESPELHO_DO_PERFIL = espelho.resolve()
        IDENTIDADE_ESPELHO = config.get("perfil_id")
BLOQUEIOS = []
MODELO_REAL = os.environ.get("EXEMPLA_VALIDACAO_OBSERVADOR_REAL") == "1"
PORTAS_OBSERVADOR = {11434, 18119}
FLUX_FIXTURE = os.environ.get("EXEMPLA_VALIDACAO_FLUX_HTTP") == "1"
MCP_NATIVO = os.environ.get("EXEMPLA_VALIDACAO_MCP_NATIVO") == "1"


class OperacaoIsolada(PermissionError):
    pass


def bloquear(evento, alvo):
    BLOQUEIOS.append({"evento": evento, "alvo": str(alvo)[:300]})
    raise OperacaoIsolada("Validação isolada bloqueou " + evento + ": " + str(alvo))


def espelho_vinculado(pasta):
    if ESPELHO_DO_PERFIL != pasta or not IDENTIDADE_ESPELHO:
        return False
    marca = pasta / ".exempla-homologacao.json"
    try:
        return marca.resolve() == marca and json.loads(marca.read_bytes()).get("perfil_id") == IDENTIDADE_ESPELHO
    except (OSError, ValueError, AttributeError):
        return False


def validar_area(path):
    p = Path(path).resolve()
    if any(p.is_relative_to(root) for root in ALLOWED):
        return p
    pasta = ESPELHO_DO_PERFIL
    if pasta and p.is_relative_to(pasta):
        metadado = p.parent == pasta and (p.name in {"estado.txt", "Manual_da_Ponte_Exempla.md"} or
                                          re.fullmatch(r"recibo-[a-f0-9]{12}\.txt", p.name))
        if (metadado or p.is_relative_to(pasta / "Intercambio_ChatGPT") or
                p.is_relative_to(pasta / "Aprovação audiovisual")) and espelho_vinculado(pasta):
            return p
    bloquear("escrita fora da cópia", p)


def midia_do_perfil(args):
    if not perfil_local.is_file(): return False
    perfil = json.loads(perfil_local.read_bytes())
    recurso = perfil.get("recursos", {})
    if perfil.get("ambiente") != "HOMOLOGACAO" or not recurso.get("processamento"): return False
    # A montagem constrói argumentos fixos com os arquivos vinculados ao checkpoint.
    frame = sys._getframe(1)
    while frame and not (frame.f_code.co_name=="rodar" and Path(frame.f_code.co_filename).resolve()==Path(__file__).with_name("entrega_audiovisual.py").resolve()):
        frame = frame.f_back
    if not frame: return False
    command = frame.f_locals["command"]
    processo = json.loads((ROOT / recurso["processamento"]).read_bytes())
    permitidos = {str(Path(x).resolve()).casefold() for x in
                  (processo.get("whisper_cli"),processo.get("ffmpeg"),processo.get("ffprobe"),recurso.get("python_imagem")) if x}
    if str(Path(command[0]).resolve()).casefold() not in permitidos: return False
    if frame.f_locals.get("cwd"): validar_area(frame.f_locals["cwd"])
    return True


def processo_do_perfil(args):
    if not perfil_local.is_file(): return False
    cfg = json.loads(perfil_local.read_bytes())
    if cfg.get("ambiente")!="HOMOLOGACAO" or not cfg.get("coordenador_automatico"): return False
    app = Path(__file__).resolve().parent
    cmd = args[1] if isinstance(args[1],str) else subprocess.list2cmdline(args[1])
    for sufixo in (["servir"],["servir","--revezar"]):
        permitido = subprocess.list2cmdline([sys.executable,"-B","-u",str(app/"controle_operador.py"),*sufixo])
        if os.path.normcase(cmd)==os.path.normcase(permitido): return True
    if cfg.get("recursos",{}).get("qwen_habilitado") is True:
        qwen = subprocess.list2cmdline([cfg["python"],"-B","-u",str(app/"qwen_worker.py")])
        if os.path.normcase(cmd)==os.path.normcase(qwen): return True
    frame = sys._getframe(1)
    while frame and not (frame.f_code.co_name=="iniciar_motor" and Path(frame.f_code.co_filename).resolve()==app/"controle_operador.py"):
        frame = frame.f_back
    if not frame: return False
    recursos=cfg.get("recursos",{})
    return (Path(args[0]).resolve()==(ROOT/recursos["comfy_python"]).resolve() and
            Path(args[2]).resolve()==(ROOT/recursos["comfy_raiz"]).resolve() and
            urlsplit(recursos.get("comfy_url","")).hostname=="127.0.0.1")


def _audit(event, args):
    if event == "subprocess.Popen" and processo_do_perfil(args): return
    if event == "subprocess.Popen" and midia_do_perfil(args): return
    if event == "subprocess.Popen" and MCP_NATIVO:
        app = Path(__file__).resolve().parent
        commands = [[str(app / ("Estudio_Exempla_Core_" + version + ".exe"))]
                    for version in ("v0.30", "v0.40", "v0.50")]
        commands.append([r"C:\Windows\System32\nvidia-smi.exe",
            "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"])
        if args[3] and args[3].get("ESTUDIO_EXEMPLA_DATA_DIR"):
            validar_area(args[3]["ESTUDIO_EXEMPLA_DATA_DIR"])
            commands.append([str(app/"Estudio_Exempla.exe")])
            selected = str(validar_area(args[3]["ESTUDIO_EXEMPLA_DATA_DIR"]))
            commands.extend([[str(app/"Estudio_Exempla_Core_v0.50.exe"), "--selftest", "--data-dir", selected],
                             [str(app/"Estudio_Exempla_Core_v0.50.exe"), "--selftest"]])
        command = args[1] if isinstance(args[1], str) else subprocess.list2cmdline(args[1])
        if os.path.normcase(command) not in [os.path.normcase(subprocess.list2cmdline(c)) for c in commands]:
            bloquear(event, command)
    elif event.startswith("subprocess.") or event in {"os.system", "os.startfile", "os.startfile/2"}:
        bloquear(event, args[0] if args else "")
    if event in {"urllib.Request","socket.connect","socket.getaddrinfo"} and perfil_local.is_file():
        cfg = json.loads(perfil_local.read_bytes())
        url = urlsplit(cfg.get("recursos",{}).get("comfy_url",""))
        if cfg.get("ambiente")=="HOMOLOGACAO" and url.hostname=="127.0.0.1" and url.port and url.port not in (8000,8188,11434):
            if event=="urllib.Request":
                dest=urlsplit(args[0])
                if dest.scheme=="http" and dest.netloc==url.netloc and (dest.path in ("/queue","/prompt","/free","/history") or dest.path.startswith("/history/")): return
            else:
                target=args[1][:2] if event=="socket.connect" else args[:2]
                if tuple(target)==("127.0.0.1",url.port): return
    if event == "urllib.Request" and MODELO_REAL:
        endpoint = urlsplit(args[0])
        if (endpoint.scheme != "http" or endpoint.hostname != "127.0.0.1" or endpoint.port not in PORTAS_OBSERVADOR
                or endpoint.path != "/api/chat" or endpoint.query or endpoint.fragment
                or endpoint.username or endpoint.password):
            bloquear(event, args[0])
        body = json.loads(args[1])
        if (body.get("model") != "qwen3-vl:8b-instruct-q4_K_M" or body.get("stream") is not False
                or body.get("options", {}).get("num_gpu") != 0
                or not 1 <= body.get("options", {}).get("num_predict", 99999) <= 900):
            bloquear(event, "inferência fora dos limites autorizados")
    if event == "urllib.Request" and FLUX_FIXTURE:
        u=urlsplit(args[0])
        if (u.scheme!="http" or u.hostname!="127.0.0.1" or u.port!=18121 or u.query or u.fragment
            or not (u.path in ("/queue","/prompt") or u.path.startswith("/history/"))):
            bloquear(event,args[0])
        if args[1] is not None:
            pedido=json.loads(args[1])
            if u.path!="/prompt" or pedido.get("prompt",{}).get("1010",{}).get("inputs",{}).get("filename_prefix") not in {"EP996_CENA01_T01","EP996_CENA02_T01"}:
                bloquear(event,"somente a geração sintética EP996 está habilitada no ensaio")
    if event in {"socket.connect","socket.getaddrinfo"} and FLUX_FIXTURE:
        target=args[1][:2] if event=="socket.connect" else args[:2]
        if tuple(target)!=("127.0.0.1",18121):
            bloquear(event,target)
    elif event in {"socket.connect", "socket.getaddrinfo"} and MODELO_REAL:
        target = args[1][:2] if event == "socket.connect" else args[:2]
        if len(target)!=2 or target[0]!="127.0.0.1" or target[1] not in PORTAS_OBSERVADOR:
            bloquear(event, target)
    elif event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "socket.sendto"}:
        bloquear(event, args[1:] if len(args) > 1 else args)
    if event == "open":
        path, mode, flags = args
        if isinstance(path, (str, bytes, os.PathLike)) and (
                any(c in (mode or "") for c in "wax+") or
                (flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
            if os.path.normcase(os.fsdecode(path)) != os.path.normcase(os.devnull):
                validar_area(os.fsdecode(path))
    if event in {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.utime", "shutil.rmtree"}:
        validar_area(args[0])
    if event in {"os.rename", "os.link", "os.symlink"}:
        validar_area(args[0])
        validar_area(args[1])


if not (ROOT / "ISOLATED_VALIDATION.json").is_file():
    raise RuntimeError("Candidata exclusiva para validação; marcador de isolamento ausente.")
sys.dont_write_bytecode = True
tempfile.tempdir = str(VALIDACAO / "temporarios")
sys.addaudithook(_audit)

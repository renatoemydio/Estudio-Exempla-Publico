"""Estado compartilhado pelo painel, MCP local e ponte privada do Estúdio."""
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import sys
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
from uuid import UUID, uuid4
from ambiente_execucao import validar_area, VERSION, ISOLADO, PERFIL
from persistencia_arquivos import publicar_temporario

from gpu_global_lock import GpuGlobalLock, K, MutexBusy, WAIT_ABANDONED, WAIT_OBJECT_0
import projetos_exempla

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("ESTUDIO_EXEMPLA_DATA_DIR") or ROOT / "99_Work/01_Controle/Estudio")
validar_area(DATA)
STATE = "controle_operador.json"
SOURCES = {"painel", "desktop", "chatgpt"}
OPEN = {"PENDENTE", "EM_ANDAMENTO", "EXECUTANDO", "REIVINDICADA", "EM_EXECUCAO"}


class DirectRequest(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        if default is not None:
            return default
        raise


def write(path, value):
    fd, tmp = tempfile.mkstemp(prefix=path.stem + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as target:
            json.dump(value, target, ensure_ascii=False)
            target.flush()
            os.fsync(target.fileno())
        for attempt in range(5):
            try:
                publicar_temporario(tmp, path, substituir=True)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.025)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def locked(data=DATA):
    key = hashlib.sha256(os.path.normcase(str(data.resolve())).encode()).hexdigest()[:24]
    handle = K.CreateMutexW(None, False, "Local\\Exempla_Operador_" + key)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        code = K.WaitForSingleObject(handle, 8000)
        if code not in (WAIT_OBJECT_0, WAIT_ABANDONED):
            raise RuntimeError("Controle do Estúdio ocupado. Consulte o estado antes de tentar de novo.")
        try:
            yield
        finally:
            if not K.ReleaseMutex(handle):
                raise ctypes.WinError(ctypes.get_last_error())
    finally:
        K.CloseHandle(handle)


def canonical(data=DATA):
    from recuperacao_dados import DIARIO, ESTADO, restaurar_se_invalido
    try:
        estado = read(data / ESTADO)
        if isinstance(estado, dict) and isinstance(estado.get("episodios"), dict):
            return estado
        if estado == {} and not (data / DIARIO).is_file():
            return estado
    except FileNotFoundError:
        if not (data / DIARIO).is_file():
            return {}
    except (json.JSONDecodeError, UnicodeError):
        pass
    return restaurar_se_invalido(data)


def control(data=DATA):
    value = read(data / STATE, {})
    if not value:
        return {"pausado": bool(canonical(data).get("pausado_global")), "revisao": 0,
                "eventos": [], "liberacao": None}
    if (type(value.get("pausado")) is not bool or type(value.get("revisao")) is not int
            or not isinstance(value.get("eventos"), list)):
        raise ValueError("Controle do Estúdio inválido. A fila foi bloqueada para conferência.")
    return value


def require_active(data=DATA):
    if control(data)["pausado"]:
        raise RuntimeError("O operador pausou o Estúdio. Retome no painel antes de iniciar outra operação.")


def _unpause_historical(data):
    from estudio_v052 import migrar_config
    migrar_config(data)
    exe = Path(__file__).with_name("Estudio_Exempla_Core_v0.50.exe")
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "exempla_pausar_tudo", "arguments": {"pausado": False}}}
    response = subprocess.run([str(exe)], env={**os.environ, "ESTUDIO_EXEMPLA_DATA_DIR": str(data)},
                              input=json.dumps(request) + "\n", capture_output=True, text=True,
                              encoding="utf-8", timeout=8, cwd=exe.parent,
                              creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    result = json.loads(response.stdout.splitlines()[-1])
    if result.get("error") or result.get("result", {}).get("isError") or canonical(data).get("pausado_global"):
        raise RuntimeError("A pausa histórica ainda está ativa.")


def change(paused, source, expected=None, data=DATA, clear_historical=None):
    if type(paused) is not bool or source not in SOURCES:
        raise ValueError("Controle inválido.")
    if expected is not None and (type(expected) is not int or expected < 0):
        raise ValueError("Revisão inválida.")
    with locked(data):
        state = control(data)
        if expected is not None and state["revisao"] != expected:
            raise ValueError("O estado mudou. Consulte a fila e confirme a operação novamente.")
        if not paused:
            (data/"encerramento_sessao.json").unlink(missing_ok=True)
        if state["pausado"] == paused:
            return state
        if not paused and canonical(data).get("pausado_global"):
            (clear_historical or (lambda: _unpause_historical(data)))()
        event = {"id": str(uuid4()), "revisao": state["revisao"] + 1, "quando": utc(),
                 "pausado": paused, "origem": source}
        state = {**event, "eventos": (state["eventos"] + [event])[-32:], "liberacao": None}
        if paused:
            state["vram_ao_pausar_mib"] = nvidia().get("vram_mib")
        write(data / STATE, state)
        return state


def encerrar(data, revisao):
    with locked(data):
        state = change(True,"painel",revisao,data)
        pedido = read(data/"encerramento_sessao.json",{})
        if not pedido:
            pedido = {"quando":utc(),"revisao":state["revisao"],"ordem":read(data/"ordem_audiovisual.json",{}),
                      "tentativa":read(data/"execucao_audiovisual.json",{}),"estado":"ENCERRAMENTO_SOLICITADO"}
            write(data/"encerramento_sessao.json",pedido)
        return pedido


def mark_desktop(client="", data=DATA, called=False):
    path = data / "atividade_mcp_desktop.json"
    now = time.time()
    value = read(path, {})
    if not called and value.get("pid") == os.getpid() and now - value.get("epoch", 0) < 10:
        return
    with locked(data):
        previous = read(path, {})
        stamp = utc()
        write(path, {"quando": stamp, "epoch": now, "cliente": client[:90],
                     "pid": os.getpid(), "ativo": True,
                     "ultima_chamada": stamp if called else previous.get("ultima_chamada")})


def disconnect_desktop(data=DATA):
    path = data / "atividade_mcp_desktop.json"
    with locked(data):
        value = read(path, {})
        if value.get("pid") == os.getpid():
            write(path, {**value, "ativo": False})


def desktop_status(data=DATA):
    value = read(data / "atividade_mcp_desktop.json", {})
    recent = 0 <= time.time() - value.get("epoch", 0) < 25
    return {**value, "ativo": value.get("ativo") is True and recent,
            "ultima_chamada": value.get("ultima_chamada") or
            (value.get("quando") if "ativo" not in value else None)}


def visual_endpoint(data=DATA):
    url = read(data / "workers_config.json", {}).get("visual", {}).get("url", "")
    if ISOLADO and PERFIL.get("ambiente")=="HOMOLOGACAO":
        url = PERFIL.get("recursos",{}).get("comfy_url","")
        if not url or urlsplit(url).port in {8000,8188,11434}: return None
    parsed = urlsplit(url)
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {"", "/"}):
        return None
    return url.rstrip("/")


def local_json(base, route, post=None):
    request = Request(base + route, data=json.dumps(post).encode() if post is not None else None,
                      headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({}), DirectRequest()).open(request, timeout=1.2) as response:
        raw = response.read(8 * 1024 * 1024)
    return json.loads(raw) if raw else {}


def visual_counts(endpoint, api=local_json):
    value = api(endpoint, "/queue")
    running, pending = value.get("queue_running"), value.get("queue_pending")
    if not isinstance(running, list) or not isinstance(pending, list):
        raise ValueError("Fila visual respondeu com formato desconhecido.")
    return len(running), len(pending)


def iniciar_motor(data=DATA):
    endpoint = visual_endpoint(data)
    if control(data)["pausado"] or not endpoint:
        return
    try:
        visual_counts(endpoint)
        return
    except (OSError, ValueError):
        pass
    from perfil_recursos import recurso
    root = recurso("comfy_raiz")
    python = recurso("comfy_python")
    models = recurso("comfy_modelos")
    port = urlsplit(endpoint).port
    if not port: raise ValueError("Indique uma porta explícita no endpoint do motor.")
    if not python.is_file() or not models.is_file():
        raise RuntimeError("O motor visual configurado não está instalado nesta sessão.")
    profile = data / "ComfyUI"
    for name in ("user", "input", "output", "temp", "models"):
        (profile / name).mkdir(parents=True, exist_ok=True)
    args = [
        str(python), "-s", "-B", "-u", "main.py", "--listen", "127.0.0.1", "--port", str(port),
        "--disable-auto-launch", "--disable-api-nodes", "--disable-all-custom-nodes",
        "--base-directory", str(profile), "--temp-directory", str(profile / "temp"),
        "--user-directory", str(profile / "user"), "--extra-model-paths-config", str(models),
        "--lowvram", "--reserve-vram", "1.0", "--cache-none",
    ]
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    with (profile / "comfy-operacao.log").open("ab") as log:
        with locked(data):
            require_active(data)
            proc = subprocess.Popen(args, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                from processo_gpu import registrar
                registrar(data,proc,str(uuid4()),"ComfyUI",sys.modules[__name__])
            except BaseException:
                proc.terminate()
                proc.wait(10)
                raise


def record_visual(prompt_id, data=DATA, endpoint=None, finished=False):
    if not isinstance(prompt_id, str):
        return
    try:
        UUID(prompt_id)
    except ValueError:
        return
    with locked(data):
        if endpoint:
            write(data / "visual_operador.json", {"id": prompt_id, "endpoint": endpoint, "quando": utc(),
                                                  "concluido": finished})


def prior_visual_finished(data=DATA):
    tracked = read(data / "visual_operador.json", {})
    endpoint = visual_endpoint(data)
    if not tracked or tracked.get("concluido") or tracked.get("endpoint") != endpoint:
        return
    if tracked["id"] not in local_json(endpoint, "/history/" + tracked["id"]):
        raise RuntimeError("Uma cena anterior ainda aguarda confirmação no ComfyUI.")
    record_visual(tracked["id"], data, endpoint, finished=True)


def latest_visual(data, endpoint):
    tracked = read(data / "visual_operador.json", {})
    if tracked:
        return tracked
    try:
        with (data / "estudio_workers.log").open("rb") as history:
            size = history.seek(0, os.SEEK_END)
            history.seek(max(0, size - 8192))
            tail = history.read().decode("utf-8", errors="replace")
    except FileNotFoundError:
        return {}
    prompts = re.findall(r"\bVISUAL_QUEUED prompt_id=([a-f0-9-]{36})\b", tail)
    return {"id": prompts[-1], "endpoint": endpoint} if prompts else {}


def nvidia():
    path = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/nvidia-smi.exe"
    try:
        result = subprocess.run([str(path), "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                                 "--format=csv,noheader,nounits"], check=True, capture_output=True,
                                encoding="utf-8", timeout=2, creationflags=subprocess.CREATE_NO_WINDOW)
        name, used, total, load = (s.strip() for s in result.stdout.splitlines()[0].split(","))
        return {"nome": name, "vram_mib": int(used), "vram_total_mib": int(total), "uso_percentual": int(load)}
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return {}


def try_release(data=DATA, api=local_json):
    """Unload a locally tracked ComfyUI model only when its full queue is empty."""
    state = control(data)
    if not state["pausado"] or state.get("liberacao"):
        return
    endpoint = visual_endpoint(data)
    tracked = latest_visual(data, endpoint)
    if (data/"gpu_processo_proprio.json").is_file():
        with locked(data):
            state = control(data)
            if not state["pausado"] or state.get("liberacao"): return
            if endpoint:
                try:
                    if any(visual_counts(endpoint,api)): return "aguardando_operacao"
                except OSError:
                    pass
            gpu = GpuGlobalLock(data,"pausa")
            try:
                gpu.acquire("pausa:processo_proprio",str(state["revisao"]))
                from processo_gpu import liberar
                state["liberacao"] = liberar(data,sys.modules[__name__])
                write(data/STATE,state)
                return "processo_proprio_encerrado"
            except MutexBusy:
                return "aguardando_operacao"
            finally:
                gpu.close()
    if not endpoint:
        return "motor_nao_configurado"
    if tracked.get("endpoint") != endpoint or not tracked.get("id"):
        return "sem_execucao_registrada"
    try:
        with locked(data):
            state = control(data)
            if not state["pausado"] or state.get("liberacao"):
                return
            gpu = GpuGlobalLock(data, "painel")
            try:
                gpu.acquire("painel:descarregar_comfy", str(state["revisao"]))
                # Check while holding the GPU reservation, including work submitted outside MCP.
                if any(visual_counts(endpoint, api)):
                    return "aguardando_operacao"
                if tracked["id"] not in api(endpoint, "/history?max_items=1"):
                    return "execucao_nao_identificada"
                before = nvidia()
                api(endpoint, "/free", {"unload_models": True, "free_memory": True})
                state["liberacao"] = {"solicitada_em": utc(), "confirmada": False,
                                      "vram_antes_mib": before.get("vram_mib")}
                if isinstance(state.get("vram_ao_pausar_mib"),int):
                    state["liberacao"]["vram_ao_pausar_mib"] = state["vram_ao_pausar_mib"]
                write(data / STATE, state)
            finally:
                gpu.close()
    except MutexBusy:
        return "aguardando_operacao"
    except (OSError, ValueError):
        return "motor_sem_resposta"


def task_rows(state):
    rows = []
    items = state.get("tarefas_operacionais") or {}
    for task in items.values():
        rows.append({key: task.get(key) for key in ("id", "episodio", "status", "tipo", "prioridade", "worker")})
    active = OPEN - {"PENDENTE"}
    rows.sort(key=lambda item: (item.get("status") not in active, item.get("status") not in OPEN,
                                item.get("prioridade") or 0, item["id"]))
    return rows


def snapshot(data=DATA, release=False):
    release_state = try_release(data) if release else None
    state, operation = canonical(data), control(data)
    gpu = GpuGlobalLock(data, "painel")
    try:
        reserve = gpu.snapshot()
    finally:
        gpu.close()
    device = nvidia()
    endpoint = visual_endpoint(data)
    visual = {"estado": "indisponivel", "executando": None, "pendentes": None}
    if endpoint:
        try:
            running, pending = visual_counts(endpoint)
            visual = {"estado": "disponivel", "executando": running, "pendentes": pending}
        except (OSError, ValueError):
            pass
    if (operation.get("liberacao") or {}).get("solicitada_em") and not operation["liberacao"].get("pid_medido"):
        release_info = operation["liberacao"]
        before, after = release_info.get("vram_antes_mib"), device.get("vram_mib")
        release_info["vram_atual_mib"] = after
        if isinstance(release_info.get("vram_ao_pausar_mib"),int) and isinstance(before,int):
            before = max(before, release_info["vram_ao_pausar_mib"])
        release_info["reserva_encerrada"] = visual["estado"]=="disponivel" and not reserve["busy"] and not visual["executando"] and not visual["pendentes"]
        release_info["confirmada"] = False
        release_info["motivo"] = "MEDICAO_COMPARTILHADA_SEM_ATRIBUICAO_POR_PROCESSO"
    if operation["pausado"]:
        operation["estado_liberacao"] = release_state
    from intercambio_estudio import resumo as resumo_intercambio
    intercambio=resumo_intercambio(data)
    counts = {}
    tasks = task_rows(state)
    producao = projetos_exempla.prod.situacao(data, sys.modules[__name__])
    for task in tasks:
        if task["id"] == projetos_exempla.LOTE:
            task["status_administrativo"] = task["status"]
            task["worker_atribuido"] = task.get("worker")
            task["status"] = producao["estado"]
            task["worker"] = producao.get("pid") if producao["estado"] not in {"TRABALHADOR_INATIVO","SEM_ORDEM"} else None
        status = task["status"]
        counts[status] = counts.get(status, 0) + 1
    from diagnostico_ponte import estado_conexao
    ordem = read(data / projetos_exempla.prod.ORDEM,{})
    ponte = estado_conexao(data,sys.modules[__name__])
    desktop = desktop_status(data)
    from diagnostico_ponte import sinais_canais
    return {
        "ponte":ponte, "sinais_canais":sinais_canais(desktop,ponte,intercambio,projetos_exempla.PASTA,sys.modules[__name__]),
        "episodios_da_fila":projetos_exempla.progresso_da_fila(state,ordem,data,sys.modules[__name__]),
        "ultima_persistencia":read(data/projetos_exempla.prod.PERSISTENCIA,{}),
        "versao": VERSION, "atualizado_em": utc(), "episodios": len(state.get("episodios", {})),
        "intercambio":intercambio, "episodios_operacionais":[{"episodio":code,"estado":row.get("estado"),"pausado":bool(row.get("pausado")),
          "aprovacoes":[{"gate":g.get("gate"),"resultado":g.get("resultado")} for g in row.get("aprovacoes",[])]} for code,row in state.get("episodios",{}).items()],
        "filas_operacionais":[{"nome":"LOTE_AUDIOVISUAL","estado":producao["situacao_producao"]}], "producao": producao, "ordem": read(data / projetos_exempla.prod.ORDEM, {}),
        "controle": operation, "tarefas": tasks[:40], "contagens": counts,
        "gpu": {**device, "reserva_estudio": reserve["busy"], "worker": reserve["worker"],
                "desde": reserve["desde"]},
        "visual": visual, "desktop": desktop,
        "projetos": projetos_exempla.conexao(data, sys.modules[__name__]),
    }


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    status = sub.add_parser("status")
    status.add_argument("--liberar", action="store_true")
    sub.add_parser("motor")
    fim = sub.add_parser("encerrar")
    fim.add_argument("revisao",type=int)
    servico = sub.add_parser("servir")
    servico.add_argument("--revezar", action="store_true")
    setter = sub.add_parser("controle")
    setter.add_argument("value", choices=["pausar", "retomar"])
    setter.add_argument("source", choices=sorted(SOURCES))
    setter.add_argument("expected", type=int)
    options = parser.parse_args()
    data = options.data or DATA
    if options.action == "encerrar":
        print(json.dumps(encerrar(data,options.revisao),ensure_ascii=False))
        return
    if options.action == "servir":
        if options.revezar:
            time.sleep(2)
        projetos_exempla.servir(data, sys.modules[__name__])
        return
    if options.action == "motor":
        iniciar_motor(data)
        return
    servico_automatico = not ISOLADO or PERFIL.get("coordenador_automatico") is True
    if options.action == "status" and options.liberar and options.data is None and servico_automatico:
        projetos_exempla.assegurar(data, sys.modules[__name__])
    value = (snapshot(data, release=options.liberar) if options.action == "status"
             else change(options.value == "pausar", options.source, options.expected, data))
    if (options.action == "controle" and options.value == "retomar" and options.data is None
            and servico_automatico):
        projetos_exempla.retomar_local(data, sys.modules[__name__])
    print(json.dumps(value, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))

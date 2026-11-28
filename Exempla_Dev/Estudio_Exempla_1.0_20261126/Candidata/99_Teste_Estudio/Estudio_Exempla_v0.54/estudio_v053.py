"""v0.53: global Windows GPU reservation around unchanged historical/Qwen work."""
from datetime import datetime
import json
from queue import Empty, Queue
import sys
from threading import Thread
import traceback
import uuid
from estudio_v052 import Studio as BaseStudio, APP, DATA, read_config, payload, tool_result, log, stamp
from gpu_global_lock import GpuGlobalLock

VERSION = "0.53"

def global_log(record):
    with (DATA/"estudio_gpu_global_v053.log").open("a",encoding="utf-8") as output:
        output.write(json.dumps(record,ensure_ascii=False)+"\n")

class Studio(BaseStudio):
    def __init__(self):
        super().__init__()
        try: self.gpu_global = GpuGlobalLock(DATA,VERSION,global_log)
        except BaseException:
            self.legacy.close()
            raise

    def _job(self):
        return datetime.now().strftime("%Y%m%d_%H%M%S_")+uuid.uuid4().hex[:10]

    def _historical_runtime(self):
        value = payload(self.legacy.tool("exempla_workers_status"))
        runtime = value.get("runtime")
        if not isinstance(runtime,dict) or not isinstance(runtime.get("worker_ativo"),str):
            raise RuntimeError("Reserva histórica ausente ou inválida em exempla_workers_status.runtime.worker_ativo.")
        return runtime

    def _reserve(self,worker,job_id):
        if read_config().get("modo_gpu") != "EXCLUSIVO":
            raise ValueError("A camada v0.53 exige modo_gpu=EXCLUSIVO para tarefas pesadas.")
        # Global ownership precedes every historical reservation check.
        self.gpu_global.acquire(worker,job_id)
        try:
            runtime = self._historical_runtime()
            log("GPU_RESERVA_HISTORICA",fonte="exempla_workers_status.runtime",valor=runtime)
            if runtime["worker_ativo"] or self.gpu["worker_ativo"]:
                raise RuntimeError("GPU reservada pelo worker histórico local: "+str(runtime["worker_ativo"] or self.gpu))
            self.gpu = {"worker_ativo":worker,"desde":self.gpu_global.metadata["desde"],"job_id":job_id}
            log("GPU_ADQUIRIDA",**self.gpu)
        except BaseException:
            self.gpu = {"worker_ativo":"","desde":"","job_id":""}
            self.gpu_global.release()
            raise

    def acquire(self,job_id):
        # BaseStudio.audio still validates/spawns/awaits the exact approved Qwen.
        self._reserve("audio:qwen-tts",job_id)

    def _release_current(self,reason):
        if not self.gpu_global.owned: return
        job_id = self.gpu_global.metadata["job_id"]
        self.gpu = {"worker_ativo":"","desde":"","job_id":""}
        try: log("GPU_LIBERADA",job_id=job_id,motivo=reason)
        finally: self.gpu_global.release()

    def _release_if_confirmed(self,reason):
        if not self.gpu_global.owned: return
        try: runtime = self._historical_runtime()
        except BaseException as error:
            log("GPU_GLOBAL_MANTIDA",motivo=reason,erro=str(error))
            raise
        if runtime["worker_ativo"] == "":
            self._release_current(reason)
        else:
            log("GPU_GLOBAL_MANTIDA",motivo=reason,runtime=runtime)

    @staticmethod
    def _approved(response):
        if "error" in response or response.get("result",{}).get("isError"): return False
        value = payload(response)
        return value.get("ok") is not False and value.get("sucesso") is not False and not value.get("erro")

    def audio(self,args):
        backend = read_config()["audio"].get("backend","chatterbox-open-tts")
        if backend == "chatterbox-open-tts":
            self._reserve("audio:chatterbox-open-tts",self._job())
            try: return self.legacy.tool("exempla_worker_audio_gerar",args)["result"]
            finally: self._release_current("chatterbox_sincrono_concluido")
        if backend != "qwen-tts":
            return super().audio(args)  # Unchanged explicit unknown-backend error.
        # Refuse recursion when an asynchronous reservation is already held.
        if self.gpu_global.owned:
            self.gpu_global.acquire("audio:qwen-tts",self._job())
        try: return super().audio(args)
        finally:
            # Base audio clears self.gpu only after the native tree has stopped,
            # and logs GPU_LIBERADA before this global ReleaseMutex.
            if self.gpu_global.owned and self.gpu["worker_ativo"] == "":
                self.gpu_global.release()

    def _operational(self,args):
        self._reserve("operacional",self._job())
        try: response = self.legacy.tool("exempla_worker_operacional_executar",args)
        except BaseException:
            self._release_if_confirmed("operacional_erro")
            raise
        self._release_if_confirmed("operacional_runtime_confirmado")
        return response

    def _visual_enqueue(self,args):
        self._reserve("visual:comfyui",self._job())
        try: response = self.legacy.tool("exempla_worker_visual_enfileirar",args)
        except BaseException:
            # No acceptance was returned: follow the enqueue failure contract.
            self._release_current("visual_enqueue_erro")
            raise
        try: accepted = self._approved(response)
        except BaseException:
            self._release_current("visual_enqueue_resposta_invalida")
            raise
        if not accepted: self._release_current("visual_enqueue_rejeitado")
        # Success deliberately retains the mutex after this MCP response.
        return response

    def configuration(self):
        value = super().configuration()
        value["versao_integracao"] = VERSION
        value["runtime_gpu_global"] = self.gpu_global.snapshot()
        return value

    def dispatch(self,request):
        method = request.get("method")
        params = request.get("params") or {}
        name = params.get("name")
        if "id" in request and method == "tools/call":
            args = params.get("arguments") or {}
            if name == "exempla_worker_operacional_executar": return self._operational(args)
            if name == "exempla_worker_visual_enfileirar": return self._visual_enqueue(args)
            if name == "exempla_worker_visual_verificar":
                response = self.legacy.tool(name,args)
                self._release_if_confirmed("visual_runtime_confirmado")
                return response
            if name == "exempla_worker_gpu_liberar":
                response = self.legacy.tool(name,args)
                if self._approved(response): self._release_if_confirmed("liberacao_manual_confirmada")
                return response
        response = super().dispatch(request)
        if response is None or "error" in response: return response
        if method == "initialize":
            response["result"].setdefault("serverInfo",{})["version"] = VERSION
            response["result"]["instructions"] = "Estúdio Exempla v0.53: GPU exclusiva entre processos por named mutex Windows; Qwen e Cores históricos preservados."
        elif method == "tools/call" and name in ("exempla_status","exempla_workers_status",
                                                "exempla_workers_configuracao","exempla_configuracao"):
            value = payload(response)
            if "versao_integracao" in value: value["versao_integracao"] = VERSION
            if name in ("exempla_status","exempla_workers_status","exempla_workers_configuracao"):
                value["runtime_gpu_global"] = self.gpu_global.snapshot()
            response["result"] = tool_result(value,response["result"].get("isError",False))
        return response

    def close(self):
        try: self.legacy.close()
        finally:
            try: self._release_current("encerramento_normal")
            finally: self.gpu_global.close()

    def idle(self):
        pass

def main():
    sys.stdout.reconfigure(encoding="utf-8",errors="backslashreplace",line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8",errors="backslashreplace",line_buffering=True)
    if any(a != '--data-dir' for a in sys.argv[1::2]):
        # Preserve the base CLI without creating mutexes or GPU work.
        import os, subprocess
        return subprocess.call([str(APP/"Estudio_Exempla_Core_v0.50.exe"),*sys.argv[1:]],cwd=str(APP),env={**os.environ, 'ESTUDIO_EXEMPLA_DATA_DIR': str(DATA)})
    studio = Studio()
    inbox = Queue(maxsize=64)

    def receive():
        try:
            for line in sys.stdin:
                inbox.put(line)
        finally:
            inbox.put(None)

    Thread(target=receive, daemon=True, name="exempla-mcp-input").start()
    try:
        while True:
            try:
                line = inbox.get(timeout=2.5)
            except Empty:
                studio.idle()
                continue
            if line is None:
                break
            request = None
            try:
                request = json.loads(line)
                if not isinstance(request,dict): raise ValueError("Requisição JSON-RPC deve ser um objeto.")
                response = studio.dispatch(request)
                if response is None: continue
            except Exception as error:
                try: log("MCP_V053_ERRO",erro=str(error))
                except OSError: traceback.print_exc(file=sys.stderr)
                if isinstance(request,dict) and request.get("method") == "tools/call":
                    response = {"result":tool_result({"ok":False,"erro":str(error),"versao_integracao":VERSION},True)}
                else: response = {"error":{"code":-32603,"message":str(error)}}
            if isinstance(request,dict) and "id" not in request: continue
            response["jsonrpc"] = "2.0"
            response["id"] = request.get("id") if isinstance(request,dict) else None
            print(json.dumps(response,ensure_ascii=False),flush=True)
    finally: studio.close()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

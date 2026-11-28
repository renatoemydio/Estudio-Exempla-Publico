"""MCP local com pausa persistente compartilhada com o painel."""
import sys
import time
from pathlib import Path
from threading import Event, Thread
import estudio_v053 as v053
import controle_operador as operator
from estudio_v052 import values_named
from qwen_config import validate
from ambiente_execucao import VERSION

READ_ONLY = {
    "exempla_status", "exempla_configuracao", "exempla_stack_status",
    "exempla_fs_listar", "exempla_fs_ler_texto", "exempla_listar_episodios",
    "exempla_obter_episodio", "exempla_listar_tarefas_operacionais",
    "exempla_processamento_configuracao", "exempla_workers_configuracao", "exempla_workers_status",
}


def qwen_prerequisites(audio):
    """Inspect the approved profile and files, without importing a Qwen worker."""
    status = {
        "backend": "qwen-tts",
        "disponivel": False,
        "probe": "local_prerequisites",
        **{key: audio.get(key) for key in
           ("modelo", "voice", "modo", "idioma", "language_id", "streaming", "formato")},
    }
    try:
        for field, label in (("instalacao", "Instalação Qwen-TTS"),
                             ("modelos_dir", "Diretório de modelos Qwen-TTS")):
            value = audio.get(field)
            if not isinstance(value, str) or not value.strip() or not Path(value).is_dir():
                raise FileNotFoundError(label + " não encontrado: " + str(value))
        embedding = audio.get("embedding")
        if isinstance(embedding, str) and embedding.strip() and not Path(embedding).is_file():
            raise FileNotFoundError("Embedding Qwen-TTS não encontrado: " + embedding)
        process_job = v053.APP / "qwen_process_job.py"
        if not process_job.is_file():
            raise FileNotFoundError("Suporte do worker Qwen-TTS não encontrado: " + str(process_job))
        # Inspected v0.53 validator: configuration, is_file and SHA-256 reads only.
        # It never imports the adapter, loads a DLL/model or starts a process.
        validate(audio, v053.APP)
    except (OSError, ValueError, TypeError) as error:
        status["detalhe"] = str(error)
    else:
        status["disponivel"] = True
        status["detalhe"] = "Backend Qwen-TTS local pronto para execução."
    return status


GRAVAM_ESTADO = {
    "exempla_configurar_raiz", "exempla_importar_estado_legado", "exempla_criar_episodio",
    "exempla_transicionar_estado", "exempla_registrar_auditoria", "exempla_registrar_aprovacao",
    "exempla_registrar_artefato", "exempla_registrar_comando", "exempla_criar_tarefa_operacional",
    "exempla_reivindicar_proxima_tarefa", "exempla_atualizar_tarefa", "exempla_pausar_episodio",
}

class Studio(v053.Studio):
    def _gravar_nucleo(self, request):
        from recuperacao_dados import registrar
        with operator.locked():
            registrar(operator.DATA)
            try:
                return super().dispatch(request)
            finally:
                registrar(operator.DATA)

    client_name = ""
    visual_id = None
    next_visual_probe = 0
    desktop_stop = None
    desktop_thread = None

    def _desktop_signal(self, called=False):
        try:
            operator.mark_desktop(self.client_name, called=called)
        except (OSError, ValueError, RuntimeError):
            pass

    def _desktop_heartbeat(self):
        while not self.desktop_stop.wait(4):
            self._desktop_signal()

    def close(self):
        if self.desktop_stop is not None:
            self.desktop_stop.set()
            self.desktop_thread.join(timeout=9)
            try:
                operator.disconnect_desktop()
            except (OSError, ValueError, RuntimeError):
                pass
        super().close()

    def _reserve(self, worker, job_id):
        with operator.locked():
            operator.require_active()
            if not self.gpu_global.owned:
                operator.prior_visual_finished()
            super()._reserve(worker, job_id)

    def _visual_enqueue(self, args):
        response = super()._visual_enqueue(args)
        if self.gpu_global.owned and self._approved(response):
            candidates = values_named(v053.payload(response), "prompt_id")
            if candidates:
                self.visual_id = candidates[0]
                try:
                    operator.record_visual(self.visual_id, endpoint=operator.visual_endpoint())
                except (OSError, ValueError, RuntimeError) as error:
                    print("Estúdio: registro da cena indisponível: " + str(error), file=sys.stderr)
        return response

    def idle(self):
        if not self.visual_id or not self.gpu_global.owned or time.monotonic() < self.next_visual_probe:
            return
        self.next_visual_probe = time.monotonic() + 4
        try:
            if not operator.control()["pausado"]:
                return
            endpoint = operator.visual_endpoint()
            if endpoint and self.visual_id in operator.local_json(endpoint, "/history/" + self.visual_id):
                self.legacy.tool("exempla_worker_visual_verificar", {"prompt_id": self.visual_id})
                self._release_if_confirmed("visual_concluido_durante_pausa")
                if not self.gpu_global.owned:
                    operator.record_visual(self.visual_id, endpoint=endpoint, finished=True)
                    self.visual_id = None
        except (OSError, ValueError, RuntimeError):
            # The panel continues to show the reservation if completion is uncertain.
            return

    def dispatch(self, request):
        method = request.get("method")
        params = request.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        if method=="tools/call" and name=="exempla_preflight":
            from preflight_producao import executar
            try:
                return {"result":v053.tool_result(executar(args,operator.DATA,self.client_name))}
            except (KeyError,TypeError,ValueError,OSError,RuntimeError) as e:
                return {"result":v053.tool_result({"erro":str(e)},True)}
        if method=="tools/call" and name=="exempla_configurar_raiz" and operator.ISOLADO:
            operator.validar_area(args["raiz"])
        if method=="tools/call" and name=="exempla_modo_producao":
            import modos_producao as modos
            try:
                return {"result":v053.tool_result(modos.operar(args,operator.DATA))}
            except (ValueError,KeyError,RuntimeError,OSError,TypeError) as e:
                return {"result":v053.tool_result({"erro":str(e)},True)}
        if method=="tools/call" and name in {"exempla_caixa","exempla_responder_demanda","exempla_abrir_material"}:
            from intercambio_estudio import Caixa,atender,resumo
            try:
                box=Caixa(operator.DATA)
                if name=="exempla_abrir_material":
                    import base64
                    from materiais_conferencia import pacote_da_demanda
                    doc=pacote_da_demanda(box.obter(args["id"]),args["versao"])
                    material=next((a for a in doc["materiais"] if a["papel"]==args["papel"]),None)
                    if material is None: raise ValueError("Material ausente da demanda.")
                    caminho=Path(material["local"])
                    result=v053.tool_result(material)
                    if "inicio" in args or "limite" in args:
                        import hashlib,json
                        inicio=args.get("inicio",0)
                        limite=args.get("limite",1024*1024)
                        if type(inicio)!=int or type(limite)!=int or not 0<=inicio<material["bytes"] or not 1<=limite<=1024*1024:
                            raise ValueError("Intervalo inválido. Solicite até 1 MiB do original por vez.")
                        with caminho.open("rb") as f:
                            h=hashlib.sha256()
                            for parte in iter(lambda:f.read(1024*1024),b""): h.update(parte)
                            if h.hexdigest()!=material["sha256"]: raise ValueError("Material alterado.")
                            f.seek(inicio);parte=f.read(limite)
                        trecho={"inicio":inicio,"proximo":inicio+len(parte),"total":material["bytes"],"sha256_original":material["sha256"],
                                "sha256_parte":hashlib.sha256(parte).hexdigest(),"base64":base64.b64encode(parte).decode("ascii")}
                        result["content"].append({"type":"text","text":json.dumps(trecho)})
                    elif material["bytes"]<=12*1024*1024:
                        data=caminho.read_bytes()
                        import hashlib
                        if hashlib.sha256(data).hexdigest()!=material["sha256"]: raise ValueError("Material alterado.")
                        mime=material["mime"]
                        if mime.startswith(("image/","audio/")):
                            result["content"].append({"type":mime.split("/")[0],"mimeType":mime,"data":base64.b64encode(data).decode("ascii")})
                        elif mime.startswith("text/") or mime=="application/json":
                            result["content"].append({"type":"text","text":data.decode("utf-8-sig")})
                    return {"result":result}
                if name=="exempla_caixa":
                    output=box.obter(args["id"]) if args.get("id") else resumo()
                else:
                    output=atender(args)
                return {"result":v053.tool_result(output)}
            except (ValueError,TypeError,RuntimeError,KeyError,OSError) as e:
                return {"result":v053.tool_result({"erro":str(e)},True)}
        if method=="tools/call" and name=="exempla_registrar_aprovacao" and args.get("gate") in {"SCRIPT_APPROVAL","AUDIOVISUAL_APPROVAL"}:
            return {"result":v053.tool_result({"erro":"Use a demanda de decisão identificada, com o hash apresentado e a manifestação de Renato."},True)}
        if method == "initialize":
            info = params.get("clientInfo") or {}
            self.client_name = str(info.get("name", "ChatGPT Desktop"))
            if self.desktop_stop is None:
                self.desktop_stop = Event()
                self._desktop_signal()
                self.desktop_thread = Thread(target=self._desktop_heartbeat, daemon=True)
                self.desktop_thread.start()
        if method == "tools/call" and "id" in request:
            if self.desktop_stop is not None:
                self._desktop_signal(called=True)
            if name == "exempla_pausar_tudo":
                state = operator.change(args.get("pausado"), "desktop")
                if args.get("pausado") is False and not operator.ISOLADO:
                    operator.projetos_exempla.retomar_local(operator.DATA,operator)
                return {"result": v053.tool_result({"ok": True, "pausado_global": state["pausado"],
                                                    "controle_operador": state})}
            if name == "exempla_reivindicar_proxima_tarefa":
                with operator.locked():
                    state = operator.control()
                    if state["pausado"]:
                        return {"result": v053.tool_result({"ok": True, "pausado_global": True, "tarefa": None,
                                                           "motivo": "Fila pausada pelo operador."})}
                    return self._gravar_nucleo(request)
            if name == "exempla_alinhar_audio":
                operator.require_active()

        previous_visual = self.visual_id
        response = (self._gravar_nucleo(request) if method == "tools/call" and name in GRAVAM_ESTADO
                    else super().dispatch(request))
        if response is None or "error" in response or response.get("result", {}).get("isError"):
            return response
        if method == "initialize":
            response["result"]["instructions"] = (
                "Estúdio Exempla v" + VERSION + ". Consulte exempla_status antes de trabalhar. "
                "Se pausado_global estiver ativo, aguarde a retomada do operador. "
                "Consulte a fila, os estados e o histórico antes de repetir qualquer tarefa. "
                "Aprovações dependem de decisão humana expressa."
            )
        elif method == "tools/list":
            extra=[
                {"name":"exempla_abrir_material","description":"Abre e confere o original. Para arquivos grandes, ler desde inicio em partes de até 1 MiB e conferir o SHA-256 integral.",
                 "inputSchema":{"type":"object","properties":{"id":{"type":"string"},"versao":{"type":"string"},"papel":{"type":"string"},
                    "inicio":{"type":"integer","minimum":0},"limite":{"type":"integer","minimum":1,"maximum":1048576}},"required":["id","versao","papel"],"additionalProperties":False},"annotations":{"readOnlyHint":True}},
                {"name":"exempla_caixa","description":"Lista pendências da produção ou abre o contexto de uma demanda.",
                 "inputSchema":{"type":"object","properties":{"id":{"type":"string"}},"additionalProperties":False},"annotations":{"readOnlyHint":True}},
                {"name":"exempla_responder_demanda","description":"Confirma recebimento, apresentação ou resposta vinculada a uma demanda real.",
                 "inputSchema":{"type":"object","properties":{"id":{"type":"string"},"versao":{"type":"string"},"acao":{"enum":["RECEBIDO","APRESENTADO","RESPONDER","CONSULTAR","REPROCESSAR","RENOVAR"]},"expira_em":{"type":["integer","number","string"]},"prova":{"type":"string"},"apresentacao":{"type":"object"},"origem":{"type":"string"},"resposta":{"type":"object"}},"required":["id","versao","acao"],"additionalProperties":False}}]
            from modos_producao import TOOL
            from preflight_producao import TOOL as PREFLIGHT
            response["result"]["tools"].extend([*extra, TOOL, PREFLIGHT])
            for tool in response.get("result", {}).get("tools", []):
                if tool.get("name") in READ_ONLY:
                    tool.setdefault("annotations", {})["readOnlyHint"] = True
        elif method == "tools/call" and name == "exempla_status":
            value = v053.payload(response)
            state = operator.control()
            value.update(pausado_global=state["pausado"], estado="PAUSADO" if state["pausado"] else "ATIVO",
                         controle_operador=state)
            value["producao"] = operator.projetos_exempla.prod.situacao(operator.DATA,operator)
            from intercambio_estudio import resumo
            value["intercambio"]=resumo()
            from tentativas_workers import consultar
            value["tentativas_workers"]=consultar(operator.DATA)[:40]
            value["estado"]="PAUSADO" if state["pausado"] else value["producao"]["situacao_producao"]
            value["ordem_audiovisual"] = operator.read(operator.DATA/operator.projetos_exempla.prod.ORDEM,{})
            response["result"] = v053.tool_result(value)
        elif method == "tools/call" and name == "exempla_listar_tarefas_operacionais":
            rows = v053.payload(response)
            if isinstance(rows,list):
                for row in rows:
                    if row.get("id") == operator.projetos_exempla.LOTE:
                        live = operator.projetos_exempla.prod.situacao(operator.DATA,operator)
                        row.update(status_administrativo=row["status"],estado_efetivo=live["estado"],
                                   trabalhador_verificado=live)
                response["result"] = v053.tool_result(rows)
        elif method == "tools/call" and name == "exempla_workers_status":
            audio = v053.read_config()["audio"]
            if audio.get("backend") == "qwen-tts":
                value = v053.payload(response)
                value["audio_legacy_probe"] = {
                    "referente_a": "chatterbox-open-tts",
                    "probe": "http_healthz",
                    "determina_disponibilidade_qwen": False,
                    "resultado_original": value.get("audio"),
                }
                value["audio"] = qwen_prerequisites(audio)
                response["result"] = v053.tool_result(value)
        elif (method == "tools/call" and name == "exempla_worker_visual_verificar"
              and previous_visual and not self.gpu_global.owned):
            try:
                operator.record_visual(previous_visual, endpoint=operator.visual_endpoint(), finished=True)
            except (OSError, ValueError, RuntimeError) as error:
                print("Estúdio: registro da cena indisponível: " + str(error), file=sys.stderr)
            self.visual_id = None
        return response


def main():
    # Reuse the original dispatcher loop and lifecycle. Only the version identity
    # and the class instantiated by that loop change in this process.
    v053.VERSION = VERSION
    v053.Studio = Studio
    return v053.main()


if __name__ == "__main__":
    raise SystemExit(main())

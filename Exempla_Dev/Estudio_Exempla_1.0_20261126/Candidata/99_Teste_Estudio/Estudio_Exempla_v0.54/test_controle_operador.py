import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import controle_operador as operator


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup((temporary := TemporaryDirectory(prefix="exempla_painel_")).cleanup)
        self.data = Path(temporary.name)

    def test_persists_and_rejects_stale_action(self):
        self.assertEqual(operator.control(self.data)["revisao"], 0)
        paused = operator.change(True, "painel", 0, self.data)
        self.assertEqual(operator.change(True, "painel", 1, self.data), paused)
        with self.assertRaisesRegex(RuntimeError, "operador pausou"):
            operator.require_active(self.data)
        with self.assertRaisesRegex(ValueError, "estado mudou"):
            operator.change(False, "chatgpt", 0, self.data)
        value = operator.change(False, "painel", 1, self.data)
        self.assertEqual([event["pausado"] for event in value["eventos"]], [True, False])
        operator.require_active(self.data)

    def test_desktop_exibe_sinal_atual_e_preserva_ultima_chamada(self):
        operator.mark_desktop("Ensaio", self.data)
        self.assertTrue(operator.desktop_status(self.data)["ativo"])
        self.assertIsNone(operator.desktop_status(self.data)["ultima_chamada"])
        operator.mark_desktop("Ensaio", self.data, called=True)
        recorded = operator.desktop_status(self.data)
        self.assertIsNotNone(recorded["ultima_chamada"])
        with patch.object(operator.time, "time", return_value=recorded["epoch"] + 30):
            self.assertFalse(operator.desktop_status(self.data)["ativo"])
        operator.disconnect_desktop(self.data)
        self.assertFalse(operator.desktop_status(self.data)["ativo"])
        self.assertEqual(operator.desktop_status(self.data)["ultima_chamada"], recorded["ultima_chamada"])

    def test_descarrega_apenas_fila_vazia_com_ultimo_prompt_conhecido(self):
        data = self.data
        endpoint = "http://127.0.0.1:8765"
        prompt = str(uuid4())
        operator.write(data / "workers_config.json", {"visual": {"url": endpoint}})
        operator.record_visual(prompt, data, endpoint)
        operator.change(True, "painel", 0, data)
        with patch.object(operator, "GpuGlobalLock"), patch.object(operator, "nvidia", return_value={"vram_mib": 7000}):
            calls = []
            running = True
            last_prompt = "outro"

            def api(url, route, args=None):
                self.assertEqual(url, endpoint)
                calls.append(route)
                values = {"/queue": {"queue_running": [{}] if running else [], "queue_pending": []},
                          "/history?max_items=1": {last_prompt: {}}, "/free": {}}
                if route == "/free":
                    self.assertEqual(args, {"unload_models": True, "free_memory": True})
                return values[route]

            operator.try_release(data, api)
            self.assertEqual(calls, ["/queue"])
            running = False
            self.assertEqual(operator.try_release(data, api), "execucao_nao_identificada")
            self.assertNotIn("/free", calls)
            last_prompt = prompt
            operator.try_release(data, api)
            operator.try_release(data, api)
            self.assertEqual(calls.count("/free"), 1)
            self.assertEqual(operator.control(data)["liberacao"]["vram_antes_mib"], 7000)

    def test_queda_de_memoria_sem_sinal_do_motor_nao_confirma_descarga(self):
        data = self.data
        endpoint = "http://127.0.0.1:8765"
        operator.write(data / "workers_config.json", {"visual": {"url": endpoint}})
        state = operator.change(True, "painel", 0, data)
        state["liberacao"] = {"solicitada_em": operator.utc(), "vram_antes_mib": 7000}
        operator.write(data / operator.STATE, state)
        with patch.object(operator, "GpuGlobalLock") as lock, patch.object(operator, "nvidia", return_value={"vram_mib": 3100}):
            lock.return_value.snapshot.return_value = {"busy": False, "worker": "", "desde": ""}
            with patch.object(operator, "visual_counts", side_effect=OSError):
                status = operator.snapshot(data)
                self.assertFalse(status["controle"]["liberacao"]["confirmada"])
            with patch.object(operator, "visual_counts", return_value=(0, 0)):
                status = operator.snapshot(data)
                self.assertFalse(status["controle"]["liberacao"]["confirmada"])
                self.assertTrue(status["controle"]["liberacao"]["reserva_encerrada"])
                self.assertEqual(status["controle"]["liberacao"]["motivo"], "MEDICAO_COMPARTILHADA_SEM_ATRIBUICAO_POR_PROCESSO")

    def test_mcp_em_execucao_recebe_pausa_do_painel(self):
        app = Path(operator.__file__).parent
        env = {**os.environ, "ESTUDIO_EXEMPLA_DATA_DIR": str(self.data), "PYTHONUTF8": "1"}
        with subprocess.Popen([str(app / "Estudio_Exempla.exe")], cwd=app,
                              env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, encoding="utf-8") as server:
            sequence = 0

            def call(method, params):
                nonlocal sequence
                sequence += 1
                server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": sequence, "method": method,
                                               "params": params}) + "\n")
                server.stdin.flush()
                while line := server.stdout.readline():
                    reply = json.loads(line)
                    if reply.get("id") == sequence:
                        return reply["result"]
                self.fail("MCP encerrou antes da resposta.")

            def tool(name, **args):
                result = call("tools/call", {"name": name, "arguments": args})
                return json.loads(result["content"][0]["text"]), result.get("isError", False)

            try:
                info = call("initialize", {"protocolVersion": "2025-06-18",
                                             "clientInfo": {"name": "Teste isolado", "version": "1"}})
                self.assertEqual(info["serverInfo"]["version"], operator.VERSION)
                self.assertTrue(operator.desktop_status(self.data)["ativo"])
                tools = {tool["name"]: tool for tool in call("tools/list", {})["tools"]}
                self.assertTrue(tools["exempla_status"]["annotations"]["readOnlyHint"])
                self.assertFalse(tools["exempla_worker_visual_enfileirar"].get("annotations", {}).get("readOnlyHint", False))
                config, _ = tool("exempla_configuracao")
                self.assertEqual(Path(config["diretorio_dados"]), self.data)
                result, failed = tool("exempla_criar_tarefa_operacional", id="TAREFA_SIMULADA", tipo="SIMULACAO",
                                      instrucao="Fixture da pausa, sem produção.")
                self.assertFalse(failed, result)
                operator.change(True,"painel",0,self.data)
                result, _ = tool("exempla_status")
                self.assertTrue(result["pausado_global"])
                claim, failed = tool("exempla_reivindicar_proxima_tarefa")
                self.assertFalse(failed)
                self.assertIsNone(claim["tarefa"])
                blocked, failed = tool("exempla_worker_visual_enfileirar", workflow_relativo="simulacao.json")
                self.assertTrue(failed)
                self.assertIn("pausou", blocked["erro"])
                operator.change(False, "painel", 1, self.data)
                result, _ = tool("exempla_status")
                self.assertFalse(result["pausado_global"])
                claim, failed = tool("exempla_reivindicar_proxima_tarefa", worker="Teste isolado")
                self.assertFalse(failed, claim)
                self.assertIn("TAREFA_SIMULADA", json.dumps(claim))
            finally:
                server.stdin.close()
                try:
                    server.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    server.kill()
            self.assertFalse(operator.desktop_status(self.data)["ativo"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

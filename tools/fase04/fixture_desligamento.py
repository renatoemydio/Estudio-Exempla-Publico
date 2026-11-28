"""Executa as verificações de PS-03 dentro do Windows convidado de homologação."""
import ctypes
from datetime import datetime
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
import threading
import time
from unittest.mock import patch

from homologar import DADOS, LINHA, episodio, ler, sha

RECEPTOR = "ps03.invalid.chatgpt.site"
INSUMOS = Path(r"C:\Ensaio")


def servir_sinal():
    """Receptor TLS reservado à segunda máquina descartável. Só persiste contadores de teste."""
    if os.environ.get("EXEMPLA_RECEPTOR_PS03") != "HYPERV":
        raise ValueError("O receptor exige o segundo convidado de homologação.")
    credencial = ler(INSUMOS / "credencial-temporaria.json")
    ultimo = {"total": 0}

    class NomeDoLaboratorio(socketserver.BaseRequestHandler):
        def handle(self):
            pacote, canal = self.request
            if len(pacote) < 18 or pacote[4:6] != b"\x00\x01":
                return
            pos = 12
            nomes = []
            while pos < len(pacote) and 0 < pacote[pos] <= 63:
                tamanho = pacote[pos]
                nomes.append(pacote[pos + 1:pos + 1 + tamanho].lower())
                pos += tamanho + 1
            if pos + 5 > len(pacote) or pacote[pos] != 0:
                return
            fim = pos + 5
            conhecido = b".".join(nomes) == RECEPTOR.encode("ascii")
            ipv4 = conhecido and pacote[pos + 1:fim] == b"\x00\x01\x00\x01"
            cab = pacote[:2] + struct.pack("!5H", 0x8400 if conhecido else 0x8403, 1, int(ipv4), 0, 0)
            endereco = (INSUMOS / "receptor-ip.txt").read_text("ascii").strip()
            resposta = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 20, 4) + socket.inet_aton(endereco) if ipv4 else b""
            canal.sendto(cab + pacote[12:fim] + resposta, self.client_address)

    dns = socketserver.ThreadingUDPServer(("0.0.0.0", 53), NomeDoLaboratorio)
    threading.Thread(target=dns.serve_forever, daemon=True).start()

    class Receptor(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def responder(self, codigo, obj):
            dados = json.dumps(obj).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)

        def do_POST(self):
            autenticado = hmac.compare_digest(self.headers.get("X-Exempla-Agent", ""), credencial["agent"])
            autenticado &= hmac.compare_digest(self.headers.get("OAI-Sites-Authorization", ""), "Bearer " + credencial["dispatch"])
            if not autenticado:
                return self.responder(401, {"ok": False})
            n = int(self.headers.get("Content-Length", "0"))
            if n > 512 * 1024:
                return self.responder(413, {"ok": False})
            if self.path == "/agent/heartbeat":
                carga = json.loads(self.rfile.read(n))
                controle = carga.get("producao", {}).get("controle", {})
                if carga.get("schema") != "EXEMPLA_PONTE_STATUS_V1" or type(controle.get("pausado")) is not bool:
                    return self.responder(422, {"ok": False})
                ultimo.update(total=ultimo["total"] + 1, recebido=time.time(), pausado=controle["pausado"],
                              revisao=controle["revisao"])
                return self.responder(200, {"ok": True, "operacao_protocolo": 1, "editorial_protocolo": 1})
            if self.path == "/prova-ps03":
                return self.responder(200, ultimo.copy())
            if self.path == "/agent/next":
                return self.responder(200, {"comando": None})
            self.responder(404, {"ok": False})

    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(str(INSUMOS / "ensaio.crt"), str(Path(r"C:\ChaveReceptor") / "ensaio.key"))
    servidor = ThreadingHTTPServer(("0.0.0.0", 443), Receptor)
    servidor.socket = contexto.wrap_socket(servidor.socket, server_side=True)
    servidor.serve_forever()


def provisionar_agente(raiz):
    if os.environ.get("EXEMPLA_CONVIDADO_PS03") != "HYPERV":
        raise ValueError("Somente na máquina descartável.")
    perfil = raiz / "perfil_estudio.json"
    valor = ler(perfil)
    valor["node"] = str(INSUMOS / "node.exe")
    perfil.write_text(json.dumps(valor, ensure_ascii=False), encoding="utf8")
    with (INSUMOS / "credencial-temporaria.json").open("rb") as dados:
        subprocess.run([valor["node"], raiz / "Ponte/Fonte/agente/configurar-credencial.mjs"],
                       stdin=dados, check=True, timeout=45)


def evidencia_agente(raiz, boot, pausado):
    from urllib.error import HTTPError
    from urllib.request import build_opener, HTTPSHandler, ProxyHandler, Request

    cred = ler(INSUMOS / "credencial-temporaria.json")
    contexto = ssl.create_default_context(cafile=str(INSUMOS / "ensaio.crt"))
    cliente = build_opener(ProxyHandler({}), HTTPSHandler(context=contexto))
    def consultar(headers):
        req = Request("https://" + RECEPTOR + "/prova-ps03", data=b"{}", headers=headers)
        with cliente.open(req, timeout=5) as resposta:
            return json.load(resposta)
    try:
        consultar({})
    except HTTPError as erro:
        if erro.code != 401:
            raise
    else:
        raise AssertionError("Receptor aceitou consulta sem credencial.")
    observacoes = {"estado_anterior_ao_boot": 0, "leituras_incompletas": 0}
    def sinal_novo():
        p = raiz / DADOS / "ponte_operacao_local.json"
        try:
            if p.stat().st_mtime <= boot:
                observacoes["estado_anterior_ao_boot"] += 1
                return False
            local = ler(p)
        except FileNotFoundError:
            return False
        except (UnicodeDecodeError, json.JSONDecodeError):
            # O snapshot de conexão é reemitido pelo agente. Exigir a primeira escrita válida
            # do novo boot, conservando o número de leituras inválidas antes do heartbeat.
            observacoes["leituras_incompletas"] += 1
            return False
        if not local.get("ultimo_ok") or local.get("erro") or not local.get("instancia"):
            return False
        hora = datetime.fromisoformat(local["ultimo_ok"].replace("Z", "+00:00")).timestamp()
        if hora <= boot or local.get("contrato") != 2:
            return False
        remoto = consultar({"X-Exempla-Agent": cred["agent"], "OAI-Sites-Authorization": "Bearer " + cred["dispatch"]})
        if remoto.get("recebido", 0) <= boot or remoto.get("pausado") is not pausado:
            return False
        return {"instancia": local["instancia"], "pid": local["pid"], "ultimo_ok": local["ultimo_ok"], "afericao": observacoes.copy(),
                "recusa_sem_credencial": 401, "receptor_tls": remoto, "tipo_receptor": "CONTROLE_SINTETICO_EM_OUTRO_WINDOWS"}
    try:
        return esperar(sinal_novo, 100)
    except TimeoutError as exc:
        raise TimeoutError("Agente sem confirmação nova depois do boot. " + json.dumps(observacoes)) from exc


def conferir_destino():
    from ipaddress import ip_address
    from urllib.error import HTTPError
    from urllib.request import build_opener, HTTPSHandler, ProxyHandler, Request
    esperado = os.environ["EXEMPLA_IP_RECEPTOR_PS03"]
    if not ip_address(esperado).is_private:
        raise ValueError("O receptor deve estar na rede privada dos convidados.")
    def destino():
        try:
            return {s[4][0] for s in socket.getaddrinfo(RECEPTOR, 443, socket.AF_INET)} == {esperado}
        except socket.gaierror:
            return False
    esperar(destino, 35)
    contexto = ssl.create_default_context(cafile=str(INSUMOS / "ensaio.crt"))
    cliente = build_opener(ProxyHandler({}), HTTPSHandler(context=contexto))
    try:
        cliente.open(Request("https://" + RECEPTOR + "/prova-ps03", data=b"{}"), timeout=6)
    except HTTPError as erro:
        if erro.code == 401:
            print("DNS interno, certificado e recusa de requisição sem credencial confirmados.", flush=True)
            return
        raise
    raise ValueError("Receptor não bloqueou a requisição anônima.")

def esperar(consulta, limite=90):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        valor = consulta()
        if valor:
            return valor
        time.sleep(.5)
    raise TimeoutError(consulta.__name__)

def instante_boot():
    kernel = ctypes.windll.kernel32
    kernel.GetTickCount64.restype = ctypes.c_uint64
    return round(time.time() - kernel.GetTickCount64() / 1000, 2)

def executar(etapa):
    if etapa == "credencial-efemera":
        if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
            raise ValueError("O material de teste só pode ser provisionado no executor descartável.")
        destino = Path(sys.argv[2])
        with destino.open("x", encoding="utf8") as arquivo:
            json.dump({"site": "https://" + RECEPTOR, "agent": secrets.token_urlsafe(32),
                       "dispatch": secrets.token_urlsafe(32)}, arquivo)
        return
    if etapa == "servir-sinal":
        return servir_sinal()
    if os.environ.get("EXEMPLA_CONVIDADO_PS03") != "HYPERV":
        raise ValueError("Este ensaio exige o convidado Hyper-V de homologação.")
    raiz = Path(r"C:\Lab\Perfil")
    if etapa == "conferir-destino":
        return conferir_destino()
    if etapa == "configurar-agente":
        assert ler(raiz / "ISOLATED_VALIDATION.json")["perfil"] == "HOMOLOGACAO"
        return provisionar_agente(raiz)
    observacoes = {"medir-inicial": True, "medir-pausa": True, "medir-ativo": False}
    if etapa in observacoes:
        # A aferição independente é um cliente TLS do segundo convidado. O produto conserva seu isolamento.
        afericao = evidencia_agente(raiz, instante_boot(), observacoes[etapa])
        with (raiz.parent / "Validacao" / (etapa + ".json")).open("x", encoding="utf8") as f:
            json.dump(afericao, f)
        return
    executar_no_perfil(raiz, etapa)

def executar_no_perfil(raiz, etapa, interromper=None):
    provas = raiz.parent / "Validacao"
    provas.mkdir(exist_ok=True)
    assert ler(raiz / "ISOLATED_VALIDATION.json")["perfil"] == "HOMOLOGACAO"
    dados = raiz / DADOS
    testa_agente = os.environ.get("EXEMPLA_PS03_COM_AGENTE") == "1"
    os.environ["ESTUDIO_EXEMPLA_DATA_DIR"] = str(dados)
    sys.path.insert(0, str(raiz / LINHA))
    import aplicacao_respostas as app
    import controle_operador as api
    import materiais_conferencia as materiais
    from caixa_producao import Caixa
    caixa = Caixa(dados)
    ordem = dados / "ordem_audiovisual.json"
    registro = provas / "controle-do-teste.json"
    def efeitos():
        return len(api.canonical(dados)["episodios"]["EP991"]["aprovacoes"])
    def estado(ident):
        row = caixa.obter(ident)
        ctl = api.control(dados)
        return {"kernel_boot_unix": instante_boot(), "demanda": ident, "versao": row["versao"],
                "estado": row["estado"], "ordem": ler(ordem)["id"], "prioridade": ler(ordem)["prioridade_preservada"],
                "ordem_sha256": sha(ordem), "pausado": ctl["pausado"], "revisao": ctl["revisao"], "efeitos": efeitos()}
    if etapa == "preparar":
        ep = episodio(raiz)
        episodio(raiz, "EP992")
        # O segundo episódio existe no banco e permanece fora do alcance desta ordem.
        api.write(ordem, {"id":"ORDEM-ENSAIO-PS03", "episodios":["EP991"], "prioridade_preservada":["EP991"], "ate":"APROVACAO_ROTEIRO"})
        p = ep / "EP991_candidato.txt"
        p.write_text("A bola rolou pela mesa. Rita a guardou na gaveta.", encoding="utf8")
        app.chamar_nucleo(dados, "exempla_registrar_artefato", {"episodio":"EP991", "tipo":"ROTEIRO_CANDIDATO",
                         "checksum":sha(p), "status":"CANDIDATO", "caminho_relativo":p.relative_to(raiz).as_posix()})
        pedido = materiais.portao_roteiro("EP991", api.canonical(dados)["episodios"]["EP991"])
        pedido["ordem"] = ler(ordem)["id"]
        ident = caixa.propor("porta-ps03", pedido)
        ver = caixa.obter(ident)["versao"]
        msg = "simulador-ps03-" + ident
        caixa.marcar(ident, ver, "RECEBIDO", msg+"-recebido")
        caixa.marcar(ident, ver, "APRESENTADO", msg, {"canal":"CHATGPT","destino":"simulador do convidado descartável",
                    "mensagem":msg,"versao":ver,"arquivos":[sha(p)]})
        caixa.responder(ident, ver, {"tipo":"DECISAO_HUMANA","autor":"RENATO","simulado":True,"ambiente":"HOMOLOGACAO",
                        "resultado":"APROVADO","declaracao":"Sim.","referencia_mensagem":msg+"-resposta",
                        "resposta_a":msg,"checkpoint_sha256":sha(p)})
        assert api.control(dados)["pausado"] and efeitos()==0
        api.write(registro, {"id":ident, "primeiro_boot":estado(ident)})
        return
    anterior = ler(registro)
    ident = anterior["id"]
    if etapa == "sinal-inicial":
        anterior["agente"] = ler(provas / "medir-inicial.json")
        api.write(registro, anterior)
        return
    if etapa == "cortar-ativo":
        chamar = app.chamar_nucleo
        def apos_efeito(data, nome, args):
            resultado = chamar(data, nome, args)
            if nome == "exempla_registrar_aprovacao":
                ponto = estado(ident)
                assert ponto["efeitos"]==1 and ponto["estado"]=="RESPOSTA_AGUARDANDO_APLICACAO" and not ponto["pausado"]
                api.write(provas / "corte-em-andamento.json", ponto)
                if interromper is not None:
                    interromper()
                time.sleep(240)
                raise TimeoutError("O hospedeiro não interrompeu o convidado durante o efeito.")
            return resultado
        with api.locked(dados):
            api.change(False, "painel", api.control(dados)["revisao"], dados)
            with patch.object(app, "chamar_nucleo", side_effect=apos_efeito):
                app.aplicar(dados, api, caixa, caixa.obter(ident))
        raise AssertionError("O processo deveria ter terminado com o desligamento.")
    # O arquivo de atividade deve ter sido atualizado neste boot pelo executor aberto pelo atalho.
    def sessao_nova():
        ponte = dados / "atividade_ponte.json"
        painel = dados / "sessao_painel.json"
        if not all(p.is_file() and p.stat().st_mtime > instante_boot() for p in (ponte, painel)):
            return False
        return ler(painel).get("versao")=="1.0.0.0" and bool(ler(ponte).get("pid"))
    esperar(sessao_nova)
    if etapa == "reabertura-pausada":
        time.sleep(4)
        atual = estado(ident)
        base = anterior["primeiro_boot"]
        assert atual["kernel_boot_unix"] > base["kernel_boot_unix"] + 1
        assert {k:v for k,v in atual.items() if k!="kernel_boot_unix"} == {k:v for k,v in base.items() if k!="kernel_boot_unix"}
        if testa_agente:
            atual["agente"] = ler(provas / "medir-pausa.json")
            assert atual["agente"]["instancia"] != anterior["agente"]["instancia"]
            assert atual["agente"]["receptor_tls"]["total"] > anterior["agente"]["receptor_tls"]["total"]
        api.write(provas / "reabertura-pausada.json", atual)
    elif etapa == "reabertura-ativa":
        try:
            esperar(lambda:caixa.obter(ident)["estado"]=="APLICADA")
        except TimeoutError:
            row=caixa.obter(ident)
            log=dados/"servico_producao.log"
            diagnostico={"estado_atual":estado(ident),"tentativas":row["tentativas"],"erro":row["erro"],
                         "eventos":[e["tipo"] for e in caixa.eventos(ident)],
                         "executor":ler(dados/"atividade_ponte.json"),
                         "log":log.read_text(encoding="utf8",errors="replace")[-2000:] if log.is_file() else ""}
            api.write(provas/"diagnostico.json",diagnostico)
            print(json.dumps(diagnostico,ensure_ascii=True),flush=True)
            raise
        atual = estado(ident)
        corte = ler(provas / "corte-em-andamento.json")
        assert atual["kernel_boot_unix"] > corte["kernel_boot_unix"] + 1
        for k in ("demanda","versao","ordem","ordem_sha256","prioridade","pausado","revisao","efeitos"):
            assert atual[k]==corte[k], k
        resultado = caixa.obter(ident)
        assert resultado["recibo"]["sha256"] and sum(e["tipo"]=="APLICADA" for e in caixa.eventos(ident))==1
        assert not api.canonical(dados)["episodios"]["EP992"]["aprovacoes"]
        atual.update(recibo_sha256=resultado["recibo"]["sha256"],eventos_de_aplicacao=1,efeitos_no_episodio_fora_da_ordem=0)
        if testa_agente:
            anterior_agente = ler(provas / "reabertura-pausada.json")["agente"]
            atual["agente"] = ler(provas / "medir-ativo.json")
            assert atual["agente"]["instancia"] not in (anterior["agente"]["instancia"], anterior_agente["instancia"])
            assert atual["agente"]["receptor_tls"]["total"] > anterior_agente["receptor_tls"]["total"]
        api.write(provas / "resultado-desligamento.json", {"primeiro_boot":anterior["primeiro_boot"],
                     "reabertura_pausada":ler(provas / "reabertura-pausada.json"),"corte_ativo":corte,"reabertura_ativa":atual})
    else:
        raise ValueError("Etapa inválida.")

if __name__=="__main__":
    executar(sys.argv[1])

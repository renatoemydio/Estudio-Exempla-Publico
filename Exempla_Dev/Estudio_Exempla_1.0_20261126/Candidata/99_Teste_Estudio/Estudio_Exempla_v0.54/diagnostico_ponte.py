"""Demanda de serviço. A recepção e o registro deste diagnóstico não acionam episódios."""
from datetime import datetime, timezone
import time

from caixa_producao import digest


ETAPA = "DIAGNOSTICO_DA_PONTE"
SITE = "https://estudio.example.invalid"
ESPELHO = "https://drive.google.com/file/d/CONFIGURAR_DRIVE_13464D1F/view"
IDADE_MAXIMA = 90


def instante(valor):
    try:
        data = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("O sinal precisa de data, hora e fuso.") from exc
    if data.tzinfo is None:
        raise ValueError("O sinal precisa indicar seu fuso.")
    return data.timestamp()


def sinal_atual(ultimo):
    try:
        idade = time.time() - instante(ultimo)
    except ValueError:
        return False
    return -5 <= idade <= IDADE_MAXIMA


def estado_conexao(data,api):
    sinal = api.read(data / "ponte_operacao_local.json", {})
    try:
        idade = round(time.time() - instante(sinal.get("ultimo_ok")), 2)
    except ValueError:
        idade = None
    ativo = idade is not None and 0 <= idade < 45 and not sinal.get("erro") and not sinal.get("encerrado")
    return {**sinal, "conectado":bool(ativo), "idade_segundos":idade, "prazo_segundos":45}


def sinais_canais(desktop, ponte, caixa, espelho, api):
    agora = time.time()
    def sinal(origem, valor, prazo, disponivel=True):
        try:
            epoch = instante(valor) if isinstance(valor,str) else float(valor)
            idade = round(agora-epoch,2)
        except (ValueError, TypeError, OSError):
            idade = None
        atual = bool(disponivel and idade is not None and 0 <= idade <= prazo)
        return {"origem":origem,"idade_segundos":idade,"prazo_segundos":prazo,"atual":atual,
                "estado":"ATUAL" if atual else ("ULTIMO_REGISTRO" if idade is not None else "SEM_SINAL")}
    try:
        drive = api.read(espelho/"estado.txt",{})
    except (OSError,ValueError):
        drive = {}
    return {"desktop":sinal("MCP local",desktop.get("epoch"),25,desktop.get("ativo")),
            "web":sinal("Agente Windows e Site",ponte.get("ultimo_ok"),45,ponte.get("conectado")),
            "drive":sinal("Arquivo do espelho Drive",drive.get("atualizado_em"),60,drive.get("sincronizada") is True),
            "consumidor":sinal("Recibo do consumidor",caixa.get("ultima_leitura_epoch"),4200)}

def demanda(data, api, ordem):
    ponte = api.read(data / "ponte_operacao_local.json", {})
    ultimo = ponte.get("ultimo_ok")
    if not ordem.get("id") or not ponte or (not ultimo and not ponte.get("erro")) or sinal_atual(ultimo):
        return None
    controle = api.control(data)
    return {
        "etapa": ETAPA, "escopo": "SERVICO", "episodio": None, "cena": None,
        "ordem": ordem["id"], "responsavel": "CHATGPT", "arquivos": [],
        "motivo": ("O computador perdeu a confirmação recente da ponte privada." if ultimo
                   else "O agente comunicou falha antes da primeira confirmação da ponte privada."),
        "tentado": "O Estúdio consultou o último sinal persistido e conferiu o controle do operador.",
        "ultimo_sinal_local": ultimo, "pausado": controle["pausado"],
        "revisao_operador": controle["revisao"], "site": SITE, "espelho": ESPELHO,
        "acao_esperada": "Consulte a ponte Web e leia o espelho do Drive. Devolva o estado de conexão, "
                         "o instante do último sinal Web, a ordem, a revisão e a pausa do espelho, "
                         "a hora de atualização do espelho e uma orientação técnica. Preserve a fila.",
    }


def eh_servico(pedido):
    return (pedido.get("escopo") == "SERVICO" and pedido.get("etapa") == ETAPA
            and pedido.get("episodio") is None and pedido.get("responsavel") == "CHATGPT")


def conferir(pedido, resposta, data, api, recebido_em=None):
    if not eh_servico(pedido) or resposta.get("tipo") != ETAPA:
        raise ValueError("Resposta incompatível com o diagnóstico de serviço.")
    if resposta.get("demanda_sha256") != digest(pedido):
        raise ValueError("O diagnóstico pertence a outra versão da demanda.")
    if type(resposta.get("web_conectada")) is not bool or type(resposta.get("pausado_espelho")) is not bool:
        raise ValueError("As observações da Web e do Drive precisam indicar seus estados.")
    controle = api.control(data)
    if (type(resposta.get("revisao_espelho")) is not int
            or resposta["revisao_espelho"] != controle["revisao"]
            or resposta["pausado_espelho"] != controle["pausado"]
            or resposta.get("ordem_espelho") != pedido["ordem"]
            or resposta.get("ordem_espelho") != api.read(data / "ordem_audiovisual.json")["id"]):
        raise ValueError("O estado informado pelo espelho diverge da ordem ou da revisão do operador.")
    agora = time.time() if recebido_em is None else recebido_em
    web = instante(resposta["ultimo_sinal_web_utc"]) if resposta.get("ultimo_sinal_web_utc") is not None else None
    espelho = instante(resposta.get("atualizado_espelho_utc"))
    observado = instante(resposta.get("observado_em_utc"))
    if not -30 <= agora - observado <= 600 or not -30 <= observado - espelho <= IDADE_MAXIMA:
        raise ValueError("As leituras precisam identificar uma amostra recente do espelho.")
    if (web is not None and web > observado + 30) or (resposta["web_conectada"] and (web is None or observado-web > IDADE_MAXIMA)):
        raise ValueError("A indicação de conexão diverge do horário do sinal Web.")
    orientacao = resposta.get("orientacao")
    if not isinstance(orientacao, str) or not 20 <= len(orientacao.strip()) <= 1200:
        raise ValueError("Falta a orientação técnica para o Estúdio.")
    return {
        "estado": "DIAGNOSTICO_CONFERIDO", "web_conectada": resposta["web_conectada"],
        "pausado": controle["pausado"], "revisao": controle["revisao"], "ordem": pedido["ordem"],
        "observado_em_utc": datetime.fromtimestamp(observado, timezone.utc).isoformat(),
        "orientacao": orientacao.strip(), "acao_em_episodios": False, "aprovacao_humana": False,
    }

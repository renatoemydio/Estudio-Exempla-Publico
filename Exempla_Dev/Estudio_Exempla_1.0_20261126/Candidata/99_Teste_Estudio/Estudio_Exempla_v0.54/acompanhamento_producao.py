"""Progresso produtivo separado do sinal de vida; avisos locais, sem enviar mensagens."""
import hashlib
import json
from datetime import datetime
import time
import lote_audiovisual as lote

ARQUIVO = "continuidade_producao.json"
ESPERA_MAXIMA = 15 * 60
EM_EXECUCAO = {"RENDERIZANDO", "NA_FILA_DO_MOTOR", "CONCILIANDO", "PERSISTINDO"}


def registrar(data, api, estado, dados):
    now = time.time()
    ordem = api.read(data / "ordem_audiovisual.json", {})
    progress = []
    for code in ordem.get("episodios", []):
        try:
            _, ctrl, manifest, _ = lote.dados(code)
            checkpoint = ctrl / (code + "_CHECKPOINT_AUDIOVISUAL.json")
            progress.append((code, lote.sha(manifest), lote.sha(checkpoint) if checkpoint.is_file() else None))
        except (OSError, ValueError, KeyError):
            progress.append((code, "indisponivel"))
    last_output = api.read(data / "ultima_persistencia_audiovisual.json", {})
    signature = hashlib.sha256(json.dumps([ordem.get("id"), progress, last_output], sort_keys=True).encode()).hexdigest()
    previous = api.read(data / ARQUIVO, {})
    changed = previous.get("assinatura") != signature or previous.get("ordem") != ordem.get("id")
    last_progress = now if changed else previous.get("ultimo_avanco_epoch", now)
    elapsed = 0 if changed else previous.get("espera_elegivel_segundos", 0)
    # Tempo sem processo ou entre reinícios não é contabilizado como trabalho ativo.
    delta = max(0, min(30, now - previous.get("medido_epoch", now)))
    eligible = estado in {"PREPARANDO", "AGUARDA_GPU", "AGUARDA_MOTOR"}
    if eligible and previous.get("elegivel"):
        elapsed += delta
    elif not eligible:
        elapsed = 0
    alert = None
    if eligible and elapsed >= ESPERA_MAXIMA:
        alert = "Há trabalho elegível sem avanço há pelo menos 15 minutos. Conferir o impedimento indicado."
    job = api.read(data / "execucao_audiovisual.json", {})
    if estado in EM_EXECUCAO and job.get("preparado_em"):
        try:
            start = datetime.fromisoformat(job["preparado_em"]).timestamp()
            timeout = api.read(data / "workers_config.json", {}).get("visual", {}).get("timeout_segundos", 1800)
            if now - start > timeout:
                alert = "A geração excedeu o prazo previsto. Conferir a tentativa existente antes de reenviar."
        except (ValueError, TypeError):
            alert = "Prazo da geração inválido; conferência necessária."
    if estado == "AGUARDA_REVISAO_EDITORIAL":
        alert = "Uma avaliação exige revisão editorial; consulte o episódio e a cena indicados."
    value = {"schema": "CONTINUIDADE_V1", "ordem": ordem.get("id"), "assinatura": signature,
             "ultimo_avanco_epoch": last_progress, "medido_epoch": now, "estado": estado,
             "elegivel": eligible, "espera_elegivel_segundos": elapsed, "alerta": alert,
             "episodio": dados.get("episodio"), "cena": dados.get("cena")}
    api.write(data / ARQUIVO, value)
    return value


def resumo(estado, ordem, continuity):
    if estado == "PAUSADO":
        label = "PAUSADO"
    elif estado == "CHECKPOINT_ATINGIDO" and ordem.get("ate") == "APROVACAO_AUDIOVISUAL":
        label = "AGUARDA_APROVACAO_HUMANA"
    elif estado in {"AGUARDA_REVISAO_EDITORIAL", "AGUARDA_REVISAO_SEQUENCIA","BLOQUEADO_DIRECAO_VISUAL","VINCULO_APROVACAO_PENDENTE"}:
        label = "AGUARDA_CHATGPT"
    elif estado == "RECUPERANDO_AUDITORIA":
        label = "RECUPERANDO_AVALIACAO"
    elif estado in {"RENDERIZANDO", "PERSISTINDO"}:
        label = "EM_EXECUCAO" if not continuity.get("alerta") else "FALHA_OPERACIONAL"
    elif estado in {"PREPARANDO","AGUARDA_AUDITORIA_INTERNA"}:
        label = "TRABALHO_DISPONIVEL"
    elif estado in {"NA_FILA_DO_MOTOR","CONCILIANDO","AGUARDA_GPU","AGUARDA_MOTOR"}:
        label = "AGUARDANDO_RECURSOS"
    elif estado == "RESPOSTA_AGUARDANDO_APLICACAO":
        label = estado
    elif estado in {"ENVIO_INCERTO","BLOQUEADO_MOTOR","BLOQUEADO","BLOQUEADO_MANIFESTO"}:
        label = "FALHA_OPERACIONAL"
    elif estado in {"SEM_ORDEM", "TRABALHADOR_INATIVO"}:
        label = estado
    elif estado in {"AGUARDA_APROVACAO_HUMANA","TRABALHO_CONCLUIDO"}:
        label = estado
    elif estado in {"AGUARDA_MAPA_CONVERGENCIA","AGUARDA_PREPARACAO_EDITORIAL"}:
        label = "AGUARDA_CHATGPT"
    elif estado in {"PREPARAR_PREVIA","FECHAR_ENTREGA"}:
        label = "TRABALHO_DISPONIVEL"
    elif estado == "CHECKPOINT_ATINGIDO":
        label = "CHECKPOINT_ATINGIDO"
    else:
        label = "BLOQUEADO"
    acoes = {"AGUARDANDO_RECURSOS":"Conferir a disponibilidade do recurso e o ID da tentativa.",
             "FALHA_OPERACIONAL":"Consultar a causa e conciliar o resultado antes de repetir.",
             "AGUARDA_CHATGPT":"Abrir a demanda e examinar o material desta revisão.",
             "AGUARDA_APROVACAO_HUMANA":"Aguardar a manifestação no portão apresentado.",
             "EM_EXECUCAO":"Acompanhar a tentativa identificada no motor.",
             "SEM_ORDEM":"Selecionar episódios e registrar a ordem.",
             "TRABALHADOR_INATIVO":"Conferir o último sinal e reabrir a sessão.",
             "PAUSADO":"Conferir a ordem antes de retomar.",
             "TRABALHO_CONCLUIDO":"Conferir o recibo e a última persistência."}
    return {"situacao_producao": label, "acao_cabivel":acoes.get(label,"Conferir a etapa e o próximo trabalho admitido."),
            "ultimo_avanco_epoch": continuity.get("ultimo_avanco_epoch"),
            "espera_elegivel_segundos": continuity.get("espera_elegivel_segundos", 0),
            "alerta": continuity.get("alerta") if estado != "PAUSADO" else None}

"""Executa as verificações de PS-03 dentro do Windows convidado de homologação."""
import ctypes
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

from homologar import DADOS, LINHA, episodio, ler, sha

def esperar(consulta, limite=90):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        valor = consulta()
        if valor:
            return valor
        time.sleep(.5)
    raise TimeoutError(consulta.__name__)

def executar(etapa):
    if os.environ.get("EXEMPLA_CONVIDADO_PS03") != "HYPERV":
        raise ValueError("Este ensaio exige o convidado Hyper-V de homologação.")
    executar_no_perfil(Path(r"C:\Lab\Perfil"), etapa)

def executar_no_perfil(raiz, etapa, interromper=None):
    provas = raiz.parent / "Validacao"
    provas.mkdir(exist_ok=True)
    assert ler(raiz / "ISOLATED_VALIDATION.json")["perfil"] == "HOMOLOGACAO"
    dados = raiz / DADOS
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
    def instante_boot():
        kernel = ctypes.windll.kernel32
        kernel.GetTickCount64.restype = ctypes.c_uint64
        return round(time.time() - kernel.GetTickCount64() / 1000, 2)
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
        api.write(provas / "resultado-desligamento.json", {"primeiro_boot":anterior["primeiro_boot"],
                     "reabertura_pausada":ler(provas / "reabertura-pausada.json"),"corte_ativo":corte,"reabertura_ativa":atual})
    else:
        raise ValueError("Etapa inválida.")

if __name__=="__main__":
    executar(sys.argv[1])

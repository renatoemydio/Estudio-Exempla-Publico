"""Confronta os sinais, os arquivos da fila e as situações projetadas nas telas WinForms."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import time

from homologar import DADOS, LINHA, episodio, ler, registrar, salvar


def executar(root,dist,saida):
    import controle_operador as api
    import trabalhador_audiovisual as worker
    import projetos_exempla as proj
    from caixa_producao import Caixa
    ep=episodio(root)
    ep2=episodio(root,"EP992")
    data=root/DADOS
    cfg={"id":"ordem-fila","episodios":["EP992","EP991"],"ate":"CENAS_GERADAS"}
    salvar(data/"ordem_audiovisual.json",cfg)
    salvar(data/"controle_operador.json",{"pausado":False,"revisao":9,"eventos":[]})
    for e,n in ((ep,1),(ep2,2)):
        code=e.name[:5]
        ctrl=e/"99_Work/01_Controle"
        ctrl.mkdir(parents=True)
        (ctrl/"candidata.png").write_bytes(b"persistida")
        linhas=["cena;arquivo_candidato;arquivo_bruto;auditoria","01;candidata.png;;JULGADA"]
        if n==2: linhas.append("02;;;PENDENTE")
        (ctrl/(code+"_MANIFESTO-DE-CENAS.csv")).write_text("\n".join(linhas)+"\n",encoding="utf-8")
    now=datetime.now(timezone.utc)
    def sinais(delta, sync=True):
        dt=now+timedelta(seconds=delta)
        salvar(data/"atividade_mcp_desktop.json",{"ativo":True,"epoch":dt.timestamp(),"quando":dt.isoformat(),"cliente":"cliente de ensaio"})
        salvar(data/"ponte_operacao_local.json",{"ultimo_ok":dt.isoformat(),"encerrado":False})
        salvar(root/"Espelho_Simulado/estado.txt",{"sincronizada":sync,"atualizado_em":dt.isoformat()})
        Caixa(data).canal("consumidor",{"origem":"leitor técnico"})
    sinais(-2)
    def snap():
        return api.snapshot(data)
    s=snap()
    assert set(s["sinais_canais"])=={"desktop","web","drive","consumidor"}
    assert all(v["atual"] for v in s["sinais_canais"].values())
    fila=s["episodios_da_fila"]
    assert [i["id"] for i in fila][:2]==cfg["episodios"] and [x["candidatas"] for x in fila[:2]]==[1,1]
    assert fila[0]["abertas"]==["02"] and fila[1]["abertas"]==[]
    assert proj.projetar(s,api.canonical(data),data,api)["episodios_da_fila"]==fila
    grupos=[]
    for nome,arquivo in [("desktop",data/"atividade_mcp_desktop.json"),("web",data/"ponte_operacao_local.json"),
                        ("drive",root/"Espelho_Simulado/estado.txt")]:
        antes=arquivo.read_bytes()
        if nome=="desktop": salvar(arquivo,{"ativo":True,"epoch":(now-timedelta(hours=2)).timestamp()})
        else:
            chave="ultimo_ok" if nome=="web" else "atualizado_em"
            salvar(arquivo,{chave:(now-timedelta(hours=2)).isoformat(),"sincronizada":True})
        q=snap()["sinais_canais"]
        assert not q[nome]["atual"] and all(x["atual"] for k,x in q.items() if k!=nome)
        grupos.append(nome);arquivo.write_bytes(antes)
    sinais(-1,False)
    assert not snap()["sinais_canais"]["drive"]["atual"]
    sinais(-1)
    caixa=Caixa(data)
    with caixa.transacao() as db: db.execute("UPDATE canal SET quando=0 WHERE nome='consumidor'")
    assert not snap()["sinais_canais"]["consumidor"]["atual"]
    salvar(data/"ultima_persistencia_audiovisual.json",{"episodio":"EP992","cena":"01","arquivo":"candidata.png","sha256":"e"*64})
    quadros=[]
    estados={"SEM_ORDEM":"SEM_ORDEM","PREPARANDO":"TRABALHO_DISPONIVEL","AGUARDA_GPU":"AGUARDANDO_RECURSOS",
        "AGUARDA_MOTOR":"AGUARDANDO_RECURSOS","AGUARDA_REVISAO_EDITORIAL":"AGUARDA_CHATGPT","AGUARDA_APROVACAO_HUMANA":"AGUARDA_APROVACAO_HUMANA",
        "ENVIO_INCERTO":"FALHA_OPERACIONAL","RENDERIZANDO":"EM_EXECUCAO","TRABALHO_CONCLUIDO":"TRABALHO_CONCLUIDO"}
    for estado,esperado in estados.items():
        props={"ordem_execucao":cfg["id"],"episodio":"EP992","cena":"02"}
        if estado=="RENDERIZANDO":
            props["prompt_id"]="trabalho-confirmado"
            salvar(data/"execucao_audiovisual.json",{**props,"ordem":cfg["id"],"estado":"ACEITA_PELO_MOTOR"})
        worker.sinal(data,api,estado,**props)
        ret=snap()
        assert ret["producao"]["situacao_producao"]==esperado and ret["producao"]["acao_cabivel"]
        assert ret["producao"]["ultimo_avanco_epoch"] and ret["producao"]["ultimo_sinal"]
        quadros.append(ret)
    worker.sinal(data,api,"RENDERIZANDO",episodio="EP992",cena="02",prompt_id="sem-confirmação",ordem_execucao=cfg["id"])
    assert snap()["producao"]["situacao_producao"]!="EM_EXECUCAO"
    worker.sinal(data,api,"AGUARDA_APROVACAO_HUMANA",episodio="EP992",cena="02")
    assert not (data/"tentativas_workers.sqlite3").is_file()
    worker.sinal(data,api,"PREPARANDO",episodio="EP992",cena="02")
    assert snap()["producao"]["situacao_producao"]=="TRABALHO_DISPONIVEL"
    sinal=ler(data/worker.SINAL);salvar(data/worker.SINAL,{**sinal,"epoch":0})
    quadros.append(snap())
    assert quadros[-1]["producao"]["situacao_producao"]=="TRABALHADOR_INATIVO"
    salvar(data/"ordem_audiovisual.json",{})
    quadros.append(snap())
    salvar(root.parent/"Validacao/Estados_de_painel_ensaio.json",quadros)
    registrar(saida,"operacao",dist,{"OP-03":{"situacoes":list(estados),"mais":["sinal vencido","fila sem ordem"],"quadros":len(quadros)},
        "OP-04":{"sinais_testados":grupos+["consumidor"],"drive_sem_sincronizacao":True},
        "OP-05":{"fila":cfg["episodios"],"cenas_abertas":fila[0]["abertas"],"candidatas":[x["candidatas"] for x in fila[:2]]},
        "OP-11":{"espera_humana_sem_tentativa":True,"motor_sem_id":True,"causa_desbloqueada":"TRABALHO_DISPONIVEL"}})


def conferir_janela(root, resultado):
    from homologar import cli
    app=root/LINHA
    env={**os.environ,"ESTUDIO_EXEMPLA_DATA_DIR":str(root/DADOS),"EXEMPLA_VALIDACAO_MCP_NATIVO":"1"}
    inicio=subprocess.STARTUPINFO()
    inicio.dwFlags|=subprocess.STARTF_USESHOWWINDOW
    inicio.wShowWindow=0
    try:
        cli(app/"Estudio_Exempla_Painel.exe","--verificar-apresentacao",cwd=app,env=env,startupinfo=inicio)
        tela=ler(root.parent/"Validacao/Painel_1_0.json")
        casos=tela["estados_em_ensaio"]
        assert tela["leu_o_estado"] and len(casos)==resultado["criterios"]["OP-03"]["quadros"]
        for c in casos:
            assert c["exibido"] and c["acao"] and "Drive" in c["canais"]
        assert "EP992" in casos[0]["fila"] and "EP991" in casos[0]["fila"]
        resultado["criterios"]["OP-03"]["tela"]=[x["exibido"] for x in casos]
        resultado["criterios"]["OP-05"]["fila_exibida"]=casos[0]["fila"]
    finally:
        cli(os.sys.executable,"-B",app/"controle_operador.py","encerrar",str(ler(root/DADOS/"controle_operador.json")["revisao"]),cwd=app,env=env,check=False)
        d=root/DADOS
        salvar(d/"encerramento_sessao.json",{"origem":"HOMOLOGACAO","motivo":"fim da verificação da janela"})
        sinal=d/"atividade_ponte.json"
        if sinal.is_file():
            import ctypes
            from ctypes import wintypes
            k=ctypes.WinDLL("kernel32",use_last_error=True)
            k.OpenProcess.restype=wintypes.HANDLE
            handle=k.OpenProcess(0x100000,False,int(ler(sinal)["pid"]))
            if handle:
                try:
                    assert k.WaitForSingleObject(wintypes.HANDLE(handle),15000)==0,"Coordenador de ensaio não encerrou."
                finally: k.CloseHandle(wintypes.HANDLE(handle))

"""Falhas de arquivo e de confirmação, rotação e retomada no coordenador instalado."""
from concurrent.futures import ThreadPoolExecutor
from errno import ENOSPC
from pathlib import Path
import shutil
from unittest.mock import patch

from homologar import DADOS, episodio, ler, mcp, recusa, registrar, salvar, sha


def executar(root, dist, saida):
    import controle_operador as api
    import recuperacao_dados as rec
    from aplicacao_respostas import chamar_nucleo
    from caixa_producao import Caixa
    from trabalhador_audiovisual import escolher
    data=root/DADOS
    ep=episodio(root)
    def core(tool, **k):
        return chamar_nucleo(data,"exempla_"+tool,k)
    core("registrar_aprovacao",episodio="EP991",gate="SCRIPT_APPROVAL",resultado="REJEITADO",comentario="ENSAIO-ANTES")
    ordem={"id":"ordem-do-ensaio","episodios":["EP991"],"prioridade_preservada":["EP991"],"ate":"APROVACAO_ROTEIRO"}
    salvar(data/"ordem_audiovisual.json",ordem)
    for i in range(32):
        core("registrar_comando",id="ens-"+str(i),tipo="ENSAIO",instrucao="Registrar mutação fictícia.")
    fotos=sorted((data/"Backups").glob("estado_*.json"))
    assert len(fotos)==30 and len(ler(fotos[-1])["episodios"]["EP991"]["aprovacoes"])==1
    foto=data/"antes-da-decisao.json"
    shutil.copyfile(fotos[-1],foto)
    core("registrar_aprovacao",episodio="EP991",gate="SCRIPT_APPROVAL",resultado="APROVADO",comentario="ENSAIO-DEPOIS")
    ativo=data/rec.ESTADO
    esperado=sha(ativo)
    ativo.write_bytes(b"{")
    import sys
    sys.path.insert(0,str(dist))
    import instalacao_perfil as inst
    ret=inst.restaurar_dados(root,foto.relative_to(root).as_posix(),"recuperados/estado.json")
    restaurado=root/"recuperados/estado.json"
    assert sha(restaurado)==esperado and ativo.read_bytes()==b"{"
    assert [x["comentario"] for x in ler(restaurado)["episodios"]["EP991"]["aprovacoes"]]==["ENSAIO-ANTES","ENSAIO-DEPOIS"]
    assert recusa(inst.restaurar_dados,root,foto.relative_to(root).as_posix(),"recuperados/estado.json")
    shutil.copyfile(restaurado,ativo)
    controle=data/api.STATE
    previo=controle.read_bytes()
    with patch("os.fsync",side_effect=OSError(ENOSPC,"Sem espaço no volume de ensaio")):
        assert recusa(api.change,False,"painel",api.control(data)["revisao"],data)
    assert controle.read_bytes()==previo
    revision=api.control(data)["revisao"]
    with ThreadPoolExecutor(2) as pool:
        futuros=[pool.submit(api.change,False,origem,revision,data) for origem in ("painel","desktop")]
        resultados=[]
        for f in futuros:
            try: resultados.append(f.result()["revisao"])
            except ValueError: resultados.append("SUPERADA")
    assert resultados.count(revision+1)==1 and resultados.count("SUPERADA")==1
    pos=api.control(data)["revisao"]
    estado=api.change(True,"painel",pos,data)
    assert escolher(data,api,ordem)[0]=="PAUSADO" and mcp(root,"reivindicar_proxima_tarefa")["pausado_global"]
    checkpoint={"tentativa":"ensaio-em-voo","episodio":"EP991","cena":"03","estado":"ENVIO_INICIADO"}
    salvar(data/"execucao_audiovisual.json",checkpoint)
    assert mcp(root,"status")["pausado_global"]
    api.change(False,"painel",estado["revisao"],data)
    assert ler(data/"ordem_audiovisual.json")==ordem and ler(data/"execucao_audiovisual.json")==checkpoint
    api.change(True,"painel",api.control(data)["revisao"],data)
    identificador=Caixa(data).propor("uma-intencao",{"responsavel":"CHATGPT","etapa":"EXERCICIO"})
    box=Caixa(data); ver=box.obter(identificador)["versao"]
    box.marcar(identificador,ver,"RECEBIDO","fixture recebida")
    box.responder(identificador,ver,{"tipo":"EXERCICIO"})
    with patch.object(Caixa,"log",side_effect=OSError(ENOSPC,"falha no diário")):
        assert recusa(box.resultado,identificador,{"arquivo":"teste"})
    assert Caixa(data).obter(identificador)["recibo"] is None
    for _ in range(2): assert Caixa(data).resultado(identificador,{"arquivo":"teste"})["estado"]=="APLICADA"
    assert sum(e["tipo"]=="APLICADA" for e in box.eventos(identificador))==1
    registrar(saida,"estado",dist,{"PS-08":{"mutacoes":32,"backups":len(fotos),"decisoes_reconciliadas":2,
        "restauro_em_novo_destino":True,"sha256":ret["sha256"]},
        "PS-04":{"falha_fsync":ENOSPC,"arquivo_anterior_integro":True,"transacao_sqlite_revertida":True,"recibo_unico":True},
        "OP-07":{"comandos_concorrentes":resultados,"pausa_bloqueou_admissao":True,"ordem_e_cena_preservadas":True}})

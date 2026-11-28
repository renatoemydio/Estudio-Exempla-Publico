"""Reconcilia efeito nativo após interrupção e verifica a pausa e o limite de reaplicações."""
from unittest.mock import patch
from uuid import uuid4
from homologar import DADOS,episodio,mcp,registrar,salvar,sha

def executar(root,dist,saida):
    import aplicacao_respostas as app
    import controle_operador as api
    from caixa_producao import Caixa
    import materiais_conferencia as mat
    import lote_audiovisual as lote
    ep=episodio(root);data=root/DADOS;code="EP991";order={"id":"ORDEM_HOMOLOGACAO","ate":"APROVACAO_ROTEIRO","episodios":[code]}
    salvar(data/"ordem_audiovisual.json",order)
    p=ep/(code+"_candidato.txt");p.write_text("A carta caiu da mesa. Rita a recolheu e guardou na gaveta.",encoding="utf8")
    original=p.read_bytes();crc=sha(p)
    app.chamar_nucleo(data,"exempla_registrar_artefato",{"episodio":code,"tipo":"ROTEIRO_CANDIDATO","checksum":crc,
                     "status":"CANDIDATO","caminho_relativo":p.relative_to(root).as_posix()})
    req=mat.portao_roteiro(code,api.canonical(data)["episodios"][code])
    req.update(ordem=order["id"])
    box=Caixa(data)
    api.change(False,"painel",api.control(data)["revisao"],data)
    def novo(chave,pausar=False):
        ident=box.propor(chave,req);row=box.obter(ident);b={"id":ident,"versao":row["versao"]}
        def chamar(acao,**kw):return mcp(root,"responder_demanda",{**b,"acao":acao,**kw})
        msg="fixture-"+ident
        chamar("RECEBIDO",prova=msg+"-rede")
        assert box.obter(ident)["marca"]=="RECEBIDO" and not box.obter(ident)["resposta"]
        apresent={"canal":"CHATGPT","destino":"simulador isolado","mensagem":msg,"versao":b["versao"],"arquivos":[crc]}
        chamar("APRESENTADO",prova=msg,apresentacao=apresent)
        if pausar: api.change(True,"painel",api.control(data)["revisao"],data)
        voto={"tipo":"DECISAO_HUMANA","autor":"RENATO","simulado":True,"ambiente":"HOMOLOGACAO","resultado":"APROVADO","declaracao":"Sim.",
              "referencia_mensagem":msg+"-resposta","resposta_a":msg,"checkpoint_sha256":crc}
        chamar("RESPONDER",resposta=voto)
        return ident,lambda:chamar("RESPONDER",resposta=voto)
    ident,repetir=novo("uma-vez",True)
    def aplicar(i):
        cx=Caixa(data)
        return app.aplicar(data,api,cx,cx.obter(i))
    assert aplicar(ident)["estado"]=="RESPOSTA_AGUARDANDO_APLICACAO" and not api.canonical(data)["episodios"][code]["aprovacoes"]
    api.change(False,"painel",api.control(data)["revisao"],data)
    real=app.chamar_nucleo
    def corte(data,nome,args):
        real(data,nome,args)
        if nome=="exempla_registrar_aprovacao": raise OSError("Corte entre commit do núcleo e recibo SQLite.")
    with patch.object(app,"chamar_nucleo",side_effect=corte):
        interrompido=aplicar(ident)
    assert interrompido["estado"]=="RESPOSTA_AGUARDANDO_APLICACAO" and len(api.canonical(data)["episodios"][code]["aprovacoes"])==1,interrompido.get("erro")
    estado=aplicar(ident);assert estado["estado"]=="APLICADA" and repetir()["recibo"]==estado["recibo"]
    assert len(api.canonical(data)["episodios"][code]["aprovacoes"])==1 and sha(lote.conferir_roteiro(code,api.canonical(data)))==crc
    ident2,_=novo("troca-depois-da-apresentacao");p.write_bytes(original+b" mudanca")
    for _ in range(4):ult=aplicar(ident2)
    assert ult["estado"]=="FALHA_OPERACIONAL" and ult["tentativas"]==3 and len(api.canonical(data)["episodios"][code]["aprovacoes"])==1
    assert any("FALHA" in e["tipo"] for e in box.eventos(ident2))
    p.write_bytes(original)
    assert not list(ep.glob("07_Final/*.mp4"))
    registrar(saida,"decisoes",dist,{"CM-08":{"perda_apos_efeito":True,"decisoes":1,"repeticoes_limitadas":ult["tentativas"]},
       "PS-02-nucleo":{"mesmo_recibo":estado["recibo"],"retomada":True},"HU-03":{"hash_examinado":crc,"alteracao_recusada":True,"recibo_anterior":estado["recibo"]["sha256"]},
       "HU-04":{"pausa_ate_retomada":True,"alcance":order["ate"],"efeitos_de_publicacao":0},"CM-06-local":{"recepcao_distinta_da_apresentacao":True,"consumidor":"réplica explícita"}})

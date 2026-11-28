"""Ensaios de trânsito, persistência e portões. Todas as decisões inventadas são do EP999_FIXTURE."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from caixa_producao import Caixa, digest
import intercambio_estudio as ch
import materiais_conferencia as mat
import aplicacao_respostas as apply
import lote_audiovisual as lote
import controle_operador as api

class Aceitacao(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.base=Path(self.tmp.name); self.data=self.base/"controle"; self.data.mkdir()
        self.c=Caixa(self.data); self.order={"id":"ORDEM_FIXTURE","episodios":["EP999"]}
        api.write(self.data/"ordem_audiovisual.json",self.order)
        self.req={"episodio":"EP999","cena":"01","etapa":"DIAGNOSTICO","responsavel":"CHATGPT","motivo":"ensaio",
                  "arquivos":[],"acao_esperada":"conferir recibo"}
        self.id=ch.registrar(self.c,self.order,self.req); self.item=self.c.obter(self.id)
    def tearDown(self): self.tmp.cleanup()
    def test_entrega_repetida_apos_reinicio(self):
        self.assertEqual(self.id,ch.registrar(Caixa(self.data),self.order,self.req))
        self.assertEqual(len(self.c.eventos(self.id)),1)
        for n in range(3): self.c.marcar(self.id,self.item["versao"],"RECEBIDO","mensagem sintetica 1")
        self.assertEqual([x["tipo"] for x in self.c.eventos(self.id)],["PREPARADO","ENVIADO","RECEBIDO"])
        answer={"tipo":"DIAGNOSTICO","orientacao":"Ensaio sintético recebido, examinado e conferido."}
        for n in range(2): self.c.responder(self.id,self.item["versao"],answer)
        self.assertEqual(len(self.c.eventos(self.id)),4)
        with self.assertRaises(ValueError): self.c.responder(self.id,self.item["versao"],{**answer,"orientacao":"outro"})
        recibo={"resultado":"arquivo conferido"}
        self.c.resultado(self.id,recibo=recibo)
        self.assertEqual(Caixa(self.data).obter(self.id)["recibo"],recibo)
        self.assertFalse(self.c.abertas())
    def test_pendencia_superada_e_canal_indisponivel(self):
        new=ch.registrar(self.c,self.order,{**self.req,"motivo":"alterado"})
        self.assertEqual(self.c.obter(self.id)["estado"],"SUPERADA")
        with self.assertRaises(ValueError): self.c.marcar(self.id,self.item["versao"],"APRESENTADO","anterior")
        with self.assertRaises(OSError): ch.sincronizar(self.data,self.base/"offline",self.c)
        self.assertEqual(self.c.obter(new)["marca"],"PREPARADO")
    def test_espera_e_limite_de_tentativas(self):
        self.c.marcar(self.id,self.item["versao"],"RECEBIDO","conversa")
        self.c.responder(self.id,self.item["versao"],{"tipo":"DIAGNOSTICO"})
        for i in range(3): self.c.resultado(self.id,erro="Falha simulada")
        self.assertEqual(self.c.obter(self.id)["estado"],"FALHA_OPERACIONAL")
    def test_reconexao_drive_com_recibo(self):
        folder=self.base/"Drive"/ch.PASTA; folder.mkdir(parents=True)
        ep=self.base/"EP999_FIXTURE"; ep.mkdir()
        with patch.object(lote,"episodio",return_value=ep):
            ch.sincronizar(self.data,folder,self.c)
            self.assertEqual(self.c.obter(self.id)["marca"],"PREPARADO")
            receipt={"id":self.id,"versao":self.item["versao"],"acao":"RECEBIDO","prova":"ChatGPT teste"}
            api.write(folder/"Respostas"/"recebido.json",receipt)
            ch.sincronizar(self.data,folder,Caixa(self.data))
            ch.sincronizar(self.data,folder,Caixa(self.data))
            self.assertEqual(self.c.obter(self.id)["marca"],"RECEBIDO")
            self.assertEqual([v["tipo"] for v in self.c.eventos(self.id)].count("RECEBIDO"),1)
            self.assertEqual([v["tipo"] for v in self.c.eventos(self.id)].count("ENVIADO"),1)
    def test_portao_ficticio_com_assinatura(self):
        code="EP999"; ep=self.base/"EP999_FIXTURE"; ep.mkdir(); ctrl=ep/"controle";ctrl.mkdir()
        mf=ctrl/"mf.csv"; mf.write_text("fixture"); pic=ep/"cena-01.fixture";pic.write_bytes(b"cena 01 sintetica")
        rows=[{"cena":"01","arquivo_candidato":"../"+pic.name}]
        j={"episodio":code,"estado":"AGUARDA_APROVACAO_AUDIOVISUAL","revisao_interna":"Revisão da fixture",
           "titulo":"FIXTURE","duracao_mp3_segundos":3,"manifesto_sha256":lote.sha(mf),
           "cenas":[{"cena":"01","arquivo":"../"+pic.name,"sha256":lote.sha(pic)}]}
        for k in ["prancha","audio","roteiro","dossie"]:
            f=ep/(k+".fixture");f.write_text("FIXTURE "+k);j[k]="../"+f.name;j[k+"_sha256"]=lote.sha(f)
        cp=ctrl/(code+"_CHECKPOINT_AUDIOVISUAL.json");api.write(cp,j)
        with patch.object(lote,"dados",return_value=(ep,ctrl,mf,rows)),patch.object(lote,"ROOT",self.base):
            gate=mat.portao(code,api); ident=ch.registrar(self.c,self.order,gate); s=self.c.obter(ident)["versao"]
            decision={"tipo":"DECISAO_HUMANA","resultado":"APROVADO","autor":"RENATO","declaracao":"Aprovo a fixture EP999.",
                      "referencia_mensagem":"FIXTURE-MENSAGEM-01","checkpoint_sha256":lote.sha(cp)}
            with self.assertRaises(ValueError): self.c.responder(ident,s,decision)
            self.c.marcar(ident,s,"RECEBIDO","CHAT_TESTE")
            with self.assertRaises(ValueError): self.c.responder(ident,s,decision)
            self.c.marcar(ident,s,"APRESENTADO","apresentacao de teste EP999")
            with self.assertRaises(ValueError): self.c.responder(ident,s,{"tipo":"PARECER_EDITORIAL"})
            self.c.responder(ident,s,decision)
            with self.assertRaises(ValueError):
                apply.registrar_gate(self.data,api,gate,{**decision,"checkpoint_sha256":"0"*64},ident)
            (ep/"audio.fixture").write_text("arquivo modificado")
            with self.assertRaises(ValueError): mat.portao(code,api)
    def test_pausa_retomada_preserva_ordem_e_versao(self):
        with patch.object(api,"nvidia",return_value={"vram_mib":10}):
            self.assertTrue(api.change(True,"painel",0,self.data)["pausado"])
            with self.assertRaises(RuntimeError): api.require_active(self.data)
            with self.assertRaises(ValueError): api.change(False,"painel",0,self.data)
            self.assertFalse(api.change(False,"painel",1,self.data)["pausado"])
        self.assertEqual(api.read(self.data/"ordem_audiovisual.json"),self.order)
    def test_pausa_inibe_apresentacao_sem_apagar_pendencia(self):
        folder=self.base/"espelho"; folder.mkdir()
        gate={**self.req,"responsavel":"RENATO","etapa":"SCRIPT_APPROVAL"}
        ident=ch.registrar(self.c,self.order,gate)
        api.write(self.data/"controle_operador.json",{"pausado":True,"revisao":1,"eventos":[]})
        ch.sincronizar(self.data,folder,self.c)
        self.assertTrue(api.read(folder/"fila.json")["pausado"])
        self.assertFalse(api.read(folder/"fila.json")["pendencias"])
        self.assertEqual(self.c.obter(ident)["marca"],"PREPARADO")

    def test_roteiro_assinado_uma_decisao_e_um_artefato(self):
        ep=self.base/"EP999_FIXTURE"; ep.mkdir()
        src=ep/"EP999_Roteiro_CANDIDATO.md"; src.write_text("Uma porta se abriu.", encoding="utf-8")
        record={"tipo":"ROTEIRO_CANDIDATO","caminho_relativo":str(src.relative_to(self.base)),"checksum":lote.sha(src)}
        state={"episodios":{"EP999":{"titulo":"Ensaio","aprovacoes":[],"artefatos":[record]}}}
        def nucleo(data,name,cmd):
            key="aprovacoes" if name=="exempla_registrar_aprovacao" else "artefatos"
            state["episodios"]["EP999"][key].append(dict(cmd))
        with patch.object(lote,"ROOT",self.base), patch.object(lote,"episodio",return_value=ep), patch.object(api,"canonical",return_value=state), patch.object(apply,"chamar_nucleo",side_effect=nucleo):
            req=mat.portao_roteiro("EP999",state["episodios"]["EP999"])
            ident=ch.registrar(self.c,self.order,req)
            rep={"tipo":"DECISAO_HUMANA","resultado":"APROVADO","autor":"RENATO","declaracao":"Aprovo o roteiro fictício EP999.","referencia_mensagem":"FICTICIA-01","checkpoint_sha256":lote.sha(src)}
            with self.assertRaises(ValueError):
                apply.registrar_gate(self.data,api,req,rep,ident)
            row = self.c.obter(ident)
            self.c.marcar(ident,row["versao"],"APRESENTADO","TELA-FICTICIA-01")
            self.c.responder(ident,row["versao"],rep)
            apply.registrar_gate(self.data,api,row["corpo"],rep,ident)
            apply.registrar_gate(self.data,api,row["corpo"],rep,ident)
            self.assertEqual(len(state["episodios"]["EP999"]["aprovacoes"]),1)
            self.assertEqual(len(state["episodios"]["EP999"]["artefatos"]),2)
            self.assertEqual((ep/"03_Audio/EP999_Texto-da-Narracao.txt").read_bytes(),src.read_bytes())
            src.write_text("Outra versão.")
            with self.assertRaises(ValueError): apply.registrar_gate(self.data,api,req,rep,ident)

    def test_resposta_tecnica_nao_e_aprovacao(self):
        self.c.marcar(self.id,self.item["versao"],"RECEBIDO","ChatGPT")
        with self.assertRaises(ValueError): self.c.responder(self.id,self.item["versao"],{"tipo":"DECISAO_HUMANA"})

    def test_sinal_com_desafio_e_reentrega(self):
        conteudo={"acao":"SINAL_CANAL","origem":"ChatGPT agendado","desafio":self.c.desafio_canal()}
        with self.assertRaises(ValueError):
            ch.atender({**conteudo,"desafio":"errado"},self.data,self.c)
        ch.atender(conteudo,self.data,self.c)
        anterior=self.c.canais()["sondagem"]["quando"]
        ch.atender(conteudo,self.data,Caixa(self.data))
        self.assertEqual(self.c.canais()["sondagem"]["quando"],anterior)

    def test_pausa_entre_manifestacao_e_aplicacao_preserva_a_resposta(self):
        req={**self.req,"etapa":"SCRIPT_APPROVAL","responsavel":"RENATO","checkpoint_sha256":"a"*64}
        ident=ch.registrar(self.c,self.order,req)
        sig=self.c.obter(ident)["versao"]
        ch.atender({"id":ident,"versao":sig,"acao":"APRESENTADO","prova":"mensagem com o texto da fixture"},self.data,self.c)
        api.write(self.data/"controle_operador.json",{"pausado":True,"revisao":2,"eventos":[]})
        rep={"tipo":"DECISAO_HUMANA","autor":"RENATO","resultado":"APROVADO",
             "declaracao":"Aprovo o roteiro fictício EP999.","referencia_mensagem":"RESPOSTA_FIXTURE","checkpoint_sha256":"a"*64}
        ch.atender({"id":ident,"versao":sig,"acao":"RESPONDER","resposta":rep},self.data,self.c)
        box=Caixa(self.data)
        with patch.object(apply,"registrar_gate") as registrar:
            item=apply.aplicar(self.data,api,box,box.obter(ident))
            self.assertEqual(item["estado"],"RESPOSTA_AGUARDANDO_APLICACAO")
            self.assertEqual(item["tentativas"],0)
            registrar.assert_not_called()
        p2={**self.req,"etapa":"SCRIPT_APPROVAL","responsavel":"RENATO","checkpoint_sha256":"b"*64}
        id2=ch.registrar(box,self.order,p2)
        with self.assertRaisesRegex(ValueError,"pausou"):
            ch.atender({"id":id2,"versao":box.obter(id2)["versao"],"acao":"APRESENTADO","prova":"mensagem em pausa"},self.data,box)

    def test_diagnostico_em_pausa_publica_recibo_sem_trabalhar_em_episodios(self):
        agora=datetime.now(timezone.utc)
        antigo=(agora-timedelta(hours=1)).isoformat()
        api.write(self.data/"ponte_operacao_local.json",{"ultimo_ok":antigo})
        api.write(self.data/"controle_operador.json",{"pausado":True,"revisao":9,"eventos":[]})
        with patch.object(lote,"episodio",side_effect=AssertionError("Acessou episódio durante diagnóstico")):
            ids=ch.coletar(self.data,self.c)
            self.assertEqual(ids,ch.coletar(self.data,self.c))
            item=self.c.obter(ids[0]); self.assertIsNone(item["corpo"]["episodio"])
            f=self.base/"espelho";f.mkdir()
            ch.sincronizar(self.data,f,self.c)
            fila=api.read(f/"fila.json")
            self.assertEqual((f/"fila.txt").read_bytes(),(f/"fila.json").read_bytes())
            self.assertEqual((f/("demanda_"+ids[0]+".txt")).read_bytes(),(f/("demanda_"+ids[0]+".json")).read_bytes())
            self.assertEqual([r["escopo"] for r in fila["pendencias"]],["SERVICO"])
            self.assertEqual(fila["pendencias_suspensas"],1)
            self.assertEqual((fila["ordem"],fila["revisao_operador"]),(self.order["id"],9))
            self.assertLessEqual(fila["emitida_epoch"],agora.timestamp())
            self.assertGreater(fila["valida_ate_epoch"],agora.timestamp())
            base={"id":ids[0],"versao":item["versao"]}
            ch.atender({**base,"acao":"RECEBIDO","prova":"leitura no canal de serviço"},self.data,self.c)
            rep={"tipo":"DIAGNOSTICO_DA_PONTE","demanda_sha256":item["versao"],"web_conectada":False,
                 "ultimo_sinal_web_utc":antigo,"revisao_espelho":9,"ordem_espelho":self.order["id"],
                 "pausado_espelho":True,"observado_em_utc":agora.isoformat(),"atualizado_espelho_utc":agora.isoformat(),
                 "orientacao":"Conferir o processo da ponte privada na sessão Windows."}
            for errado in ({"pausado_espelho":False},{"atualizado_espelho_utc":antigo},{"revisao_espelho":8}):
                with self.assertRaises(ValueError): ch.atender({**base,"acao":"RESPONDER","resposta":{**rep,**errado}},self.data,self.c)
            ch.atender({**base,"acao":"RESPONDER","resposta":rep},self.data,self.c)
            with patch("diagnostico_ponte.time.time", return_value=agora.timestamp()+900):
                for i in range(2): apply.aplicar(self.data,api,self.c,self.c.obter(ids[0]))
            self.assertFalse(self.c.obter(ids[0])["recibo"]["acao_em_episodios"])
            self.assertEqual([t["tipo"] for t in self.c.eventos(ids[0])].count("APLICADA"),1)
            self.assertEqual(api.control(self.data)["revisao"],9)

    def test_reconexao_encerra_apenas_diagnostico_ainda_sem_resposta(self):
        agora=datetime.now(timezone.utc).isoformat()
        api.write(self.data/"controle_operador.json",{"pausado":True,"revisao":9,"eventos":[]})
        api.write(self.data/"ponte_operacao_local.json",{"erro":"Primeira conexão indisponível"})
        ident,=ch.coletar(self.data,self.c)
        self.assertEqual(self.c.obter(ident)["marca"],"PREPARADO")
        api.write(self.data/"ponte_operacao_local.json",{"ultimo_ok":agora})
        self.assertEqual(ch.coletar(self.data,self.c),[])
        self.assertEqual(ch.coletar(self.data,self.c),[])
        self.assertEqual(self.c.obter(ident)["estado"],"SUPERADA")
        self.assertEqual(self.c.obter(self.id)["estado"],"AGUARDA_CHATGPT")
        self.assertEqual([v["tipo"] for v in self.c.eventos(ident)],["PREPARADO","SUPERADA"])

    def test_falha_de_arquivo_nao_interrompe_outro_e_repara(self):
        ep=self.base/"EP999_FIXTURE"; ep.mkdir()
        p=ep/"material.txt"; p.write_text("íntegro",encoding="utf-8")
        parte={"papel":"amostra","caminho":p.name,"sha256":lote.sha(p)}
        p.unlink()
        req={**self.req,"cena":"02","arquivos":[parte]}
        ident=ch.registrar(self.c,self.order,req)
        folder=self.base/"drive"; folder.mkdir()
        with patch.object(lote,"episodio",return_value=ep):
            for i in range(5): ch.sincronizar(self.data,folder,self.c)
            fila=api.read(folder/"fila.json")
            self.assertTrue(any(x["id"]==self.id for x in fila["pendencias"]))
            self.assertEqual([(x["id"],x["tentativas"]) for x in fila["materiais_indisponiveis"]],[(ident,1)])
            p.write_text("íntegro",encoding="utf-8")
            ch.sincronizar(self.data,folder,Caixa(self.data))
            self.assertFalse(api.read(folder/"fila.json")["materiais_indisponiveis"])
            self.assertTrue((folder/("demanda_"+ident+".json")).is_file())

    def test_declaracao_corresponde_a_pergunta_apresentada(self):
        gate={**self.req,"responsavel":"RENATO","etapa":"AUDIOVISUAL_APPROVAL","checkpoint_sha256":"a"*64}
        ident=ch.registrar(self.c,self.order,gate); ver=self.c.obter(ident)["versao"]
        self.c.marcar(ident,ver,"APRESENTADO","mensagem-com-prancha-e-audio")
        rep={"tipo":"DECISAO_HUMANA","autor":"RENATO","resultado":"APROVADO",
             "referencia_mensagem":"mensagem-da-fixture","checkpoint_sha256":"a"*64}
        for fala in ("Confirmo recebimento.","Aprovo apenas as imagens.","Aprovo as imagens.","Aprovo o roteiro.",
                     "Aprovo a narração.","Aprovo a publicação.","Aprovo o almoço.","Aprovo as imagens e a narração do EP934.","Aprovado?","Não aprovo.","Sim."):
            with self.assertRaises(ValueError): self.c.responder(ident,ver,{**rep,"declaracao":fala})
        with self.assertRaises(ValueError):
            self.c.responder(ident,ver,{**rep,"resultado":"AJUSTES_SOLICITADOS","declaracao":"Recebi o material."})
        self.assertIsNone(self.c.obter(ident)["resposta"])
        from caixa_producao import conferir_decisao
        conferir_decisao(gate,{**rep,"declaracao":"Aprovo apenas as imagens e a narração da fixture."})
        conferir_decisao(gate,{**rep,"declaracao":"Aprovo as imagens e a narração, mas não autorizo publicação."})
        self.c.responder(ident,ver,{**rep,"declaracao":"Sim.","resposta_a":"mensagem-com-prancha-e-audio"})

    def test_sincronizacao_de_json_incompleto_e_resposta_antes_do_recibo(self):
        f=self.base/"sincronizado"; f.mkdir()
        ch.sincronizar(self.data,f,self.c)
        arquivo=f/"Respostas"/"001_resposta.json";arquivo.write_bytes(b"")
        ch.sincronizar(self.data,f,self.c)
        self.assertEqual(len(api.read(f/"fila.json")["respostas_pendentes"]),1)
        cmd={"id":self.id,"versao":self.item["versao"],"acao":"RESPONDER",
             "resposta":{"tipo":"DIAGNOSTICO","orientacao":"Parecer de teste em arquivo sincronizado."}}
        api.write(arquivo,cmd)
        ch.sincronizar(self.data,f,self.c)
        api.write(f/"Respostas"/"002_leitura.json",{"id":self.id,"versao":self.item["versao"],"acao":"RECEBIDO","prova":"leitura verificada na fixture"})
        for _ in range(3):ch.sincronizar(self.data,f,self.c)
        self.assertEqual(self.c.obter(self.id)["estado"],"RESPOSTA_AGUARDANDO_APLICACAO")
        self.assertEqual(api.read(f/"fila.json")["respostas_pendentes"],[])
        recibos=[api.read(p) for p in (f/"Recibos").glob("*.json")]
        self.assertTrue(any(r.get("falhas_anteriores_conciliadas") for r in recibos))
        self.assertEqual(sum(e["tipo"]=="RESPONDIDO" for e in self.c.eventos(self.id)),1)
if __name__=="__main__": unittest.main(verbosity=2)

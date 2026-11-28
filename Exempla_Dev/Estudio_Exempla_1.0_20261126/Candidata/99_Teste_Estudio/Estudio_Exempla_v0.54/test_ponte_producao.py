import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import controle_operador as api
import lote_audiovisual as lote
import projetos_exempla as ponte
import trabalhador_audiovisual as worker


class PonteProducao(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.data=self.root/"controle"
        self.drive=self.root/"drive"
        self.data.mkdir()
        self.drive.mkdir()
        (self.drive/"estado.txt").write_text("{}")
        self.ids=["EP933","EP934"]
        canon={"episodios":{code:{"id":code,"estado":"ROTEIRO_APROVADO","aprovacoes":[
            {"gate":"SCRIPT_APPROVAL","resultado":"APROVADO"}]} for code in self.ids},
            "tarefas_operacionais":{ponte.LOTE:{"id":ponte.LOTE,"status":"EM_EXECUCAO"}}}
        api.write(self.data/"estudio_exempla_estado.json",canon)
        self.snap={"controle":{"pausado":False,"revisao":0,"eventos":[]},"atualizado_em":api.utc(),
                   "tarefas":[{"id":ponte.LOTE,"status":"EM_EXECUCAO","worker":"nome_antigo"}],"visual":{},"gpu":{}}
        self.patcher=patch.object(api,"snapshot",return_value=self.snap)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.prog=patch.object(lote,"progresso",return_value={"abertas":["01"],"candidatas":0,
                              "cenas":1,"brutas_para_auditoria":[],"checkpoint":None})
        self.prog.start()
        self.addCleanup(self.prog.stop)
        # Os ensaios abaixo verificam prioridades; referências e pareceres são controlados na fixture.
        for patcher in (patch.object(lote,"plano",return_value={}),
                        patch.object(worker.auditoria,"situacao_cena",side_effect=lambda code,num,_:{"estado":"PRONTA","cena":num})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_mesmo_comando_e_recibo_por_prova(self):
        codigo="35c7e89a103d"
        pasta=self.drive/("exempla-web-20261125T165100Z-"+codigo+"-priorizar-EP934-EP933")
        pasta.mkdir()
        ponte.ciclo(self.data,api,self.drive)
        rec=self.drive/("recibo-"+codigo+".txt")
        self.assertEqual(api.read(rec)["episodios"],["EP934","EP933"])
        self.assertEqual([s["estado"] for s in api.read(rec)["historico"]][:2],["RECEBIDA","ACEITA"])
        self.assertEqual(api.read(self.drive/"estado.txt")["fila"][0]["status"],"TRABALHADOR_INATIVO")
        antes=api.read(self.data/worker.ORDEM)
        worker.sinal(self.data,api,"RENDERIZANDO",ordem_execucao=codigo,episodio="EP934",cena="01",prompt_id="id-motor")
        ponte.ciclo(self.data,api,self.drive)
        self.assertEqual(api.read(rec)["execucao"]["prompt_id"],"id-motor")
        self.assertEqual(api.read(rec)["estado"],"EM_EXECUCAO")
        self.assertEqual(api.read(self.data/worker.ORDEM),antes)
        worker.sinal(self.data,api,"AGUARDA_AUDITORIA_INTERNA",ordem_execucao=codigo)
        ponte.ciclo(self.data,api,self.drive)
        self.assertEqual(api.read(rec)["estado"],"AGUARDA_REVISAO_INTERNA")

    def test_invalidos_com_recibo_e_sem_mudanca(self):
        for i,acao in enumerate(("priorizar-EP934-EP934","concluir-EP933-ate-publicado","produzir-31","inexistente")):
            ident=f"{i:012x}"
            (self.drive/f"exempla-web-20261125T165100Z-{ident}-{acao}").mkdir()
            ponte.ciclo(self.data,api,self.drive)
            self.assertEqual(api.read(self.drive/f"recibo-{ident}.txt")["estado"],"REJEITADA")
        self.assertFalse((self.data/worker.ORDEM).exists())

    def test_recuperar_sem_reenviar_e_nao_atribuir_fila_alheia(self):
        job={"prompt_id":"proprio","nome":"EP933_CENA07_T05"}
        with patch.object(api,"local_json",side_effect=[{},{"queue_running":[[1,"alheio"]],"queue_pending":[] }]):
            self.assertEqual(worker.consultar(api,"motor",job)[0],"ENVIO_INCERTO")
        with patch.object(api,"local_json",side_effect=[{},{"queue_running":[[1,"proprio"]],"queue_pending":[] }]):
            self.assertEqual(worker.consultar(api,"motor",job)[0],"RENDERIZANDO")
        self.assertFalse(worker.vivo({"pid":75,"epoch":time.time()-60}))

    def test_duas_cenas_independentes_preservam_prioridade_e_limitam_brutas(self):
        ordem={"id":"teste","episodios":self.ids,"ate":"APROVACAO_AUDIOVISUAL"}
        pr=self.root/"ctrl_cena"
        pr.mkdir()
        linhas=[{"cena":n,"estado":"ABERTA"} for n in ("01","02","03")]
        api.write(pr/"EP933_PLANOS-DE-RETOMADA.json",{n:{"estado_anterior":"ABERTA"} for n in ("01","02","03")})
        with patch.object(lote,"dados",return_value=(pr,pr,pr,linhas)), patch.object(lote,"progresso") as get:
            get.return_value={"abertas":["01","02","03"],"brutas_para_auditoria":["01"],"checkpoint":None}
            self.assertEqual(worker.escolher(self.data,api,ordem),("PREPARANDO","EP933","02"))
            get.return_value["brutas_para_auditoria"]=["01","02"]
            espera=worker.escolher(self.data,api,ordem)
            self.assertEqual(espera,("AGUARDA_AUDITORIA_INTERNA","EP933","01"))

    def test_concluir_so_apos_todos_os_marcos(self):
        comando="exempla-web-20261125T165100Z-000000000abc-concluir-EP933-EP934-ate-audiovisual"
        (self.drive/comando).mkdir()
        ponte.ciclo(self.data,api,self.drive)
        ordem=api.read(self.data/worker.ORDEM)
        with patch.object(lote,"progresso",side_effect=[
            {"abertas":[],"brutas_para_auditoria":[],"checkpoint":"a"},
            {"abertas":[],"brutas_para_auditoria":[],"checkpoint":None}]):
            self.assertEqual(worker.escolher(self.data,api,ordem),("AGUARDA_REVISAO_SEQUENCIA","EP934",None))
        with patch.object(lote,"progresso",return_value={"abertas":[],"brutas_para_auditoria":[],"checkpoint":"a"}):
            fase,_,_=worker.escolher(self.data,api,ordem)
        worker.sinal(self.data,api,fase,ordem_execucao=ordem["id"])
        ponte.ciclo(self.data,api,self.drive)
        self.assertEqual(api.read(self.drive/"recibo-000000000abc.txt")["estado"],"AGUARDA_APROVACAO_HUMANA")
        canon=api.canonical(self.data)
        for ep in canon["episodios"].values():
            ep["aprovacoes"].append({"gate":"AUDIOVISUAL_APPROVAL","resultado":"APROVADO","origem":"FIXTURE"})
        api.write(self.data/"estudio_exempla_estado.json",canon)
        with patch("etapas_midia.decisao_vigente",return_value=False):
            self.assertEqual(worker.escolher(self.data,api,ordem)[0],"VINCULO_APROVACAO_PENDENTE")
        with patch("etapas_midia.decisao_vigente",return_value=True):
            self.assertEqual(worker.escolher(self.data,api,ordem)[0],"TRABALHO_CONCLUIDO")

    def test_ampliacao_mantem_marco_do_grupo_prioritario(self):
        comandos=("exempla-web-20261125T165100Z-00000000fa01-priorizar-EP934",
                  "exempla-web-20261125T165101Z-00000000fa02-produzir-2")
        for nome in comandos:
            (self.drive/nome).mkdir()
            ponte.ciclo(self.data,api,self.drive)
        ordem=api.read(self.data/worker.ORDEM)
        self.assertEqual(ordem["episodios"],["EP934","EP933"])
        self.assertEqual(ordem["prioridade_preservada"],["EP934"])
        with patch.object(lote,"progresso",return_value={"abertas":[],"brutas_para_auditoria":[],"checkpoint":None}) as progresso:
            self.assertEqual(worker.escolher(self.data,api,ordem),("AGUARDA_REVISAO_SEQUENCIA","EP934",None))
            progresso.assert_called_once_with("EP934")
        with patch.object(lote,"progresso",side_effect=[
                {"abertas":[],"brutas_para_auditoria":[],"checkpoint":"EP934.json"},
                {"abertas":["11","15"],"brutas_para_auditoria":["11","15"],"checkpoint":None}]):
            self.assertEqual(worker.escolher(self.data,api,ordem),("AGUARDA_AUDITORIA_INTERNA","EP933","11"))

    def test_controle_e_checkpoint(self):
        for acao,estado in [("pausar","APLICADA"),("retomar","ACEITA")]:
            key="00000000000"+str(int(acao=="retomar"))
            stamp=time.strftime("%Y%m%dT%H%M%SZ",time.gmtime())
            m=ponte.ORDEM.fullmatch("exempla-web-"+stamp+"-"+key+"-"+acao)
            self.assertEqual(ponte.aplicar(m,self.data,api)["estado"],estado)
        self.assertEqual(ponte.analisar("concluir-EP933-ate-cenas",self.ids,{})[2],"CENAS_GERADAS")
        self.assertEqual(ponte.analisar("concluir-EP934-ate-audiovisual",self.ids,{})[2],"APROVACAO_AUDIOVISUAL")
        self.assertEqual(ponte.analisar("progresso-EP934",self.ids,{})[1],["EP934"])

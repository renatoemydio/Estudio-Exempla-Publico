"""Caixa durável da produção. O corpo e o histórico de cada revisão são imutáveis."""
import contextlib
import hashlib
import json
import re
import sqlite3
import time
import uuid
from pathlib import Path

NAMESPACE = uuid.UUID("9d0253c3-936e-4225-ae02-d405a3c5bef1")
FIM = {"APLICADA", "SUPERADA", "ARQUIVADA"}
MARCAS = ("PREPARADO", "ENVIADO", "RECEBIDO", "APRESENTADO", "RESPONDIDO")
TIPOS_RESPOSTA = {
    "PESQUISA_E_DIRECAO":"PESQUISA_E_DIRECAO", "REDACAO_ROTEIRO":"REDACAO_ROTEIRO",
    "DOSSIE_E_LOTES":"DOSSIE_E_LOTES", "DIRECAO_DE_CENA":"PLANO_DE_CENA",
    "AUDITORIA_VISUAL":"PARECER_EDITORIAL", "REVISAO_SEQUENCIA":"REVISAO_SEQUENCIA",
    "MAPA_CONVERGENCIA":"MAPA_CONVERGENCIA", "PREPARAR_INSUMO_MODO":"INSUMO_DO_MODO",
    "PORTAO_DO_MODO":"DECISAO_HUMANA", "SCRIPT_APPROVAL":"DECISAO_HUMANA",
    "AUDIOVISUAL_APPROVAL":"DECISAO_HUMANA", "ENSAIO_TECNICO":"DIAGNOSTICO",
    "DIAGNOSTICO_DA_PONTE":"DIAGNOSTICO_DA_PONTE", "AVISO_CONCLUSAO":"AVISO_APRESENTADO",
    "FALHA_OPERACIONAL":"DIAGNOSTICO", "BLOQUEIO_OPERACIONAL":"DIAGNOSTICO"}
def normal(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
def digest(obj):
    return hashlib.sha256(normal(obj).encode("utf-8")).hexdigest()
def identidade(chave, versao):
    return str(uuid.uuid5(NAMESPACE, chave + "|" + versao))

def conferir_decisao(pedido, resposta, apresentacoes=()):
    fala=resposta.get("declaracao")
    resultado=resposta.get("resultado")
    if (resposta.get("tipo")!="DECISAO_HUMANA" or resposta.get("autor")!="RENATO"
        or not isinstance(fala,str) or not 2<=len(fala.strip())<=1500
        or not isinstance(resposta.get("referencia_mensagem"),str)
        or not 4<=len(resposta["referencia_mensagem"].strip())<=300
        or not pedido.get("checkpoint_sha256") or resposta.get("checkpoint_sha256")!=pedido["checkpoint_sha256"]
        or resultado not in {"APROVADO","REPROVADO","AJUSTES_SOLICITADOS"}):
        raise ValueError("Identifique a manifestação do operador, a decisão e a versão apresentada.")
    frase=fala.strip().casefold()
    episodios=set(re.findall(r"\bep\s*[-_]?\s*(\d{3})\b",frase))
    if episodios and episodios!={pedido.get("episodio","")[2:]}:
        raise ValueError("A declaração faz referência a outro episódio.")
    if resultado=="APROVADO":
        # A restrição expressa de publicação é compatível com a decisão sobre estes arquivos.
        frase=re.sub(r"[,.;\s]+(?:mas\s+)?(?:não|nao)\s+autorizo\s+(?:(?:a|sua)\s+)?(?:publicar|publicação|publicacao|distribuição|distribuicao)(?:\s+externa)?[.!]?\s*$","",frase)
        curta=bool(re.fullmatch(r"sim[.!]?",frase) and resposta.get("resposta_a") in apresentacoes)
        afirmativa=re.search(r"\b(aprovo|aprovad[oa]s?|confirmo (?:a |minha )?aprova[çc][ãa]o|autorizo (?:a )?aprova[çc][ãa]o)\b",frase)
        condicional=re.search(r"\b(não|nao|exceto|salvo|depende|desde que|se|com ressalvas|com ajustes|mas|porém)\b|\?",frase)
        parcial=re.search(r"\b(apenas|somente|só)\b",frase)
        roteiro=pedido.get("etapa")=="SCRIPT_APPROVAL"
        texto=bool(re.search(r"roteiro|texto (?:da |de )?narração",frase))
        visual=bool(re.search(r"\b(imagem|imagens|prancha|sequência visual|fotos?)\b",frase))
        audio=bool(re.search(r"\b(narração|áudio|audio|som|voz)\b",frase))
        combinado=bool(re.search(r"\baudiovisual\b",frase))
        escopo=texto if roteiro else (combinado or (visual and audio))
        escopo_alheio=(visual or combinado or (audio and not texto)) if roteiro else ((texto or visual or audio) and not escopo)
        geral=re.fullmatch(r"(?:aprovo|aprovad[oa]s?)(?:\s+(?:a|o|as|os|esta|este|esse|essa))?(?:\s+(?:versão|material|conjunto|episódio|fixture|ensaio))?(?:\s+(?:apresentad[oa]|examinad[oa]))?(?:\s+(?:do\s+)?ep\s*\d{3})?[.!]?",frase)
        if pedido.get("etapa")=="PORTAO_DO_MODO":
            portao = pedido["portao"]
            alvo = {"DIRECAO":r"dire[çc][aã]o","ROTEIRO":r"roteiro|texto","DOSSIE":r"dossi[eê]","PRANCHA":r"prancha|sequ[eê]ncia visual"}[portao]
            escopo = bool(re.search(alvo,frase))
            escopo_alheio = bool(parcial) or (not escopo and bool(texto or visual or audio or combinado))
        vinculado=resposta.get("resposta_a") in apresentacoes or bool(episodios)
        if not (curta or afirmativa) or condicional or escopo_alheio or (parcial and not escopo) or not (curta or escopo or (geral and vinculado)):
            raise ValueError("A manifestação precisa aprovar integralmente o material apresentado.")
    elif resultado=="REPROVADO" and not re.search(r"\b(reprovo|reprovad[oa]s?|rejeito|recuso|não aprovo|nao aprovo)\b",frase):
        raise ValueError("A reprovação exige manifestação explícita do operador.")
    elif resultado=="AJUSTES_SOLICITADOS" and not re.search(r"\b(ajust\w*|corrij\w*|correç\w*|corrigir|refa[çc]\w*|refazer|revis\w*|mude|altere)\b",frase):
        raise ValueError("Identifique o pedido expresso de ajuste do operador.")
    return fala.strip()

class Caixa:
    def __init__(self, data):
        self.path = Path(data) / "intercambio_v1.sqlite3"
        with self.transacao() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS demanda(
              id TEXT PRIMARY KEY, chave TEXT NOT NULL, versao TEXT NOT NULL, corpo TEXT NOT NULL,
              estado TEXT NOT NULL, marca TEXT NOT NULL, resposta TEXT, recibo TEXT, erro TEXT,
              tentativas INTEGER NOT NULL DEFAULT 0, proxima REAL NOT NULL DEFAULT 0,
              criada REAL NOT NULL, alterada REAL NOT NULL, UNIQUE(chave,versao));
            CREATE TABLE IF NOT EXISTS evento(seq INTEGER PRIMARY KEY, demanda TEXT NOT NULL,
              quando REAL NOT NULL, tipo TEXT NOT NULL, dados TEXT NOT NULL,
              UNIQUE(demanda,tipo,dados));
            CREATE TABLE IF NOT EXISTS canal(nome TEXT PRIMARY KEY,quando REAL NOT NULL,
              dados TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS recusa_resposta(demanda TEXT, versao TEXT, assinatura TEXT, motivo TEXT, quando REAL,
              PRIMARY KEY(demanda,versao,assinatura,motivo));
            CREATE TABLE IF NOT EXISTS falha_material(canal TEXT NOT NULL, id TEXT NOT NULL,
              tentativas INTEGER NOT NULL, proxima REAL NOT NULL, assinatura TEXT NOT NULL, erro TEXT NOT NULL,
              PRIMARY KEY(canal,id));
            """)
    @contextlib.contextmanager
    def transacao(self):
        db = sqlite3.connect(self.path, timeout=12, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db
            if db.in_transaction: db.commit()
        except BaseException:
            if db.in_transaction: db.rollback()
            raise
        finally: db.close()
    @staticmethod
    def log(db, ident, tipo, dados):
        db.execute("INSERT OR IGNORE INTO evento(demanda,quando,tipo,dados) VALUES(?,?,?,?)",
                   (ident,time.time(),tipo,normal(dados)))
    @staticmethod
    def doc(row):
        if row is None: raise ValueError("Demanda desconhecida.")
        result=dict(row)
        for k in ("corpo","resposta","recibo"):
            result[k]=json.loads(result[k]) if result[k] else None
        result["tipo_resposta"]=TIPOS_RESPOSTA.get(result["corpo"].get("etapa"))
        return result
    def propor(self, chave, corpo):
        from controle_operador import locked
        with locked(self.path.parent):
            return self._propor(chave, corpo)

    def _propor(self, chave, corpo):
        sig=digest(corpo)
        ident=identidade(chave,sig)
        with self.transacao() as db:
            if db.execute("SELECT 1 FROM demanda WHERE id=?",(ident,)).fetchone(): return ident
            now=time.time()
            for r in db.execute("SELECT id FROM demanda WHERE chave=? AND estado NOT IN ('SUPERADA','APLICADA','ARQUIVADA')",(chave,)).fetchall():
                if db.execute("SELECT 1 FROM evento WHERE demanda=? AND tipo='INTENCAO_DE_DECISAO'", (r["id"],)).fetchone():
                    raise ValueError("Decisão parcialmente aplicada. Concilie a intenção antes de substituir a versão.")
                db.execute("UPDATE demanda SET estado='SUPERADA',alterada=? WHERE id=?",(now,r["id"]))
                self.log(db,r["id"],"SUPERADA",{"nova":ident})
            state="AGUARDA_DECISAO_HUMANA" if corpo["responsavel"]=="RENATO" else "AGUARDA_CHATGPT"
            db.execute("INSERT INTO demanda(id,chave,versao,corpo,estado,marca,criada,alterada) VALUES(?,?,?,?,?,?,?,?)",
                       (ident,chave,sig,normal(corpo),state,"PREPARADO",now,now))
            self.log(db,ident,"PREPARADO",{"versao":sig})
        return ident
    def obter(self, ident):
        with self.transacao() as db:
            return self.doc(db.execute("SELECT * FROM demanda WHERE id=?",(ident,)).fetchone())
    def abertas(self):
        with self.transacao() as db:
            return [self.doc(r) for r in db.execute("SELECT * FROM demanda WHERE estado NOT IN ('SUPERADA','APLICADA','ARQUIVADA') ORDER BY criada,id")]
    def todos(self, chave):
        with self.transacao() as db:
            return [self.doc(r) for r in db.execute("SELECT * FROM demanda WHERE chave=? ORDER BY criada",(chave,))]
    def encerrar_servico_restabelecido(self, chave, sinal):
        with self.transacao() as db:
            abertas = db.execute("SELECT id FROM demanda WHERE chave=? AND estado='AGUARDA_CHATGPT' AND resposta IS NULL", (chave,)).fetchall()
            for item in abertas:
                db.execute("UPDATE demanda SET estado='SUPERADA',alterada=? WHERE id=?", (time.time(), item["id"]))
                self.log(db, item["id"], "SUPERADA", {"motivo":"Sinal da ponte restabelecido", "ultimo_ok":sinal})
    def marcar(self, ident, sig, marca, prova, apresentacao=None):
        from ambiente_execucao import ISOLADO, PERFIL
        if marca not in MARCAS[1:4] or not isinstance(prova,str) or not prova.strip():
            raise ValueError("A confirmação exige canal e comprovante.")
        with self.transacao() as db:
            row=self.doc(db.execute("SELECT * FROM demanda WHERE id=?",(ident,)).fetchone())
            if row["versao"]!=sig or row["estado"] in {"SUPERADA","ARQUIVADA"}: raise ValueError("Revisão substituída.")
            if marca in {"RECEBIDO","APRESENTADO"} and row["marca"]=="PREPARADO":
                self.log(db,ident,"ENVIADO",{"confirmado_por":marca,"prova":prova[:400]})
            if marca=="APRESENTADO" and row["marca"] in {"PREPARADO","ENVIADO"}:
                self.log(db,ident,"RECEBIDO",{"confirmado_por":"APRESENTADO","prova":prova[:400]})
            evidencia = {"prova":prova[:400]}
            if marca == "APRESENTADO" and (apresentacao is not None or not ISOLADO or PERFIL.get("protocolo_apresentacao") == 2):
                doc = apresentacao or {}
                esperados = sorted(p["sha256"] for p in row["corpo"].get("arquivos", []))
                if (not isinstance(doc, dict) or doc.get("versao") != sig or doc.get("canal") not in {"CHATGPT","PAGINA_PRIVADA"}
                        or not all(isinstance(doc.get(k),str) and 1 <= len(doc[k].strip()) <= 400 for k in ("destino","mensagem"))
                        or doc.get("mensagem") != prova or not isinstance(doc.get("arquivos"),list)
                        or sorted(doc["arquivos"]) != esperados):
                    raise ValueError("Identifique o destino, a mensagem, a revisão e os hashes apresentados.")
                evidencia["apresentacao"] = {**doc,"ambiente":"HOMOLOGACAO" if ISOLADO else "OPERACIONAL"}
            self.log(db,ident,marca,evidencia)
            if MARCAS.index(marca)>MARCAS.index(row["marca"]):
                db.execute("UPDATE demanda SET marca=?,alterada=? WHERE id=?",(marca,time.time(),ident))
        return self.obter(ident)
    @staticmethod
    def vigente(corpo):
        from datetime import datetime
        deadline = corpo.get("expira_em")
        if deadline is None:
            return
        if isinstance(deadline, str):
            valor = datetime.fromisoformat(deadline.replace("Z", "+00:00"))
            if valor.tzinfo is None:
                raise ValueError("Prazo sem fuso horário.")
            deadline = valor.timestamp()
        if not isinstance(deadline, (float, int)) or time.time() >= deadline:
            raise ValueError("Prazo da revisão expirado.")

    def intencao(self, ident, pedido, resposta, origem):
        with self.transacao() as db:
            atual = self.doc(db.execute("SELECT * FROM demanda WHERE id=?", (ident,)).fetchone())
            if atual["estado"] != "RESPOSTA_AGUARDANDO_APLICACAO" or atual["versao"] != digest(pedido) or atual["resposta"] != resposta:
                raise ValueError("A demanda mudou antes da confirmação.")
            self.vigente(pedido)
            self.log(db, ident, "INTENCAO_DE_DECISAO", {"versao":atual["versao"],"resposta":digest(resposta),"origem":origem})

    def reprocessar(self, ident, sig):
        with self.transacao() as db:
            atual = self.doc(db.execute("SELECT * FROM demanda WHERE id=?", (ident,)).fetchone())
            if atual["versao"] != sig or atual["estado"] != "FALHA_OPERACIONAL" or atual["resposta"] is None:
                raise ValueError("Somente uma falha da revisão vigente pode ser reprocessada.")
            self.vigente(atual["corpo"])
            db.execute("UPDATE demanda SET estado='RESPOSTA_AGUARDANDO_APLICACAO',proxima=0,alterada=? WHERE id=?", (time.time(),ident))
            self.log(db, ident, "REPROCESSAMENTO", {"tentativas":atual["tentativas"]})
        return self.obter(ident)

    def renovar(self, ident, sig, prazo):
        from controle_operador import locked
        with locked(self.path.parent):
            atual = self.obter(ident)
            pedido = atual["corpo"]
            if atual["versao"] != sig or not pedido.get("expira_em"):
                raise ValueError("Informe a revisão que possui um prazo.")
            novo = {**pedido, "demanda_anterior":ident, "expira_em":prazo}
            with self.transacao() as db:
                filho = db.execute("SELECT * FROM demanda WHERE id=?", (identidade(atual["chave"], digest(novo)),)).fetchone()
                if filho:
                    return self.doc(filho)
            if atual["estado"] in FIM or atual["resposta"] is not None:
                raise ValueError("A revisão já foi resolvida ou possui resposta em conciliação.")
            try:
                self.vigente(pedido)
            except ValueError:
                pass
            else:
                raise ValueError("A revisão ainda está vigente.")
            self.vigente(novo)
            return self.obter(self._propor(atual["chave"], novo))

    def recusar_resposta(self, ident, sig, body, motivo):
        with self.transacao() as db:
            db.execute("INSERT OR IGNORE INTO recusa_resposta VALUES(?,?,?,?,?)",
                       (ident,sig,digest(body),str(motivo)[:400],time.time()))

    def responder(self, ident, sig, body):
        with self.transacao() as db:
            row=self.doc(db.execute("SELECT * FROM demanda WHERE id=?",(ident,)).fetchone())
            if not isinstance(body,dict) or len(normal(body))>22000: raise ValueError("Resposta inválida.")
            if sig!=row["versao"] or row["estado"] in {"SUPERADA","ARQUIVADA"}: raise ValueError("Versão da demanda superada.")
            if row["resposta"] is not None:
                if normal(row["resposta"])!=normal(body): raise ValueError("Conflito com resposta já registrada.")
                return row
            self.vigente(row["corpo"])
            pedido = row["corpo"]
            esperado = TIPOS_RESPOSTA.get(pedido.get("etapa"))
            if esperado and body.get("tipo") != esperado:
                raise ValueError("Tipo de resposta incompatível com a etapa.")
            for campo in ("episodio", "ordem", "etapa", "escopo"):
                if campo in body and body[campo] != pedido.get(campo):
                    raise ValueError("Resposta de outro contexto: " + campo)
            if pedido.get("etapa")=="ENSAIO_TECNICO" and pedido.get("arquivos") and body.get("sha256")!=pedido["arquivos"][0]["sha256"]:
                raise ValueError("O hash informado diverge do material apresentado.")
            if row["marca"] not in ("RECEBIDO","APRESENTADO"):
                raise ValueError("Primeiro confirme a recepção identificada.")
            if row["corpo"]["responsavel"]=="RENATO":
                if row["marca"]!="APRESENTADO" or body.get("tipo")!="DECISAO_HUMANA":
                    raise ValueError("Somente decisão humana posterior à apresentação.")
                provas=[json.loads(r["dados"]).get("prova") for r in db.execute(
                    "SELECT dados FROM evento WHERE demanda=? AND tipo='APRESENTADO'",(ident,))]
                from ambiente_execucao import ISOLADO, PERFIL
                if not ISOLADO or PERFIL.get("protocolo_apresentacao") == 2:
                    if (body.get("ambiente") != ("HOMOLOGACAO" if ISOLADO else "OPERACIONAL")
                            or not body.get("resposta_a") or body["resposta_a"] not in provas):
                        raise ValueError("Resposta sem vínculo com a apresentação deste ambiente.")
                    if not ISOLADO and (row["corpo"].get("escopo") in {"FIXTURE","FIXTURE_SINTETICA"} or body.get("simulado")):
                        raise ValueError("Manifestação de ensaio fora do ambiente autorizado.")
                conferir_decisao(row["corpo"],body,provas)
            elif row["corpo"].get("etapa")=="AVISO_CONCLUSAO" and row["marca"]!="APRESENTADO":
                raise ValueError("Comprove a apresentação da conclusão no ChatGPT.")
            elif body.get("tipo")=="DECISAO_HUMANA":
                raise ValueError("Demanda editorial não aceita aprovação humana.")
            db.execute("UPDATE demanda SET resposta=?,estado='RESPOSTA_AGUARDANDO_APLICACAO',marca='RESPONDIDO',alterada=? WHERE id=?",
                       (normal(body),time.time(),ident))
            self.log(db,ident,"RESPONDIDO",{"sha256":digest(body)})
        return self.obter(ident)
    def resultado(self, ident, recibo=None, erro=None):
        with self.transacao() as db:
            row=self.doc(db.execute("SELECT * FROM demanda WHERE id=?",(ident,)).fetchone())
            if row["estado"]=="APLICADA": return row
            if row["estado"]!="RESPOSTA_AGUARDANDO_APLICACAO": raise ValueError("Resposta não aguarda aplicação.")
            n=row["tentativas"]+1
            state="APLICADA" if recibo is not None else ("FALHA_OPERACIONAL" if n>=3 else row["estado"])
            db.execute("UPDATE demanda SET estado=?,recibo=?,erro=?,tentativas=?,proxima=?,alterada=? WHERE id=?",
                       (state,normal(recibo) if recibo is not None else None,erro,n,time.time()+min(120,10*n),time.time(),ident))
            self.log(db,ident,state,recibo if recibo is not None else {"erro":erro,"tentativa":n})
        return self.obter(ident)
    def canal(self, nome, valor):
        with self.transacao() as db:
            db.execute("INSERT INTO canal VALUES(?,?,?) ON CONFLICT(nome) DO UPDATE SET quando=excluded.quando,dados=excluded.dados",
                       (nome,time.time(),normal(valor)))
    def canais(self):
        with self.transacao() as db:
            return {r["nome"]:{"quando":r["quando"],**json.loads(r["dados"])} for r in db.execute("SELECT * FROM canal")}
    def falhas_materiais(self, canal):
        with self.transacao() as db:
            return {r["id"]:dict(r) for r in db.execute(
                "SELECT f.* FROM falha_material f JOIN demanda d ON d.id=f.id WHERE canal=? AND d.estado NOT IN ('SUPERADA','APLICADA','ARQUIVADA')",(canal,))}
    def material_falhou(self,canal,ident,assinatura,n,erro):
        with self.transacao() as db:
            db.execute("INSERT OR REPLACE INTO falha_material VALUES(?,?,?,?,?,?)",
                       (canal,ident,n,time.time()+[15,60,300][n-1],assinatura,erro[:400]))
            self.log(db,ident,"FALHA_NO_TRANSPORTE",{"canal":canal,"tentativa":n,"assinatura":assinatura,"erro":erro[:400]})
    def recuperar_materiais(self,canal,ident=None):
        with self.transacao() as db:
            if ident:
                db.execute("DELETE FROM falha_material WHERE canal=? AND id=?",(canal,ident))
            else:
                db.execute("DELETE FROM falha_material WHERE canal=?",(canal,))
    def desafio_canal(self):
        with self.transacao() as db:
            hora=time.time()
            row=db.execute("SELECT quando,dados FROM canal WHERE nome='desafio'").fetchone()
            if row and hora-row["quando"] < 4200:
                return json.loads(row["dados"])["valor"]
            valor=str(uuid.uuid4())
            db.execute("INSERT OR REPLACE INTO canal VALUES('desafio',?,?)",(hora,normal({"valor":valor})))
            return valor

    def sinal_consumidor(self, valor, origem):
        with self.transacao() as db:
            row=db.execute("SELECT quando,dados FROM canal WHERE nome='desafio'").fetchone()
            if not row or time.time()-row["quando"]>=4200 or json.loads(row["dados"])["valor"]!=valor:
                raise ValueError("O sinal deve responder ao desafio atual da caixa.")
            prev=db.execute("SELECT dados FROM canal WHERE nome='sondagem'").fetchone()
            if prev and json.loads(prev["dados"]).get("valor")==valor:
                return
            db.execute("INSERT OR REPLACE INTO canal VALUES('sondagem',?,?)",
                       (time.time(),normal({"valor":valor,"origem":origem})))
    def eventos(self, ident):
        with self.transacao() as db:
            return [dict(r) for r in db.execute("SELECT seq,quando,tipo,dados FROM evento WHERE demanda=? ORDER BY seq",(ident,))]

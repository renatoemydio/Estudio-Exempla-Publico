"""Contrato de tentativas dos trabalhadores de áudio, imagem, auditoria, alinhamento e montagem."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import time

TIPOS = {"AUDIO","IMAGEM","AUDITORIA","ALINHAMENTO","MONTAGEM"}
TERMINAIS = {"PERSISTIDA","RETIDA","FALHOU"}

def texto(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)

def arquivo(path):
    with Path(path).open("rb") as f:
        h=hashlib.sha256()
        for bloco in iter(lambda:f.read(1024*1024),b""): h.update(bloco)
    return {"arquivo":str(Path(path).resolve()),"sha256":h.hexdigest()}


def registrar(pasta, tipo, ident, fase, entrada=None, saida=None):
    if tipo not in TIPOS or not ident or fase not in ({"ADMITIDA","ACEITA"} | TERMINAIS):
        raise ValueError("Contrato de tentativa inválido.")
    pasta=Path(pasta)
    pasta.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(pasta/"tentativas_workers.sqlite3",timeout=15)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE IF NOT EXISTS tentativa(tipo TEXT,id TEXT,estado TEXT,entrada TEXT,saida TEXT,alterada REAL,PRIMARY KEY(tipo,id))")
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT estado,entrada,saida FROM tentativa WHERE tipo=? AND id=?",(tipo,ident)).fetchone()
        if row is None:
            if fase!="ADMITIDA" or entrada is None: raise ValueError("Tentativa sem admissão identificada.")
            db.execute("INSERT INTO tentativa VALUES(?,?,?,?,NULL,?)",(tipo,ident,fase,texto(entrada),time.time()))
        else:
            anterior, insumos, recibo = row
            if entrada is not None and insumos!=texto(entrada): raise ValueError("Identificador com insumos divergentes.")
            if fase=="ADMITIDA": return anterior
            if anterior in TERMINAIS:
                if fase!=anterior or recibo!=texto(saida): raise ValueError("Tentativa já encerrada com outro resultado.")
                return anterior
            db.execute("UPDATE tentativa SET estado=?,saida=?,alterada=? WHERE tipo=? AND id=?",
                       (fase,texto(saida),time.time(),tipo,ident))
    return fase


def consultar(pasta,tipo=None):
    p=Path(pasta)/"tentativas_workers.sqlite3"
    if not p.exists(): return []
    with closing(sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        sql="SELECT tipo,id,estado,entrada,saida FROM tentativa"
        rows=db.execute(sql+(" WHERE tipo=?" if tipo else "")+" ORDER BY alterada DESC",(tipo,) if tipo else ())
        return [{"tipo":t,"id":i,"estado":e,"entrada":json.loads(a),"saida":json.loads(s) if s else None} for t,i,e,a,s in rows]

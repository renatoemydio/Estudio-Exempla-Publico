"""Leitura da documentação vigente e reserva persistente antes de criar o episódio."""
import hashlib
import os
from pathlib import Path
import re
import tempfile
from uuid import UUID

from ambiente_execucao import ROOT, validar_area
import controle_operador as api

TOOL={"name":"exempla_preflight","description":"Confere a raiz, a documentação e o acervo. RESERVAR exige operação ativa e UUID idempotente.",
      "inputSchema":{"type":"object","properties":{"acao":{"enum":["VERIFICAR","RESERVAR"]},"comando":{"type":"string"}},
                     "required":["acao"],"additionalProperties":False}}
RAIZES=("01_Episódios em Produção","02_Episódios Publicados")
VERSAO=re.compile(r"Exempla_Documentos-v(\d+(?:\.\d+)*)",re.I)
EP=re.compile(r"(?<![a-z0-9])EP(\d{1,4})(?!\d)",re.I)


def documentos(root):
    base=validar_area(root/"00_Documentos do Projeto")
    versoes=[(tuple(map(int,m[1].split("."))),p) for p in base.iterdir() if p.is_dir() and (m:=VERSAO.fullmatch(p.name))]
    if not versoes: raise ValueError("Diretório versionado dos documentos do projeto ausente.")
    versao,pasta=max(versoes)
    itens={}
    for numero in range(1,11):
        prefixo=f"{numero:02}"
        candidatos=list(pasta.glob(prefixo+"_*.md"))
        if len(candidatos)!=1: raise ValueError("Documento ausente ou ambíguo: "+prefixo)
        p=validar_area(candidatos[0])
        if not p.is_relative_to(pasta.resolve()): raise ValueError("Documento redirecionado.")
        raw=p.read_bytes()
        if not raw.decode("utf-8-sig").strip(): raise ValueError("Documento vazio: "+prefixo)
        itens[prefixo]={"arquivo":p.name,"sha256":hashlib.sha256(raw).hexdigest()}
    return pasta.name,itens


def codigos(root):
    numeros=set()
    def falhou(e): raise e
    for nome in RAIZES:
        base=validar_area(root/nome)
        if not base.is_dir(): raise ValueError("Raiz do acervo ausente: "+nome)
        for pasta,dirs,files in os.walk(base,onerror=falhou,followlinks=False):
            for n in dirs+files: numeros.update(int(m[1]) for m in EP.finditer(n))
            dirs[:]=[n for n in dirs if (Path(pasta)/n).resolve()==Path(pasta)/n]
    return numeros


def executar(args,data,cliente=""):
    acao=args.get("acao")
    if acao not in ("VERIFICAR","RESERVAR"): raise ValueError("Ação de preflight desconhecida.")
    with api.locked(data):
        path=data/"reservas_episodios.json"
        reservas=api.read(path,{})
        key=str(UUID(args["comando"])) if acao=="RESERVAR" else None
        if key in reservas: return reservas[key]
        versao,docs=documentos(ROOT)
        numeros=codigos(ROOT)
        with tempfile.NamedTemporaryFile(dir=validar_area(ROOT/RAIZES[0]),prefix=".preflight-") as teste:
            teste.write(b"ok");teste.flush();os.fsync(teste.fileno())
        resultado={"cliente":cliente or "SEM_IDENTIFICACAO_MCP","raiz":str(ROOT),"versao":versao,"documentos":docs,
                   "lidos":["01","02","03","04","10"],"escrita_verificada":True,"codigos_no_acervo":len(numeros)}
        if acao=="RESERVAR":
            api.require_active(data)
            numeros.update(int(x["episodio"][2:]) for x in reservas.values())
            numero=max(numeros,default=0)+1
            if numero>999: raise ValueError("Faixa EP001–EP999 esgotada no coordenador.")
            resultado.update(episodio=f"EP{numero:03}",comando=key,inicio=api.utc())
            reservas[key]=resultado
            api.write(path,reservas)
        return resultado

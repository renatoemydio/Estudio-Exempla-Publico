"""Executa os critérios da Fase 04 contra instalações descartáveis do pacote identificado."""
import argparse
from hashlib import sha256
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Lock

_cliente = None
_trava = Lock()

LINHA = Path("99_Teste_Estudio/Estudio_Exempla_v0.54")
DADOS = Path("99_Work/01_Controle/Estudio")


def ler(path):
    return json.loads(Path(path).read_bytes())


def salvar(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def sha(path):
    with path.open("rb") as f:
        h = sha256()
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def cli(*args, check=True, **opcoes):
    return subprocess.run([str(a) for a in args], encoding="utf-8", errors="replace", capture_output=True,
                          check=check, timeout=opcoes.pop("timeout", 120), **opcoes)


def mcp(root, nome, dados=None, falha=False, blocos=False):
    pacote = {"jsonrpc":"2.0", "id":1, "method":"tools/call",
              "params":{"name":"exempla_"+nome, "arguments":dados or {}}}
    with _trava:
        _cliente.stdin.write(json.dumps(pacote)+"\n")
        _cliente.stdin.flush()
        msg = json.loads(_cliente.stdout.readline())
    result = msg.get("result", {})
    erro = bool(result.get("isError") or msg.get("error"))
    assert erro == falha, (nome,msg)
    if blocos: return result["content"]
    payload = result.get("content", [{}])[0].get("text", "")
    try:
        return json.loads(payload)
    except ValueError:
        return payload


def recusa(acao, *args, **kwargs):
    try:
        acao(*args, **kwargs)
    except (ValueError, OSError, RuntimeError) as e:
        return str(e)
    raise AssertionError("O produto admitiu a operação incompatível.")


def episodio(root, code="EP991"):
    ep = root/"01_Episódios em Produção"/(code+"_FIXTURE_HOMOLOGACAO")
    ep.mkdir(parents=True, exist_ok=True)
    from aplicacao_respostas import chamar_nucleo
    data = root/DADOS
    chamar_nucleo(data, "exempla_configurar_raiz", {"raiz":str(root)})
    chamar_nucleo(data, "exempla_criar_episodio", {"episodio":code,"titulo":"Homologação isolada"})
    return ep


def exercitar(a):
    global _cliente
    sys.modules["homologar"] = sys.modules[__name__]
    root = a.perfil.resolve()
    assert root.name=="Perfil isolado" and ler(root/"ISOLATED_VALIDATION.json")["perfil"]=="HOMOLOGACAO"
    os.environ["ESTUDIO_EXEMPLA_DATA_DIR"] = str(root/DADOS)
    os.environ["EXEMPLA_VALIDACAO_MCP_NATIVO"] = "1"
    sys.path.insert(0,str(root/LINHA))
    app = root/LINHA
    with subprocess.Popen([app/"Estudio_Exempla.exe"], cwd=app, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          encoding="utf-8", errors="strict") as _cliente:
        try:
            import ambiente_execucao
            assert ambiente_execucao.ISOLADO and ambiente_execucao.ROOT==root and ambiente_execucao.DATA==root/DADOS
            for nome in a.grupos:
                assert nome.isidentifier()
                modulo = importlib.import_module("homologar_"+nome)
                modulo.executar(root, a.distribuicao.resolve(), a.saida)
        finally:
            _cliente.stdin.close()


def executar(a):
    dist = a.distribuicao.resolve()
    manifesto = dist/"MANIFESTO_PROGRAMA.json"
    saida = a.saida.resolve()
    saida.mkdir(parents=True,exist_ok=True)
    erros = []
    for nome in a.grupos:
        if not nome.isidentifier():
            raise ValueError("Nome de grupo inválido")
        with tempfile.TemporaryDirectory(prefix="exempla-hom-"+nome+"-") as tmp:
            root = Path(tmp)/"Perfil isolado"
            cli(sys.executable, "-X","utf8","-B",dist/"instalacao.py","instalar","--raiz",root,"--python",sys.executable)
            if nome=="limpeza":
                protegida=root.parent/"Validacao/sentinela-de-ensaio"
                protegida.mkdir(parents=True);(protegida/"nota.txt").write_bytes(b"sentinela")
                import _winapi
                _winapi.CreateJunction(str(protegida),str(root/"juncao-de-ensaio"))
            registro = root.parent/"Validacao/resultado"
            resultado = cli(sys.executable,"-X","utf8","-B",__file__,dist,registro,nome,"--perfil",root,check=False,timeout=900)
            if resultado.returncode:
                erro = (resultado.stderr or resultado.stdout).replace(str(root),"<perfil>").strip()[-1800:]
                salvar(saida/(nome+".falha.json"),{"manifesto":sha(manifesto),"erro":erro})
                erros.append(nome)
                print(nome,erro,flush=True)
            else:
                prova=ler(registro/(nome+".json"))
                assert prova["manifesto"]==sha(manifesto)
                if nome=="operacao":
                    from homologar_operacao import conferir_janela
                    conferir_janela(root,prova)
                salvar(saida/(nome+".json"),prova)
                print(nome,", ".join(prova["criterios"]),flush=True)
    if erros:
        raise SystemExit(1)


def registrar(pasta, nome, dist, criterios):
    assert criterios and all(v for v in criterios.values())
    salvar(pasta/(nome+".json"), {"fonte":ler(dist/"MANIFESTO_PROGRAMA.json")["fonte_commit"],
            "manifesto":sha(dist/"MANIFESTO_PROGRAMA.json"),"criterios":criterios})


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("distribuicao",type=Path)
    p.add_argument("saida",type=Path)
    p.add_argument("grupos",nargs="+")
    p.add_argument("--perfil",type=Path)
    a=p.parse_args()
    if a.perfil: exercitar(a)
    else: executar(a)

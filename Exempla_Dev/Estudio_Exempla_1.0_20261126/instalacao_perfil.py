"""Instalação de homologação recuperável. Os dados e as credenciais ficam fora do inventário do programa."""
from contextlib import closing, contextmanager
import ctypes
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import sys
import tempfile
from uuid import uuid4

LINHA = "99_Teste_Estudio/Estudio_Exempla_v0.54"
MARCA = "ISOLATED_VALIDATION.json"
MANIFESTO = "MANIFESTO_PROGRAMA.json"
CONTROLE = "99_Work/01_Controle/Estudio"


def sha(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def ler(p):
    return json.loads(p.read_bytes())


def seguro(base, nome):
    rel = PurePosixPath(nome)
    if not rel.parts or rel.is_absolute() or any(c in nome for c in ("\\", ":")) or ".." in rel.parts:
        raise ValueError(f"Caminho inválido no manifesto: {nome}")
    path = base.joinpath(*rel.parts)
    if not path.resolve().is_relative_to(base.resolve()) or path.resolve() != path.absolute():
        raise ValueError(f"Caminho redirecionado: {nome}")
    return path


def atomico(p, escrever):
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, nome = tempfile.mkstemp(dir=p.parent, prefix=".fase04-")
    try:
        with os.fdopen(fd, "wb") as out:
            escrever(out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(nome, p)
    finally:
        Path(nome).unlink(missing_ok=True)


def gravar(p, obj):
    atomico(p, lambda f: f.write((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()))


def copiar(de, para):
    with de.open("rb") as origem:
        atomico(para, lambda f: shutil.copyfileobj(origem, f))


@contextmanager
def trava_dados(data):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.ReleaseMutex.argtypes = kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    chave = hashlib.sha256(os.path.normcase(str(data.resolve())).encode()).hexdigest()[:24]
    handle = kernel.CreateMutexW(None, False, "Local\\Exempla_Operador_" + chave)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if kernel.WaitForSingleObject(handle, 15000) not in (0, 128):
            raise TimeoutError("Coordenador ocupado.")
        try:
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


def mapa(pasta):
    assinatura = sha(pasta / MANIFESTO)
    files = ler(pasta / MANIFESTO)["arquivos"]
    saida = {}
    for nome, digest in files.items():
        fonte = seguro(pasta, nome)
        if sha(fonte) != digest:
            raise ValueError("Hash divergente no pacote: " + nome)
        if nome.startswith("Candidata/" + LINHA + "/"):
            destino = nome[len("Candidata/"):]
        elif nome.startswith(("Ponte/Fonte/", "plugins/operacao/")) or nome == "Abrir_Estudio_Exempla.cmd":
            destino = nome
        else:
            continue
        if ".private" in PurePosixPath(destino).parts or destino.casefold() in {n.casefold() for n in saida}:
            raise ValueError("Destino reservado ou duplicado: " + destino)
        saida[destino] = (fonte, digest)
    for nome in (LINHA + "/Estudio_Exempla.exe", LINHA + "/Estudio_Exempla_Painel.exe", "Ponte/Fonte/INICIAR-CONEXAO.ps1"):
        if nome not in saida:
            raise ValueError("Composição incompleta: " + nome)
    return assinatura, saida


def guardar_versao(pasta, repo):
    versao, itens = mapa(pasta)
    dest = repo / versao
    for nome, (fonte, digest) in itens.items():
        alvo = seguro(dest, nome)
        if not alvo.is_file() or sha(alvo) != digest:
            copiar(fonte, alvo)
    gravar(dest / "arquivos.json", {nome: item[1] for nome, item in itens.items()})
    copiar(pasta / MANIFESTO, dest / MANIFESTO)
    return versao


def inventario(repo, versao):
    if not versao:
        return {}
    if len(versao) != 64 or any(c not in "0123456789abcdef" for c in versao):
        raise ValueError("Identidade da versão inválida.")
    dest = repo / versao
    if sha(dest / MANIFESTO) != versao:
        raise ValueError("Manifesto em custódia alterado.")
    arquivos = ler(dest / "arquivos.json")
    orig = ler(dest / MANIFESTO)["arquivos"]
    for nome, digest in arquivos.items():
        rel = ("Candidata/" + nome) if nome.startswith(LINHA + "/") else nome
        if orig.get(rel) != digest or sha(seguro(dest, nome)) != digest:
            raise ValueError("Custódia da versão divergente: " + nome)
    esperados = {n.removeprefix("Candidata/") for n in orig if n.startswith(("Candidata/"+LINHA+"/","Ponte/Fonte/","plugins/operacao/")) or n=="Abrir_Estudio_Exempla.cmd"}
    if set(arquivos) != esperados:
        raise ValueError("Inventário em custódia incompleto.")
    return arquivos


def fotografia(data, destino):
    destino.mkdir(parents=True)
    for path in sorted(data.rglob("*")):
        if not path.is_file() or path.name.endswith(("-wal", "-shm",".lock")):
            continue
        af = seguro(destino, path.relative_to(data).as_posix())
        af.parent.mkdir(parents=True, exist_ok=True)
        with path.open("rb") as f:
            sqlite = f.read(16) == b"SQLite format 3\0"
        if sqlite:
            with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as src, closing(sqlite3.connect(af)) as dst:
                src.backup(dst)
                if dst.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise ValueError("Cópia do banco inválida: " + path.name)
        else:
            copiar(path, af)
    gravar(destino / "inventario-backup.json", {p.relative_to(destino).as_posix():sha(p) for p in destino.rglob("*") if p.is_file()})


def conferir_contrato(root, repo, destino):
    if not (root/"Ponte/Fonte/.private/credencial.dpapi").is_file(): return
    exigido=ler(repo/destino/MANIFESTO).get("contrato_ponte")
    if not exigido: return
    data=seguro(root,ler(root/"perfil_estudio.json")["dados"])
    sinal=data/"ponte_operacao_local.json"
    if not sinal.is_file(): raise ValueError("Consulte o agente de homologação antes de trocar o contrato Web.")
    info=ler(sinal)
    from datetime import datetime,timezone
    utc=info.get("ultimo_ok")
    idade=(datetime.now(timezone.utc)-datetime.fromisoformat(utc.replace("Z","+00:00"))).total_seconds() if utc else 9999
    # A versão anterior identifica o protocolo operacional 1 pelo sinal dos avisos.
    observado={"operacao":info.get("operacao_protocolo",1 if info.get("avisos_disponiveis") else 0),
               "editorial":info.get("editorial_protocolo",0)}
    if info.get("erro") or not 0<=idade<=120 or observado!=exigido:
        raise ValueError("Contrato da ponte não confirmado para a composição de destino. A versão ativa foi preservada.")


def aplicar(root, area, trans, falha=None):
    repo = area / "versoes"
    orig, nova = (inventario(repo, trans[k]) for k in ("anterior", "destino"))
    for i, nome in enumerate(sorted(orig.keys() | nova.keys()), 1):
        alvo = seguro(root, nome)
        digest = sha(alvo) if alvo.is_file() else None
        if digest == nova.get(nome):
            continue
        if digest != orig.get(nome):
            raise ValueError("Programa ativo divergiu. Cópias preservadas: " + nome)
        if nome in nova:
            copiar(seguro(repo / trans["destino"], nome), alvo)
        else:
            retirado = seguro(area / "retirados" / trans["id"], nome)
            retirado.parent.mkdir(parents=True, exist_ok=True)
            os.replace(alvo, retirado)
        if falha:
            falha(i, nome)
    for nome, digest in nova.items():
        if sha(seguro(root, nome)) != digest:
            raise ValueError("Instalação divergente: " + nome)
    gravar(area / "ativa.json", {"ativa":trans["destino"], "anterior":trans["anterior"], "transacao":trans["id"]})
    gravar(area / "historico" / (trans["id"]+".json"), {**trans,"estado":"APLICADA"})
    (area / "pendente.json").unlink()


def diagnosticar(root):
    if not (root/MARCA).is_file(): raise ValueError("Perfil de homologação ausente.")
    cfg = ler(root/"perfil_estudio.json")
    recursos = cfg.get("recursos",{})
    def verificar(path, esperado=None, origem="perfil", versao=None):
        if not path: return {"estado":"NAO_CONFIGURADO","origem":origem}
        p = (root/path).resolve()
        if not p.is_file(): return {"estado":"ARQUIVO_AUSENTE","origem":origem}
        try:
            atual=sha(p)
        except OSError:
            return {"estado":"NAO_ACESSIVEL","origem":origem}
        return {"estado":"DIVERGENTE" if esperado and atual!=esperado else "PRESENTE",
                "sha256":atual,"bytes":p.stat().st_size,"origem":origem,"versao":versao}
    def carregar(path):
        try:
            obj=ler(path)
            if not isinstance(obj,dict): raise ValueError("Configuração inválida.")
            return obj,None
        except FileNotFoundError:
            return {},"ARQUIVO_AUSENTE"
        except (ValueError,OSError):
            return {},"CONFIGURACAO_INVALIDA"
    media = recursos.get("processamento")
    config,erro=carregar(root/media) if media else ({},None)
    data = seguro(root,cfg["dados"])
    workers,erro_audio=carregar(data/"workers_config.json")
    audio=workers.get("audio") if isinstance(workers.get("audio"),dict) else {}
    componentes={
            "python":verificar(cfg.get("python")),"node":verificar(cfg.get("node") or shutil.which("node")),
            "workflow":verificar(recursos.get("workflow"),recursos.get("workflow_sha256")),
            "python_imagem":verificar(recursos.get("python_imagem")),"motor_comfy":verificar(recursos.get("comfy_python")),
            "modelos_comfy":verificar(recursos.get("comfy_modelos")),"perfil_processamento":verificar(media),
            **{k:verificar(config.get(k),config.get(k+"_sha256"),"processamento") for k in ("whisper_cli","whisper_model")}}
    for k in ("ffmpeg","ffprobe"):
        valor=config.get(k,k)
        arquivo=root/valor
        componentes[k]=verificar(arquivo if arquivo.is_file() else shutil.which(valor),config.get(k+"_sha256"),"processamento")
    for k in ("difusao","encoder","vae"):
        ficha=recursos.get("pesos_visuais",{}).get(k,{})
        componentes[k]=verificar(ficha.get("arquivo"),ficha.get("sha256"),ficha.get("origem","pesos_visuais"),ficha.get("versao"))
    for k in ("dll","modelo","tokenizer","embedding"):
        nome=audio.get(k)
        if k=="modelo" and nome:
            nome=Path(audio.get("modelos_dir",""))/nome
        componentes[k]=verificar(nome,recursos.get("qwen_sha256",{}).get(k),"workers_config.audio",audio.get("backend"))
    if erro: componentes["perfil_processamento"]["estado"]=erro
    if erro_audio: componentes["configuracao_fala"]={"estado":erro_audio,"origem":"workers_config"}
    grupos={"imagem":("python_imagem","motor_comfy","modelos_comfy","workflow","difusao","encoder","vae"),
            "fala":("dll","modelo","tokenizer","embedding"),"montagem":("perfil_processamento","python_imagem","ffmpeg","ffprobe"),
            "alinhamento":("perfil_processamento","ffmpeg","whisper_cli","whisper_model"),"ponte":("node",)}
    capacidades={k:{"disponivel":all(componentes[i]["estado"]=="PRESENTE" for i in nomes),
                    "componentes":list(nomes),"verificacao":"ARQUIVOS_E_CONFIGURACAO"} for k,nomes in grupos.items()}
    if not recursos.get("qwen_habilitado"): capacidades["fala"]["disponivel"]=False
    def selecao(nome,campos):
        obj,_=carregar(data/nome)
        return {k:obj[k] for k in campos if k in obj}
    orientacoes={"DIVERGENTE":"Repor a versão indicada e conferir novamente o SHA-256.",
        "CONFIGURACAO_INVALIDA":"Corrigir o JSON do perfil e repetir o diagnóstico.",
        "NAO_ACESSIVEL":"Restabelecer a leitura do recurso para o usuário do perfil."}
    falhas=[{"componente":k,"estado":v["estado"],"acao":orientacoes.get(v["estado"],
             "Configurar o recurso no perfil ou restaurar o arquivo declarado e repetir o diagnóstico.")}
            for k,v in componentes.items() if v["estado"]!="PRESENTE"]
    ativa,_=carregar(root/".instalacao/ativa.json")
    return {"ambiente":cfg["ambiente"],"composicao":ativa.get("ativa"),"transacao_pendente":(root/".instalacao/pendente.json").exists(),
            "controle":selecao("controle_operador.json",("pausado","revisao","alterado_em","origem")),
            "atividade":selecao("atividade_trabalhador.json",("estado","episodio","cena","prompt_id","atualizado_em")),
            "ordem":selecao("ordem_audiovisual.json",("id","ate","episodios","prioridade_preservada")),
            "ultimo_avanco":selecao("ultima_persistencia_audiovisual.json",("episodio","cena","quando","sha256","prompt_id")),
            "recursos":componentes,"capacidades":capacidades,"falhas":falhas,
            "credencial_dpapi_presente":(root/"Ponte/Fonte/.private/credencial.dpapi").is_file()}


def workflow_padrao(pasta):
    nome = LINHA + "/recursos/workflow_flux2.json"
    fonte = pasta/"Candidata"/nome
    return {"workflow":nome,"workflow_sha256":sha(fonte)} if fonte.is_file() else {}


def restaurar_dados(root, foto, destino):
    if root != root.resolve() or ler(root/MARCA).get("perfil")!="HOMOLOGACAO":
        raise ValueError("Indique a raiz identificada do perfil de homologação.")
    cfg = ler(root/"perfil_estudio.json")
    data = seguro(root,cfg["dados"])
    origem,saida = seguro(root,foto),seguro(root,destino)
    if saida.is_relative_to(data) or saida.is_relative_to(root/".instalacao") or saida.is_relative_to(root/LINHA):
        raise ValueError("Use um destino separado do estado vivo, do programa e dos backups do instalador.")
    import sys
    sys.path.insert(0,str(root/LINHA))
    try:
        from recuperacao_dados import recuperar, DIARIO
        with trava_dados(root/".instalacao"), trava_dados(data):
            if not ler(data/"controle_operador.json").get("pausado"):
                raise ValueError("Pause o perfil antes de restaurar em cópia.")
            assinatura = recuperar(origem,data/DIARIO,saida)
    finally:
        sys.path.pop(0)
    return {"estado":"RESTAURADA_EM_COPIA","arquivo":destino,"sha256":assinatura}


def operar(pasta, raiz, acao, python=None, falha=None):
    # A primeira criação da marca e da área de versões também faz parte da transação.
    with trava_dados(Path(raiz).absolute()):
        return _operar(pasta,raiz,acao,python,falha)


def _operar(pasta, raiz, acao, python, falha):
    root = Path(raiz).absolute()
    if root != root.resolve() or root == Path(root.anchor):
        raise ValueError("Indique um diretório exclusivo para homologação.")
    root.mkdir(parents=True, exist_ok=True)
    marker = root / MARCA
    if not marker.is_file():
        if acao != "instalar" or any(root.iterdir()):
            raise ValueError("O primeiro destino deve ser um diretório vazio.")
        gravar(marker, {"fase":4,"perfil":"HOMOLOGACAO"})
    if ler(marker).get("perfil") != "HOMOLOGACAO":
        raise ValueError("Destino não registrado pelo instalador de homologação.")
    area = root / ".instalacao"
    area.mkdir(exist_ok=True)
    perfil = root / "perfil_estudio.json"
    with trava_dados(area):
        if not perfil.exists():
            gravar(perfil, {"ambiente":"HOMOLOGACAO","perfil_id":uuid4().hex,"raiz":str(root),"dados":CONTROLE,"python":str(python or sys.executable),
                            "protocolo_apresentacao":2,"coordenador_automatico":True,"espelho":"Espelho_Simulado","recursos":workflow_padrao(pasta)})
        data = seguro(root, ler(perfil)["dados"])
        data.mkdir(parents=True, exist_ok=True)
        for diretorio in ("01_Episódios em Produção","Espelho_Simulado"):
            (root / diretorio).mkdir(exist_ok=True)
        (root.parent / "Validacao/temporarios").mkdir(parents=True, exist_ok=True)
        with trava_dados(data):
            pausa = data / "controle_operador.json"
            if not pausa.exists():
                gravar(pausa, {"pausado":True,"revisao":1,"eventos":[],"origem":"instalador"})
            if ler(pausa).get("pausado") is not True:
                raise ValueError("A atualização necessita da pausa do perfil.")
            execucao = data / "execucao_audiovisual.json"
            if execucao.exists() and ler(execucao).get("estado") in ("ENVIO_INICIADO","ACEITA_PELO_MOTOR"):
                raise ValueError("Existe um envio de mídia por conciliar.")
            diario, ativa = area / "pendente.json", area / "ativa.json"
            if diario.exists():
                aplicar(root, area, ler(diario), falha)
            atual = ler(ativa) if ativa.is_file() else {}
            if acao in ("verificar","recuperar"):
                if not atual.get("ativa"):
                    raise ValueError("O perfil ainda não possui uma composição.")
                for nome, digest in inventario(area / "versoes", atual["ativa"]).items():
                    if sha(seguro(root,nome)) != digest:
                        raise ValueError("Hash ativo divergente: " + nome)
                return atual
            if acao == "retornar":
                destino = atual.get("anterior")
                if not destino:
                    raise ValueError("O perfil ainda não possui versão anterior.")
            else:
                destino = guardar_versao(pasta, area / "versoes")
            if destino == atual.get("ativa"):
                for nome, digest in inventario(area / "versoes", destino).items():
                    if sha(seguro(root,nome)) != digest:
                        raise ValueError("Programa ativo divergente: " + nome)
                return atual
            conferir_contrato(root,area/"versoes",destino)
            trans = {"id":uuid4().hex,"anterior":atual.get("ativa"),"destino":destino,"acao":acao}
            fotografia(data, area / "backups" / trans["id"])
            gravar(diario, trans)
            aplicar(root, area, trans, falha)
            return ler(ativa)

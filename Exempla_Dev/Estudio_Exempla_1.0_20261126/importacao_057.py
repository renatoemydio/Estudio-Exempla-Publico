"""Converte uma cópia pausada 0.57 em perfil versionado e chama o instalador do ZIP oficial."""
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

PONTE_ANTIGA = "Exempla_Dev/Integracao_Motor_Visual_v1_20261106/Conexao_Movel_Isolada"
PONTE = "Ponte/Fonte"


def importar(distribuicao, raiz, python=None):
    distribuicao = distribuicao.resolve()
    sys.path.insert(0, str(distribuicao))
    import instalacao_perfil as inst
    raiz = raiz.absolute()
    if raiz != raiz.resolve() or raiz == Path(raiz.anchor) or (raiz / "perfil_estudio.json").exists() and inst.ler(raiz / "perfil_estudio.json").get("ambiente") != "HOMOLOGACAO":
        raise ValueError("Indique somente a cópia de homologação.")
    if inst.ler(raiz / inst.MARCA).get("perfil") != "HOMOLOGACAO":
        raise ValueError("A cópia precisa estar identificada como HOMOLOGACAO.")
    referencia = inst.ler(distribuicao / inst.MANIFESTO)
    candidata, novos = inst.mapa(distribuicao)
    dados = inst.seguro(raiz, inst.CONTROLE)
    area = inst.seguro(raiz, ".instalacao")
    area.mkdir(exist_ok=True)
    with inst.trava_dados(area), inst.trava_dados(dados):
        if inst.ler(dados / "controle_operador.json").get("pausado") is not True:
            raise ValueError("A cópia histórica deve estar pausada.")
        progresso = dados / "execucao_audiovisual.json"
        if progresso.is_file() and inst.ler(progresso).get("estado") in ("ENVIO_INICIADO", "ACEITA_PELO_MOTOR"):
            raise ValueError("Há uma tentativa em voo na cópia 0.57.")
        origem = area / "origem-0.57.json"
        ativa = area / "ativa.json"
        if not origem.is_file():
            if ativa.exists() or (area/"pendente.json").exists():
                raise ValueError("A instalação já possui outra linhagem.")
            anterior = preparar_retorno(inst, raiz, area, novos, referencia)
            inst.gravar(origem, {"versao": "0.57", "anterior": anterior, "candidata": candidata})
        registro = inst.ler(origem)
        if registro["candidata"] != candidata:
            raise ValueError("Retome a importação com a distribuição original.")
        if not ativa.exists():
            for rel, digest in inst.inventario(area/"versoes", registro["anterior"]).items():
                if inst.sha(inst.seguro(raiz, rel)) != digest:
                    raise ValueError("Cópia anterior divergente: " + rel)
            perfil = raiz / "perfil_estudio.json"
            if perfil.exists():
                anterior = inst.ler(perfil)
                if (anterior.get("ambiente") != "HOMOLOGACAO" or Path(anterior.get("raiz", "")).resolve() != raiz
                        or anterior.get("dados") != inst.CONTROLE):
                    raise ValueError("Perfil preexistente incompatível com a cópia.")
            else:
                inst.gravar(perfil, {"ambiente": "HOMOLOGACAO", "perfil_id": uuid4().hex, "raiz": str(raiz),
                    "dados": inst.CONTROLE, "python": str(python or sys.executable), "protocolo_apresentacao": 2,
                    "coordenador_automatico": True, "espelho": "Espelho_Simulado",
                    "recursos": inst.workflow_padrao(distribuicao)})
            inst.gravar(ativa, {"ativa": registro["anterior"], "anterior": None, "transacao": "importacao-0.57"})
        elif inst.ler(ativa)["ativa"] not in (registro["anterior"], candidata):
            raise ValueError("A cópia já foi atualizada por outra distribuição.")
    return inst.operar(distribuicao, raiz, "instalar", python)


def preparar_retorno(inst, raiz, area, novos, referencia):
    ponte_legada = PONTE_ANTIGA if inst.seguro(raiz, PONTE_ANTIGA + "/agente").is_dir() else PONTE
    itens = {}

    def incluir(rel, fonte, esperado=None):
        if not fonte.is_file():
            raise ValueError("Componente 0.57 ausente: " + rel)
        h = inst.sha(fonte)
        if esperado and h != esperado:
            raise ValueError("Componente 0.57 divergente: " + rel)
        alvo = inst.seguro(raiz, rel)
        if alvo.exists() and inst.sha(alvo) != h:
            raise ValueError("Colisão com componente anterior: " + rel)
        itens[rel] = (fonte, h)

    for nome, digest in referencia["anterior"].items():
        rel = inst.LINHA + "/" + nome
        incluir(rel, inst.seguro(raiz, rel), digest)
    for nome, digest in referencia["agente_ponte"]["anterior"].items():
        incluir(PONTE + "/agente/" + nome, inst.seguro(raiz, ponte_legada + "/agente/" + nome), digest)
    incluir(PONTE + "/INICIAR-CONEXAO.ps1", inst.seguro(raiz, ponte_legada + "/INICIAR-CONEXAO.ps1"))
    for rel in novos:
        if rel in itens:
            continue
        atual = inst.seguro(raiz, rel)
        if atual.is_file():
            incluir(rel, atual)
    # A versão anterior descreve os bytes locais reais, inclusive arquivos do perfil que serão substituídos.
    # Dados e credenciais não pertencem ao inventário de programa.
    with tempfile.TemporaryDirectory(prefix="inventario-057-", dir=area) as temp:
        pacote = Path(temp)
        arquivos = {}
        for rel, (fonte, digest) in sorted(itens.items()):
            membro = ("Candidata/" + rel) if rel.startswith(inst.LINHA + "/") else rel
            inst.copiar(fonte, inst.seguro(pacote, membro))
            arquivos[membro] = digest
        inst.gravar(pacote / inst.MANIFESTO, {"versao": "0.57", "situacao": "COPIA_DE_RETORNO_VERIFICADA",
            "referencia_de_origem": referencia["fonte_commit"], "arquivos": arquivos})
        versao = inst.guardar_versao(pacote, area/"versoes")
    for rel, (fonte, _) in itens.items():
        alvo = inst.seguro(raiz, rel)
        if not alvo.exists():
            inst.copiar(fonte, alvo)
    return versao

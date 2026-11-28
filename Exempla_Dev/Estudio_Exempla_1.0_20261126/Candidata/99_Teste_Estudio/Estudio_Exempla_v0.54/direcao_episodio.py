"""Leitura dos materiais reais de uma ordem. Todos os vínculos são relativos à raiz informada."""
import csv
from functools import lru_cache
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3


def _texto(path):
    return path.read_text(encoding="utf-8-sig")


@lru_cache(maxsize=8192)
def _hash(path, tamanho, mtime, ino):
    h = hashlib.sha256()
    with path.open("rb") as entrada:
        for parte in iter(lambda: entrada.read(1024 * 1024), b""):
            h.update(parte)
    return h.hexdigest()


def _arquivo(raiz, path, limite=None):
    path = path.resolve()
    if not path.is_relative_to((limite or raiz).resolve()):
        raise ValueError("Arquivo fora da área do material: " + str(path))
    st = path.stat()
    if not path.is_file():
        raise ValueError("Referência não é arquivo: " + str(path))
    return {"arquivo": path.relative_to(raiz).as_posix(),
            "sha256": _hash(path, st.st_size, st.st_mtime_ns, st.st_ino)}


def _um(pasta, padrao):
    arquivos = sorted(pasta.glob(padrao))
    if len(arquivos) != 1:
        raise ValueError(f"Esperado um arquivo ou diretório {padrao} em {pasta}; encontrados {len(arquivos)}.")
    return arquivos[0]


def _mapa(texto):
    resultado = {}
    colunas = None
    for linha in texto.splitlines():
        if not linha.startswith("|"):
            colunas = None
            continue
        campos = [c.strip().replace(r"\|", "|") for c in re.split(r"(?<!\\)\|", linha.strip("|"))]
        if campos[0] == "Cena" and any(c == "Ação" or c.startswith("Ação visual") for c in campos):
            colunas = campos
        elif colunas and re.fullmatch(r"[0-9]{2}", campos[0]):
            if len(campos) != len(colunas) or campos[0] in resultado:
                raise ValueError("Mapa do dossiê ambíguo na cena " + campos[0])
            resultado[campos[0]] = dict(zip(colunas, campos))
    return resultado


def _secoes(texto):
    """Reconhece ordens numeradas, títulos de cenas e lotes consagrados pelo projeto."""
    secoes, lotes, lote, atual = {}, {}, None, None
    for linha in texto.splitlines():
        cab = re.match(r"^##\s+Lote\s+([0-9]+)\b", linha, re.I)
        if cab:
            lote, atual = cab[1], None
            continue
        cab = re.match(r"^#{2,3}\s+(?:Cena\s+)?([0-9]{2})\b(?:\s+[-—–]\s*(.+))?", linha, re.I)
        num = re.match(r"^([0-9]{2})\.\s+\*\*(.*?)\*\*(.*)$", linha)
        if cab or num:
            atual = (cab or num)[1]
            if atual in secoes:
                raise ValueError("Cena duplicada na fonte: " + atual)
            secoes[atual] = [linha]
            lotes[atual] = lote
        elif linha.startswith("#"):
            atual = None
        elif atual:
            secoes[atual].append(linha)
    return {n: "\n".join(linhas).strip() for n, linhas in secoes.items()}, lotes


def _direcao(texto):
    partes = re.split(r"(?m)^##\s+", texto)
    return "\n\n".join(p.strip() for p in partes if re.match(r"4\.\s+Direção", p, re.I))


def _historicos(raiz):
    return sorted((raiz / "99_Work").glob("02_Roteiros_Catolicos_*"))


def _planos(raiz, codigo, controle, cenas, historicos):
    catalogo = controle / (codigo + "_PLANOS-DE-RETOMADA.json")
    res = {n: [] for n in cenas}
    if catalogo.is_file():
        origem = _arquivo(raiz, catalogo)
        for num, item in json.loads(_texto(catalogo)).items():
            if num in res:
                res[num].append((origem, item, None, "CATALOGO_DO_EPISODIO"))
    for hist in historicos:
        # Há planos unitários em subpastas e planos por lote na pasta de uma operação.
        paths = {*hist.glob("*/PLANO.json"), *hist.glob("*/" + codigo + "_CENA*/PLANO.json")}
        for path in sorted(paths):
            cab = json.loads(_texto(path))
            if not isinstance(cab, dict) or cab.get("episodio") != codigo:
                continue
            itens = [r for r in cab.get("itens", [cab]) if str(r.get("cena")).zfill(2) in res]
            if not itens:
                continue
            origem = _arquivo(raiz, path, hist)
            recibo = path.with_name("RECIBO_ENVIO.json")
            envio = None
            if recibo.is_file():
                rec = json.loads(_texto(recibo))
                envio = {**_arquivo(raiz, recibo, hist), "id_motor": rec.get("prompt_id"),
                         "alcance": "LOTE" if len(cab.get("itens", [])) > 1 else "CENA"}
            for item in itens:
                res[str(item["cena"]).zfill(2)].append((origem, item, envio, "HISTORICO"))
    return res


def _referencia(raiz, ep, item, imagens, arquivo_plano, historicos):
    nome = item.get("referencia")
    esperado = item.get("referencia_sha256")
    if not nome or not esperado:
        return None
    for base in (raiz, ep):
        explicita = (base / str(nome)).resolve()
        if explicita.is_relative_to(ep) and explicita.is_file():
            ref = _arquivo(raiz, explicita, ep)
            return {**ref, "confere": ref["sha256"] == esperado}
    # Lotes antigos usavam aliases como "estrada". Somente o conteúdo identifica a imagem.
    for p in imagens:
        ref = _arquivo(raiz, p, ep)
        if ref["sha256"] == esperado:
            return {**ref, "confere": True}
    # Algumas referências documentais ficavam só na entrada do motor daquele lote.
    workflow = arquivo_plano.with_name("WORKFLOW.json")
    if workflow.is_file():
        graph = json.loads(_texto(workflow))
        nomes = {n["inputs"]["image"] for n in graph.values() if n.get("class_type") == "LoadImage"
                 and isinstance(n.get("inputs", {}).get("image"), str)}
        for hist in historicos:
            if not arquivo_plano.is_relative_to(hist):
                continue
            runtime = hist/"00_Runtime_Visual"
            for pasta in [runtime/"input", *runtime.glob("*/input")]:
                for nome in sorted(nomes):
                    path = (pasta / nome).resolve()
                    if path.is_relative_to(pasta.resolve()) and path.is_file():
                        ref = _arquivo(raiz, path, hist)
                        if ref["sha256"] == esperado:
                            return {**ref, "confere": True, "escopo": "ACERVO_HISTORICO"}
    return None


def _revisoes(raiz, codigo, historicos, mf):
    resultado = []
    for hist in historicos:
        for path in sorted(hist.glob("*/" + codigo + "_Revisao_*/INDICE_DA_REVISAO.json")):
            indice = json.loads(_texto(path))
            if indice.get("episodio") != codigo:
                raise ValueError("Índice de revisão de outro episódio: " + str(path))
            prancha = _arquivo(raiz, path.parent / indice["prancha"], hist)
            resultado.append({"indice": _arquivo(raiz, path, hist), "revisao": indice["revisao"],
                              "prancha": prancha, "prancha_confere": prancha["sha256"] == indice["prancha_sha256"],
                              "manifesto_confere": mf["sha256"] == indice["manifesto_sha256"],
                              "estado_no_indice": indice.get("aprovacao_visual"),
                              "quantidade": len(indice["cenas"])})
    return resultado


def recuperar_materiais(raiz, codigo, cena=None):
    """Devolve dossiê, lotes declarados, referências, estado da linha e histórico para conferência.

    A função não participa da fila nem escreve decisões. Um recibo legado pode cobrir um
    lote inteiro; o trabalhador deve consultar esse ID e conferir a saída da cena individual.
    """
    raiz = Path(raiz).resolve()
    if not re.fullmatch(r"EP[0-9]{3}", codigo):
        raise ValueError("Identificador de episódio inválido.")
    ep = _um(raiz / "01_Episódios em Produção", codigo + "_*").resolve()
    ctrl, vis, docs = ep / "99_Work/01_Controle", ep / "99_Work/02_Visual", ep / "01_Dossie de Producao"
    pasta_dados = raiz / "99_Work/01_Controle/Estudio"
    estado = json.loads(_texto(pasta_dados / "estudio_exempla_estado.json"))
    ordem = json.loads(_texto(pasta_dados / "ordem_audiovisual.json"))
    canonico = estado["episodios"][codigo]
    mf_path = ctrl / (codigo + "_MANIFESTO-DE-CENAS.csv")
    mf = _arquivo(raiz, mf_path, ep)
    linhas = list(csv.DictReader(io.StringIO(_texto(mf_path)), delimiter=";"))
    numeros = [r["cena"] for r in linhas]
    if not numeros or numeros != [f"{n:02d}" for n in range(1, len(linhas) + 1)]:
        raise ValueError("Manifesto sem numeração contínua: " + codigo)
    doss = _um(docs, codigo + "_Dossie-de-Producao*.md")
    ov = _um(docs, codigo + "_Ordem-de-Geracao-Visual*.md")
    texto_dossie = _texto(doss)
    mapa = _mapa(texto_dossie)
    secoes, lotes = _secoes(_texto(ov))
    if list(mapa) != numeros or list(secoes) != numeros:
        raise ValueError("As cenas do dossiê, da ordem visual e do manifesto divergem: " + codigo)
    requisitadas = numeros if cena is None else [str(cena).zfill(2)]
    if any(n not in numeros for n in requisitadas):
        raise ValueError("Cena fora do manifesto: " + str(cena))
    historicos = _historicos(raiz)
    fontes = sorted(p for p in docs.glob(codigo + "_*.md") if "prompt" in p.name.casefold())
    planos = _planos(raiz, codigo, ctrl, requisitadas, historicos)
    referencias = sorted(p for pasta in ("Candidatas", "Referencias", "Brutas")
                         for p in (vis / pasta).glob("*") if p.is_file() and p.suffix.lower() in {".jpg",".jpeg",".png"})
    restricoes = sorted({*(ctrl.glob(codigo + "_PENDENCIAS.md")), *ctrl.glob(codigo + "_ESTADO-DO-EPISODIO.md"),
                         *ctrl.glob(codigo + "_Titulo*.md"), *vis.glob(codigo + "_PESQUISA*.md"),
                         *(p for h in historicos for p in h.glob("*/" + codigo + "_Parecer_Paineis_Continuidade.md"))})
    arquivos_prompt = [(_arquivo(raiz, p, ep), _secoes(_texto(p))[0]) for p in fontes]
    resultado = []
    for linha in linhas:
        n = linha["cena"]
        if n not in requisitadas:
            continue
        prefixo = codigo + "_CENA" + n + "_"
        tentativas = {}
        for chave in ("arquivo_bruto", "arquivo_candidato", "master"):
            if linha.get(chave):
                tentativas[chave] = _arquivo(raiz, ctrl / linha[chave], ep)
        fisicos = sorted(p for sub in ("Brutas", "Candidatas") for p in (vis/sub).glob(prefixo+"*.png"))
        notas = sorted(p for p in vis.glob(prefixo + "*.md") if p.is_file())
        materiais = []
        for origem, item, envio, tipo in planos[n]:
            tentativa = item.get("tentativa", "")
            produzida = any(re.match(re.escape(prefixo + tentativa) + r"[_\.]", p.name) for p in fisicos)
            arquivo_plano = raiz/origem["arquivo"]
            referencia = _referencia(raiz, ep, item, referencias, arquivo_plano, historicos)
            estudo = None
            if item.get("estudo_sha256"):
                origem_estudo = arquivo_plano.with_name("ORIGEM.json")
                if origem_estudo.is_file():
                    dados_estudo = json.loads(_texto(origem_estudo))
                    origem_img = (raiz / dados_estudo["imagem_origem"]).resolve()
                    if any(origem_img.is_relative_to(h) for h in historicos) and origem_img.is_file():
                        estudo = _arquivo(raiz, origem_img)
                        estudo["confere"] = estudo["sha256"] == item["estudo_sha256"] == dados_estudo["imagem_sha256"]
            if produzida:
                situacao = "TENTATIVA_COM_ARQUIVO"
            elif envio:
                situacao = "CONCILIAR_ENVIO"
            elif linha.get("arquivo_candidato") or linha.get("master") or item.get("estado_anterior") != linha["estado"]:
                situacao = "PLANO_HISTORICO"
            elif not referencia or not referencia["confere"] or not item.get("prompt"):
                situacao = "MATERIAL_INCOMPLETO"
            else:
                situacao = "PLANO_PARA_CONFERENCIA"
            materiais.append({"origem": origem, "tipo": tipo, "tentativa": tentativa, "situacao": situacao,
                              "plano": item, "recibo": envio, "referencia": referencia, "estudo_anterior": estudo})
        resultado.append({"cena": n, "linha": linha, "mapa": mapa[n], "ordem_visual": secoes[n],
                          "lote_declarado": lotes[n], "prompts_documentados":
                          [{**p, "trecho": partes[n]} for p, partes in arquivos_prompt if n in partes],
                          "arquivos_da_linha": tentativas, "planos": materiais,
                          "notas_da_cena": [_arquivo(raiz, p, ep) for p in notas]})
    tarefas = [t for ident, t in estado.get("tarefas_operacionais", {}).items()
               if t.get("episodio") == codigo or ident == ordem.get("tarefa")]
    lotes_declarados = []
    for numero in dict.fromkeys(lotes.values()):
        lotes_declarados.append({"numero": numero, "cenas": [n for n in numeros if lotes[n] == numero]})
    if mf["sha256"] != _arquivo(raiz, mf_path, ep)["sha256"]:
        raise ValueError("Manifesto alterado durante a leitura: " + codigo)
    orientacao = _direcao(texto_dossie)
    if not orientacao and all(row.get("Ação") and row.get("Continuidade") for row in mapa.values()):
        orientacao = "\n".join(f"Cena {n}. {row['Ação']} {row['Continuidade']}" for n,row in mapa.items())
    return {"episodio": codigo, "ordem_vigente": ordem, "incluido_na_ordem": codigo in ordem.get("episodios", []),
            "estado_canonico": canonico.get("estado"), "pausado": canonico.get("pausado"),
            "pausado_global": json.loads(_texto(pasta_dados/"controle_operador.json"))["pausado"],
            "aprovacoes_registradas": canonico.get("aprovacoes", []), "tarefas_vinculadas": tarefas,
            "manifesto": mf, "dossie": _arquivo(raiz, doss, ep), "direcao_do_episodio": orientacao,
            "ordem_visual": _arquivo(raiz, ov, ep), "lotes": lotes_declarados,
            "restricoes_documentais": [{**_arquivo(raiz, p), "texto": _texto(p)} for p in restricoes],
            "revisoes_historicas": _revisoes(raiz, codigo, historicos, mf), "cenas": resultado}


def dados_png(path, metadados=None):
    """Valida cabeçalho e CRC dos blocos e lê o grafo realmente gravado pelo ComfyUI."""
    import struct
    import zlib
    dims = None
    graph = None
    with path.open("rb") as f:
        if f.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError("Assinatura PNG inválida.")
        while True:
            head = f.read(8)
            if len(head) != 8:
                raise ValueError("Arquivo PNG incompleto.")
            tamanho, tipo = struct.unpack(">I4s", head)
            if tamanho > 64 * 1024 * 1024:
                raise ValueError("Bloco PNG excede o limite de inspeção.")
            valor, crc = f.read(tamanho), f.read(4)
            if len(valor) != tamanho or crc != struct.pack(">I", zlib.crc32(tipo + valor)):
                raise ValueError("CRC inválido no PNG.")
            if tipo == b"IHDR":
                w, h, profundidade, cor, _, _, _ = struct.unpack(">IIBBBBB", valor)
                if not w or not h or w * 16 != h * 9 or (profundidade, cor) != (8, 2):
                    raise ValueError("A saída deve ser PNG RGB de 8 bits, vertical 9:16.")
                dims = [w, h]
            elif tipo == b"tEXt" and valor.startswith(b"prompt\0"):
                graph = json.loads(valor.split(b"\0", 1)[1])
            elif metadados is not None and tipo==b"tEXt" and valor.startswith(b"exempla_tentativa\0"):
                metadados["prompt_id"]=json.loads(valor.split(b"\0",1)[1])
            elif tipo == b"IEND":
                if not dims or tamanho or f.read(1):
                    raise ValueError("Estrutura final do PNG inválida.")
                return dims, graph


def _grafo_executado(registro):
    # O motor acrescenta is_changed por nó. Classe, id e todos os parâmetros permanecem vinculados.
    return {chave: (valor["class_type"], valor["inputs"]) for chave, valor in registro.items()}


def _portoes_abertos(dados, codigo, cena):
    path = dados / "intercambio_v1.sqlite3"
    if not path.is_file():
        return []
    etapas_visuais = {"APROVACAO_DIRECAO", "APROVACAO_ROTEIRO", "APROVACAO_DOSSIE",
                      "APROVACAO_VISUAL", "APROVACAO_AUDIOVISUAL"}
    bloqueios = []
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=4)
    try:
        for ident, corpo in db.execute("SELECT id,corpo FROM demanda WHERE estado NOT IN ('APLICADA','SUPERADA','ARQUIVADA')"):
            doc = json.loads(corpo)
            if doc.get("episodio") != codigo or doc.get("responsavel") != "RENATO":
                continue
            alvo = doc.get("cena")
            if (alvo and str(alvo).zfill(2) == cena) or (not alvo and doc.get("etapa") in etapas_visuais):
                bloqueios.append({"id": ident, "etapa": doc.get("etapa"), "cena": alvo})
    except sqlite3.Error as erro:
        raise ValueError("Consultar os checkpoints vigentes da caixa: " + str(erro)) from erro
    finally:
        db.close()
    return bloqueios


def _saidas_retomada(raiz, codigo, cena, planos, imagens_do_episodio):
    prefixo = f"{codigo}_CENA{cena}_"
    pastas = [raiz / "99_Work/01_Controle/Estudio/ComfyUI/output"]
    for h in _historicos(raiz):
        runtime = h / "00_Runtime_Visual"
        pastas.extend([runtime / "output", *runtime.glob("*/output")])
    fisicos = {p.name.split("_")[2] for p in imagens_do_episodio}
    grupos = {}
    for pl in planos:
        grupos.setdefault(pl["tentativa"], []).append(pl)
    salvas = []
    for pasta in pastas:
        # Nos lotes históricos o prefixo incluía uma pasta RETOMADAxxx_EPyyy.
        caminhos = {*pasta.glob(prefixo + "*.png"), *pasta.glob("*/" + prefixo + "*.png")}
        for pl in planos:
            workflow = (raiz / pl["origem"]["arquivo"]).with_name("WORKFLOW.json")
            if not workflow.is_file():
                continue
            graph = json.loads(_texto(workflow))
            for node in graph.values():
                saida = node.get("inputs", {}).get("filename_prefix")
                if not isinstance(saida, str):
                    continue
                candidate = (pasta / saida).resolve()
                if not candidate.is_relative_to(pasta.resolve()) or not candidate.name.startswith(prefixo):
                    continue
                caminhos.update(candidate.parent.glob(candidate.name + "_*.png"))
        for arquivo in sorted(caminhos):
            match = re.match(re.escape(prefixo) + r"(T[0-9]{2,3})(?:_|\.|$)", arquivo.name)
            if not match or match[1] in fisicos:
                continue
            retorno = {**_arquivo(raiz, arquivo, pasta), "tentativa": match[1], "grafo_confere": False}
            try:
                dims, embedded = dados_png(arquivo)
                retorno["dimensoes"] = dims
                for pl in grupos.get(match[1], []):
                    workflow = (raiz / pl["origem"]["arquivo"]).with_name("WORKFLOW.json")
                    if not workflow.is_file() or not isinstance(embedded, dict):
                        continue
                    registro = json.loads(_texto(workflow))
                    if _grafo_executado(embedded) != _grafo_executado(registro):
                        continue
                    ref = pl["referencia"]
                    imagens = [n["inputs"]["image"] for n in registro.values()
                               if n.get("class_type") == "LoadImage" and isinstance(n.get("inputs", {}).get("image"), str)]
                    anexos = []
                    for nome in imagens:
                        base = pasta.parent / "input"
                        caminho = (base / nome).resolve()
                        if caminho.is_relative_to(base.resolve()) and caminho.is_file():
                            anexos.append(_arquivo(raiz, caminho, base))
                    retorno.update(grafo_confere=True, workflow=_arquivo(raiz, workflow),
                                   recibo=pl["recibo"], entradas=anexos,
                                   referencia_confere=bool(ref and ref["confere"] and
                                                           any(x["sha256"] == ref["sha256"] for x in anexos)))
                    break
            except (OSError, ValueError, KeyError, TypeError) as erro:
                retorno["erro_verificacao"] = str(erro)
            salvas.append(retorno)
    return salvas


def dossie_retomada(codigo, cena, raiz=None):
    """Insumos e impedimentos de uma NOVA tentativa; não cria plano nem reserva recursos.

    Pode planejar informa sobre a linha examinada e a ordem atual. O executor deve repetir
    a conferência de autorização, recursos, revisões e envios sob sua trava antes de gerar.
    Uma saída de motor existente segue para conciliação mesmo com a execução pausada.
    """
    raiz = Path(raiz or Path(__file__).resolve().parents[2]).resolve()
    numero = str(cena).zfill(2)
    material = recuperar_materiais(raiz, codigo, numero)
    alvo = material["cenas"][0]
    linha = alvo["linha"]
    ep = _um(raiz / "01_Episódios em Produção", codigo + "_*").resolve()
    ctrl, visual = ep / "99_Work/01_Controle", ep / "99_Work/02_Visual"
    prefixo = f"{codigo}_CENA{numero}_"
    arquivos = sorted(p for pasta in ("Brutas", "Candidatas") for p in (visual / pasta).glob(prefixo + "*.png"))
    planos = alvo["planos"]
    recibos = [p["recibo"] for p in planos if p["situacao"] == "CONCILIAR_ENVIO"]
    saidas = _saidas_retomada(raiz, codigo, numero, planos, arquivos)
    dados = raiz / "99_Work/01_Controle/Estudio"
    execucao = dados / "execucao_audiovisual.json"
    if execucao.is_file():
        passo = json.loads(_texto(execucao))
        if (passo.get("episodio") == codigo and str(passo.get("cena")).zfill(2) == numero
                and passo.get("estado") != "PERSISTIDA"):
            recibos.append({**_arquivo(raiz, execucao), "id_motor": passo.get("prompt_id"),
                            "estado": passo.get("estado"), "alcance": "CENA"})
    # Uma bruta persistida pode preceder a atualização do manifesto/recibo durante uma interrupção.
    inscriptas = {registro["arquivo"] for registro in alvo["arquivos_da_linha"].values()}
    ids_linha = [int(x) for x in re.findall(r"T([0-9]{2,3})", linha["estado"])]
    for key in ("arquivo_candidato", "arquivo_bruto"):
        if linha.get(key):
            ids_linha.extend(int(x) for x in re.findall(r"_T([0-9]{2,3})_", Path(linha[key]).name))
    maximo = max(ids_linha, default=0)
    for p in arquivos:
        tentativa = re.match(re.escape(prefixo) + r"T([0-9]{2,3})_", p.name)
        if tentativa and int(tentativa[1]) > maximo and p.relative_to(raiz).as_posix() not in inscriptas:
            saidas.append({**_arquivo(raiz, p, ep), "tentativa": f"T{tentativa[1]}",
                           "origem": "EPISODIO", "motivo": "ARQUIVO_POSTERIOR_A_LINHA"})
    impedimentos = []
    if saidas:
        impedimentos.append("CONCILIAR_SAIDA_EXISTENTE")
    if recibos:
        impedimentos.append("CONCILIAR_ENVIO")
    if not material["incluido_na_ordem"]:
        impedimentos.append("FORA_DA_ORDEM")
    elif material["ordem_vigente"].get("ate") not in {"CENAS_GERADAS","APROVACAO_AUDIOVISUAL","PREVIA","PACOTE_FINAL","EMPACOTAMENTO","ENTREGA"}:
        impedimentos.append("GERACAO_FORA_DO_LIMITE_DA_ORDEM")
    if linha.get("arquivo_candidato") or linha.get("master"):
        impedimentos.append("CENA_JA_POSSUI_CANDIDATA_OU_MASTER")
    if linha["auditoria"] == "AGUARDA_AUDITORIA_INTERNA":
        impedimentos.append("AVALIAR_BRUTA_EXISTENTE")
    if any(x["manifesto_confere"] and x["prancha_confere"] for x in material["revisoes_historicas"]):
        impedimentos.append("SEQUENCIA_JA_APRESENTADA_OU_EM_REVISAO")
    gates = {}
    for g in material["aprovacoes_registradas"]:
        gates[g.get("gate")] = g.get("resultado")
    if gates.get("SCRIPT_APPROVAL") != "APROVADO":
        impedimentos.append("APROVACAO_DO_ROTEIRO_PENDENTE")
    else:
        canonico = json.loads(_texto(dados / "estudio_exempla_estado.json"))["episodios"][codigo]
        textos = [a for a in canonico.get("artefatos", []) if a.get("tipo") == "ROTEIRO_APROVADO"
                  and a.get("status") == "APROVADO" and a.get("checksum")]
        if not textos:
            impedimentos.append("ROTEIRO_SEM_ASSINATURA")
        else:
            esperado = textos[-1]
            txt = (raiz / esperado["caminho_relativo"]).resolve()
            if not txt.is_relative_to(ep) or not txt.is_file() or _arquivo(raiz, txt, ep)["sha256"] != esperado["checksum"]:
                impedimentos.append("ROTEIRO_DIVERGENTE")
    if gates.get("AUDIOVISUAL_APPROVAL") == "APROVADO":
        impedimentos.append("APROVACAO_AUDIOVISUAL_JA_REGISTRADA")
    if material["estado_canonico"] in {"PUBLICADO","FINALIZADO","PACOTE_FINAL_ENTREGUE","CANCELADO","ARQUIVADO"}:
        impedimentos.append("EPISODIO_ENCERRADO")
    estados_humanos = {"AGUARDA_DECISAO_HUMANA", "AGUARDA_APROVACAO_HUMANA", "AGUARDANDO_OPERADOR",
                       "AGUARDA_APROVACAO_AUDIOVISUAL", "AGUARDA_USUARIO", "BLOQUEADA_PELO_OPERADOR"}
    portoes = _portoes_abertos(dados, codigo, numero)
    if portoes or linha["estado"] in estados_humanos or linha["auditoria"] in estados_humanos or any(
            t.get("status") in estados_humanos and t.get("episodio") == codigo and
            (not t.get("cena") or str(t["cena"]).zfill(2) == numero) for t in material["tarefas_vinculadas"]):
        impedimentos.append("DECISAO_ESPECIFICA_REGISTRADA")
    if material["pausado_global"] or material["pausado"]:
        impedimentos.append("PAUSA_DO_OPERADOR")
    refs = {p["referencia"]["sha256"]: p["referencia"] for p in planos if p["referencia"] and p["referencia"]["confere"]}
    acervo = [r for r in refs.values() if r.get("escopo") == "ACERVO_HISTORICO"]
    elegiveis = [r for r in refs.values() if r.get("escopo") != "ACERVO_HISTORICO"]
    vizinhas = []
    anterior_seguinte = {int(numero) - 1, int(numero) + 1}
    with (ctrl / (codigo + "_MANIFESTO-DE-CENAS.csv")).open(encoding="utf-8-sig", newline="") as arquivo:
        for viz in csv.DictReader(arquivo, delimiter=";"):
            if int(viz["cena"]) in anterior_seguinte and viz.get("arquivo_candidato"):
                p = _arquivo(raiz, ctrl / viz["arquivo_candidato"], ep)
                vizinhas.append({**p, "cena": viz["cena"]})
    if not material["direcao_do_episodio"] or not alvo["prompts_documentados"]:
        impedimentos.append("DIRECAO_DOCUMENTAL_INCOMPLETA")
    if material["manifesto"]["sha256"] != _arquivo(raiz, ctrl/(codigo+"_MANIFESTO-DE-CENAS.csv"), ep)["sha256"]:
        impedimentos.append("MANIFESTO_ALTERADO_DURANTE_CONFERENCIA")
    return {"episodio": codigo, "cena": numero, "pode_planejar": not impedimentos,
            "impedimento": impedimentos[0] if impedimentos else None, "impedimentos": impedimentos,
            "referencias_elegiveis": elegiveis, "referencias_historicas_externas_ao_episodio": acervo,
            "candidatas_vizinhas_para_conferencia": vizinhas,
            "recibos_a_conciliar": recibos, "saidas_a_conciliar": saidas, "portoes_vinculados": portoes,
            "material": material}



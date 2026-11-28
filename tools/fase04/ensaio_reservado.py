"""Testa uma distribuição nos convidados descartáveis e publica medidas da fixture."""
from datetime import datetime, timezone
import base64
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
import tempfile
from urllib import error, parse, request
from zipfile import ZipFile

SCRIPTS = Path(__file__).resolve().parent
CASOS = {
    "identidades": ("validar_identidades_windows.ps1", "prova-identidades.json"),
    "hipervisor": ("sondar_vm_windows.ps1", "prova-sonda-vm.json"),
    "volume": ("validar_desligamento_windows.ps1", "prova-desligamento.json"),
    "sistema": ("validar_desligamento_windows.ps1", "prova-desligamento-sistema.json"),
}

class FalhaEnsaio(Exception):
    """Mensagem de código fixo permitida no log público."""

def exigir(condicao, codigo):
    if not condicao:
        raise FalhaEnsaio(codigo)

class DownloadDireto(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

def digest(valor):
    return isinstance(valor, str) and re.fullmatch(r"[0-9a-f]{64}", valor) is not None

def ler_json(arquivo):
    return json.loads(arquivo.read_text(encoding="utf-8-sig"))

def conferir_e_extrair(arquivo, destino, esperado, manifesto):
    sha = hashlib.sha256(arquivo.read_bytes()).hexdigest()
    exigir(sha == esperado, "zip-divergente")
    with ZipFile(arquivo) as pacote:
        mf = pacote.read("MANIFESTO_PROGRAMA.json")
        sha_mf = hashlib.sha256(mf).hexdigest()
        exigir(sha_mf == manifesto, "manifesto-divergente")
        arquivos = json.loads(mf)["arquivos"]
        nomes = pacote.namelist()
        exigir(set(nomes) == set(arquivos) | {"MANIFESTO_PROGRAMA.json"} and
               len(nomes) == len({n.casefold() for n in nomes}), "inventario-divergente")
        for nome in nomes:
            caminho = PureWindowsPath(nome)
            exigir(not caminho.anchor and ".." not in caminho.parts and ":" not in nome
                   and "\\" not in nome and not caminho.is_reserved(), "caminho-invalido")
        for nome, valor in arquivos.items():
            exigir(hashlib.sha256(pacote.read(nome)).hexdigest() == valor, "componente-divergente")
        destino.mkdir()
        pacote.extractall(destino)
    return sha, sha_mf

def distribuir(area):
    endereco = os.environ.pop("DISTRIBUICAO_TEMPORARIA")
    entrada = json.loads(base64.b64decode(os.environ.pop("CONFERENCIA_DISTRIBUICAO"), validate=True))
    exigir(all(digest(entrada[k]) for k in ("zip", "manifesto", "desafio")), "configuracao-invalida")
    exigir(entrada["workflow"] == os.environ["GITHUB_SHA"], "revisao-do-workflow-divergente")
    url = parse.urlsplit(endereco)
    exigir(url.scheme == "https" and url.netloc == "release-assets.githubusercontent.com" and
           not url.fragment and url.path.startswith("/github-production-release-asset/"),
           "origem-do-ativo-invalida")
    parametros = parse.parse_qs(url.query)
    expira = datetime.fromisoformat(parametros["se"][0].replace("Z", "+00:00"))
    exigir("sig" in parametros and expira > datetime.now(timezone.utc), "download-expirado")
    tamanho = entrada["bytes"]
    exigir(type(tamanho) is int and 0 < tamanho <= 256 * 1024 * 1024, "tamanho-invalido")
    with tempfile.TemporaryDirectory(dir=area) as pasta:
        arquivo = Path(pasta) / "pacote.zip"
        cliente = request.build_opener(DownloadDireto())
        try:
            with cliente.open(endereco, timeout=120) as resposta, arquivo.open("xb") as saida:
                exigir(resposta.status == 200 and int(resposta.headers.get("Content-Length", tamanho)) == tamanho,
                       "tamanho-do-download-divergente")
                shutil.copyfileobj(resposta, saida)
        except error.HTTPError as erro:
            raise FalhaEnsaio("download-http-" + str(int(erro.code))) from None
        exigir(arquivo.stat().st_size == tamanho, "download-incompleto")
        zip_sha, mf_sha = conferir_e_extrair(arquivo, area / "distribuicao", entrada["zip"], entrada["manifesto"])
    campos = ("windows-v1", entrada["desafio"], zip_sha, mf_sha,
              os.environ["GITHUB_SHA"], os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"])
    vinculo = hashlib.sha256("\n".join(campos).encode("ascii")).hexdigest()
    (area / "identidade-ensaio.json").write_text(json.dumps({"zip": zip_sha, "manifesto": mf_sha,
                                                             "vinculo": vinculo}), encoding="utf-8")
    return {"vinculo": vinculo, "inventario_integro": True}

def verificar_prova(caso, prova, identidade):
    if caso == "hipervisor":
        exigir(prova["convidado_criado"] is True and prova["convidado_ligado"] is True, "convidado-indisponivel")
        return {"convidado_criado": True, "convidado_ligado": True}
    exigir(prova["zip_sha256"] == identidade["zip"] and prova["manifesto_sha256"] == identidade["manifesto"],
           "outra-composicao")
    if caso == "identidades":
        campos = ("identidades_distintas", "credencial_do_primeiro_lida", "segundo_leu_arquivo_cifrado",
                  "segundo_recusou_credencial_do_primeiro", "segundo_reabriu_credencial_propria")
        exigir(all(prova[k] is True for k in campos) and prova["segredos_no_arquivo"] is False,
               "isolamento-nao-comprovado")
        return {**dict.fromkeys(campos, True), "segredos_no_arquivo": False}
    disco = {"sistema": "Camada gravável do Windows convidado", "volume": "NTFS do host descartável montado em C:\\Lab"}
    exigir(prova["resultado"] == "PASSOU" and prova["isolamento"] == "hyperv"
           and prova["volume_do_perfil"] == disco[caso], "disco-ou-isolamento-divergente")
    ciclos = prova["ciclos"]
    inicial, pausa, corte, final = [ciclos[k] for k in ("primeiro_boot", "reabertura_pausada", "corte_ativo", "reabertura_ativa")]
    tempos = [x["kernel_boot_unix"] for x in (inicial, pausa, corte, final)]
    exigir(all(type(t) in (float, int) for t in tempos) and tempos[1] > tempos[0] + 1
           and abs(tempos[1]-tempos[2]) < 1 and tempos[3] > tempos[2] + 1, "boots-divergentes")
    for campo in ("demanda", "versao", "ordem", "ordem_sha256", "prioridade"):
        exigir(inicial[campo] == pausa[campo] == corte[campo] == final[campo], "ordem-ou-demanda-divergente")
    exigir(inicial["pausado"] is True and pausa["pausado"] is True and corte["pausado"] is False
           and final["pausado"] is False and [v["revisao"] for v in (inicial, pausa, corte, final)] == [1, 1, 2, 2],
           "pausa-ou-revisao-divergente")
    exigir([v["efeitos"] for v in (inicial, pausa, corte, final)] == [0, 0, 1, 1]
           and all(v["estado"] == "RESPOSTA_AGUARDANDO_APLICACAO" for v in (inicial, pausa, corte))
           and final["estado"] == "APLICADA" and final["eventos_de_aplicacao"] == 1
           and final["efeitos_no_episodio_fora_da_ordem"] == 0 and digest(final["recibo_sha256"]), "conciliacao-divergente")
    return {"boots_distintos": 3, "efeitos_em_pausa": 0, "efeitos_antes_do_corte": 1,
            "efeitos_apos_reabertura": 1, "eventos_de_aplicacao": 1, "efeitos_fora_da_ordem": 0,
            "recibo_integro": True, "ordem_e_prioridade_preservadas": True}

def ensaiar(caso, area):
    identidade = ler_json(area / "identidade-ensaio.json")
    script, relatorio = CASOS[caso]
    cmd = ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(SCRIPTS / script)]
    if caso == "sistema":
        cmd.append("-DiscoDoSistema")
    ambiente = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "ACTIONS_"))}
    ambiente.update(GITHUB_ACTIONS="true", SHA_CANDIDATA=identidade["zip"])
    processo = subprocess.run(cmd, env=ambiente, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    exigir(processo.returncode == 0, "ensaio-windows-falhou")
    prova = verificar_prova(caso, ler_json(area / relatorio), identidade)
    return {"vinculo": identidade["vinculo"], **prova}

def main():
    exigir(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
           and os.environ.get("RUNNER_OS") == "Windows", "requer-windows-hospedado")
    area = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    caso = sys.argv[1]
    exigir(caso in CASOS or caso == "distribuir", "caso-desconhecido")
    dados = distribuir(area) if caso == "distribuir" else ensaiar(caso, area)
    print("PROVA_WINDOWS " + json.dumps({"ensaio": caso, **dados}, sort_keys=True))

if __name__ == "__main__":
    try:
        main()
    except FalhaEnsaio as erro:
        sys.exit(str(erro))
    except Exception as erro:
        # Mensagens e tracebacks de rede, instaladores e dados da distribuição ficam fora do log.
        sys.exit("Falha interna do ensaio (" + type(erro).__name__ + ").")

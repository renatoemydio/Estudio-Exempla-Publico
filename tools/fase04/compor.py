"""Constrói a distribuição Windows a partir de fontes rastreados e ferramentas locais."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

REPO = Path(__file__).resolve().parents[2]
RC = REPO / "Exempla_Dev/Estudio_Exempla_1.0_20261126"
LINHA = Path("99_Teste_Estudio/Estudio_Exempla_v0.54")
V21 = REPO / "Exempla_Dev/Integracao_Motor_Visual_v1_20261106/Estudio_Exempla_v2.1_RC_FLUX2"
MODULOS = ("pipeline_contract", "pipeline_media", "pipeline_runtime", "montagem_v21", "shotcut_mlt_v21", "visual_semantica_flux2")
VERSOES = ("0.30", "0.40", "0.50")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def gravar(path, obj):
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode())


def rastreados(dir):
    saida = subprocess.check_output(["git", "ls-files", "-z", "--", "."], cwd=dir)
    return [Path(f) for f in saida.decode().split("\0") if f]


def copiar(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)


def arquivos(pasta):
    return {p.relative_to(pasta).as_posix(): sha(p) for p in sorted(pasta.rglob("*")) if p.is_file()}


def compor(saida, go, pwsh):
    saida.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="exempla-build-") as tmp:
        base = Path(tmp)
        pacote = base / "pacote"
        app = pacote / "Candidata" / LINHA
        for orig, dest in [(RC / "Candidata" / LINHA, app),
                           (RC / "Ponte/Fonte", pacote / "Ponte/Fonte"),
                           (REPO / "plugins/operacao", pacote / "plugins/operacao")]:
            for rel in rastreados(orig):
                if rel.parts[0] != "testes" and not rel.name.startswith("test_"):
                    copiar(orig / rel, dest / rel)
        for modulo in MODULOS:
            copiar(V21 / (modulo + ".py"), app / "motor_v21" / (modulo + ".py"))
        for nome in ("instalacao.py", "instalacao_perfil.py", "importacao_057.py", "Evidencias/Condicoes_de_implantacao.json"):
            copiar(RC / nome, pacote / nome)
        for fonte in ("Abrir_Estudio_Exempla.cmd", "perfil.exemplo.json"):
            origem = RC / fonte
            if origem.is_file():
                copiar(origem, pacote / fonte)
        env = {**os.environ, "GOENV":"off", "GOWORK":"off", "GOTOOLCHAIN":"local", "GOOS":"windows",
               "GOARCH":"amd64", "GOAMD64":"v1", "CGO_ENABLED":"0", "GOPROXY":"off", "GOCACHE":str(base/"cache")}
        versao_go = subprocess.check_output([go, "version"], env=env, text=True).strip()
        if " go1.23.2 " not in versao_go:
            raise ValueError("A cadeia de referência exige Go 1.23.2")
        legado = json.loads((RC / "MANIFESTO_PROGRAMA.json").read_bytes())
        nucleos = json.loads(Path(__file__).with_name("nucleos_publicos.json").read_bytes())
        for versao in VERSOES:
            nome = f"Estudio_Exempla_Core_v{versao}.exe"
            src = REPO / "99_Teste_Estudio" / f"Estudio_Exempla_v{versao}" / "main.go"
            subprocess.run([go, "build", "-trimpath", "-ldflags=-s -w", "-o", app / nome, src], cwd=base, env=env, check=True)
            if sha(app / nome) != nucleos[nome]:
                raise ValueError(f"SHA-256 do núcleo {versao} difere da referência")
        for script in ("COMPILAR.ps1", "COMPILAR_PAINEL.ps1"):
            subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-File", app / script], cwd=app, check=True)
        fontes = [p.relative_to(REPO).as_posix() for p in [RC/"Candidata"/LINHA, RC/"Ponte", RC/"instalacao.py",RC/"instalacao_perfil.py",RC/"importacao_057.py",
                   RC/"perfil.exemplo.json",RC/"Abrir_Estudio_Exempla.cmd",RC/"Evidencias/Condicoes_de_implantacao.json", V21,
                   REPO/"plugins/operacao",REPO/"99_Teste_Estudio",Path(__file__).resolve(),Path(__file__).with_name("nucleos_publicos.json")]]
        commit = subprocess.check_output(["git","log","-1","--format=%H","--",*fontes],cwd=REPO,text=True).strip()
        toolchain = {"go":versao_go,"go_sha256":sha(Path(go)),"roslyn_sha256":sha(Path(pwsh).with_name("Microsoft.CodeAnalysis.CSharp.dll")),
                     "roslyn_base_sha256":sha(Path(pwsh).with_name("Microsoft.CodeAnalysis.dll"))}

        manifest = {"versao":"1.0", "situacao":"HOMOLOGACAO_R6_PUBLICA", "fonte_commit":commit, "toolchain":toolchain,
                    "contrato_ponte":{"operacao":1,"editorial":1},
                    "anterior":legado["anterior"], "candidata":arquivos(app),
                    "agente_ponte":{"anterior":legado["agente_ponte"]["anterior"],
                                   "candidata":arquivos(pacote / "Ponte/Fonte/agente")},
                    "arquivos":arquivos(pacote)}
        gravar(pacote / "MANIFESTO_PROGRAMA.json", manifest)
        alvo = saida / "Estudio-Exempla-1.0-candidata.zip"
        with ZipFile(alvo, "x") as z:
            for p in sorted(pacote.rglob("*")):
                if p.is_file():
                    info = ZipInfo(p.relative_to(pacote).as_posix(), (2000,1,1,0,0,0))
                    info.create_system = 0
                    info.external_attr = 0x20
                    z.writestr(info, p.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
        copiar(pacote / "MANIFESTO_PROGRAMA.json", saida / "MANIFESTO_PROGRAMA.json")
        print(sha(alvo), alvo)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("saida", type=Path, help="Diretório novo para ZIP e manifesto.")
    parser.add_argument("--go", default=os.environ.get("EXEMPLA_F03_GO") or shutil.which("go"))
    parser.add_argument("--pwsh", default=shutil.which("pwsh"))
    args = parser.parse_args()
    if not args.go or not args.pwsh:
        parser.error("Indique --go e --pwsh com os executáveis de desenvolvimento.")
    compor(args.saida.resolve(), args.go, args.pwsh)

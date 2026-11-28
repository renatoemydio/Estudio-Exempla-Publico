"""Separa a instalação canônica das cópias marcadas para validação."""
import json
import os
import sys
from pathlib import Path

VERSION = "1.0"
ROOT = Path(__file__).resolve().parents[2]
if (ROOT / ".instalacao/pendente.json").exists():
    raise RuntimeError("Troca interrompida. Execute instalacao.py recuperar --raiz com a raiz deste perfil.")
PERFIL_ARQUIVO = ROOT / "perfil_estudio.json"
PERFIL = json.loads(PERFIL_ARQUIVO.read_bytes()) if PERFIL_ARQUIVO.is_file() else {}
CANONICA = Path(PERFIL["raiz"]).resolve() if PERFIL.get("raiz") else None
ISOLADO = (ROOT / "ISOLATED_VALIDATION.json").is_file()
if not ISOLADO and ROOT != CANONICA:
    raise RuntimeError("Instalação fora da raiz canônica exige marcador de validação isolada.")

if ISOLADO:
    from isolamento_validacao import validar_area
else:
    def validar_area(path):
        resolved = Path(path).resolve()
        if not resolved.is_relative_to(ROOT):
            raise ValueError("Dados do Estúdio fora da raiz autorizada: " + str(resolved))
        return resolved

def diretorio_dados():
    opcao = None
    if Path(sys.argv[0]).stem in {"estudio_v052", "estudio_v053", "estudio_v054"} and "--data-dir" in sys.argv:
        i = sys.argv.index("--data-dir")
        if i + 1 >= len(sys.argv) or not sys.argv[i + 1].strip():
            raise ValueError("--data-dir exige um diretório.")
        opcao = sys.argv[i + 1]
    return validar_area(os.environ.get("ESTUDIO_EXEMPLA_DATA_DIR") or opcao or ROOT / PERFIL.get("dados", "99_Work/01_Controle/Estudio"))

DATA = diretorio_dados()
os.environ["ESTUDIO_EXEMPLA_DATA_DIR"] = str(DATA)
PASTA_DRIVE = ROOT / PERFIL.get("espelho", "Espelho_Simulado" if ISOLADO else "Espelho_ChatGPT")
MUTEX_GPU = r"Local\Exempla_Validacao_GPU_20261126" if ISOLADO else r"Local\Exempla_Estudio_GPU_Exclusive_v1"
METADATA_GPU = ROOT / "gpu_reservation_validacao.json" if ISOLADO else (
    Path(os.environ["LOCALAPPDATA"]) / "Exempla/EstudioExempla/gpu_reservation_v1.json")

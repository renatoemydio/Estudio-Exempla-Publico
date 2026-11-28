"""Perfil local de recursos usados pelos trabalhadores e pela montagem."""
import json
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = APP.parents[1]
ARQUIVO = ROOT / "perfil_estudio.json"


def perfil():
    return json.loads(ARQUIVO.read_bytes()) if ARQUIVO.is_file() else {}


def recurso(chave, padrao=None):
    valor = perfil().get("recursos",{}).get(chave, padrao)
    if not valor:
        raise ValueError("Recurso ausente no perfil: " + chave)
    return (ROOT / valor).resolve()

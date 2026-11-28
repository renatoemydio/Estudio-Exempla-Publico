"""Instala e verifica a candidata em um perfil explícito de homologação."""
import argparse
import json
import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("acao", choices=("verificar","instalar","retornar","recuperar","diagnosticar","importar-057","restaurar-dados"))
    parser.add_argument("--raiz", type=Path, required=True, help="Raiz exclusiva do perfil de homologação.")
    parser.add_argument("--python", type=Path, help="Python do perfil na primeira instalação.")
    parser.add_argument("--foto", help="Cópia anterior de estado, relativa à raiz do perfil.")
    parser.add_argument("--destino", help="Novo arquivo de estado conciliado, relativo à raiz do perfil.")
    args = parser.parse_args()
    if args.acao=="restaurar-dados":
        if not (args.raiz and args.foto and args.destino):
            parser.error("restaurar-dados requer --raiz, --foto e --destino")
        from instalacao_perfil import restaurar_dados
        print(json.dumps(restaurar_dados(args.raiz.absolute(),args.foto,args.destino),ensure_ascii=False))
        return
    if args.acao == "importar-057":
        from importacao_057 import importar
        print(json.dumps(importar(PASTA, args.raiz, args.python), ensure_ascii=False))
        return
    from instalacao_perfil import operar, diagnosticar
    if args.acao == "diagnosticar":
        print(json.dumps(diagnosticar(args.raiz.resolve()), ensure_ascii=False, indent=2))
        return
    print(json.dumps(operar(PASTA, args.raiz, args.acao, args.python), ensure_ascii=False))
    return

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(str(exc))

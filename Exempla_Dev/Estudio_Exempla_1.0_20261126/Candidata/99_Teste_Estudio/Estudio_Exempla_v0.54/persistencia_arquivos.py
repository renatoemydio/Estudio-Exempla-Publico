"""Publica um temporário já sincronizado no mesmo diretório do destino."""
import ctypes
import os
from pathlib import Path
import sys

if os.name == "nt":
    from ctypes import wintypes

    MOVER = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
    MOVER.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD)
    MOVER.restype = wintypes.BOOL
    MOVEFILE_REPLACE_EXISTING = 0x01
    MOVEFILE_WRITE_THROUGH = 0x08


def publicar_temporario(origem, destino, *, substituir):
    origem, destino = Path(origem), Path(destino)
    if origem.parent.resolve() != destino.parent.resolve():
        raise ValueError("O temporário precisa estar no diretório de destino.")
    if os.name == "nt":
        # A chamada direta ao Windows também passa pela política de isolamento do perfil.
        sys.audit("os.rename", str(origem), str(destino), -1, -1)
        flags = MOVEFILE_WRITE_THROUGH
        if substituir:
            flags |= MOVEFILE_REPLACE_EXISTING
        if not MOVER(str(origem), str(destino), flags):
            raise ctypes.WinError(ctypes.get_last_error())
        return
    if substituir:
        os.replace(origem, destino)
    else:
        os.link(origem, destino)
        origem.unlink()
    fd = os.open(destino.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

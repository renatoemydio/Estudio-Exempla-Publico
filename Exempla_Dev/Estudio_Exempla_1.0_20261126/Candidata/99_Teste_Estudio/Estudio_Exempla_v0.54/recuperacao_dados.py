"""Histórico de estados confirmados do núcleo e recuperação em destino novo."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

ESTADO = "estudio_exempla_estado.json"
DIARIO = "historico_nucleo_v1.sqlite3"


def ler_estado(raw):
    state = json.loads(raw)
    if not isinstance(state, dict) or not isinstance(state.get("episodios"), dict):
        raise ValueError("Estado do núcleo inválido. Recupere em uma cópia antes de gravar.")
    return state


def registrar(data):
    path = Path(data) / ESTADO
    try:
        raw = path.read_bytes()
        ler_estado(raw)
    except (FileNotFoundError, ValueError):
        if not path.exists() and not path.with_name(DIARIO).is_file():
            return
        restaurar_se_invalido(data)
        raw = path.read_bytes()
    signature = hashlib.sha256(raw).hexdigest()
    with closing(sqlite3.connect(path.with_name(DIARIO), timeout=12)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE IF NOT EXISTS versao(seq INTEGER PRIMARY KEY,sha TEXT,estado BLOB NOT NULL)")
        row = db.execute("SELECT sha FROM versao ORDER BY seq DESC LIMIT 1").fetchone()
        if not row or row[0] != signature:
            # Os núcleos históricos fecham o arquivo sem pedir persistência física ao Windows.
            with path.open("r+b") as arquivo:
                os.fsync(arquivo.fileno())
            db.execute("INSERT INTO versao(sha,estado) VALUES(?,?)", (signature,raw))


def ultima_versao(diario):
    with closing(sqlite3.connect(Path(diario).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("Diário de recuperação inválido.")
        row = db.execute("SELECT sha,estado FROM versao ORDER BY seq DESC LIMIT 1").fetchone()
    if not row or hashlib.sha256(row[1]).hexdigest() != row[0]:
        raise ValueError("Estado do diário sem integridade.")
    ler_estado(row[1])
    return row


def restaurar_se_invalido(data):
    from controle_operador import locked
    caminho = Path(data) / ESTADO
    with locked(data):
        try:
            anterior = caminho.read_bytes()
        except FileNotFoundError:
            anterior = None
        if anterior is not None:
            try:
                return ler_estado(anterior)
            except ValueError:
                pass
        diario = caminho.with_name(DIARIO)
        if not diario.is_file():
            if anterior is None:
                return {}
            raise ValueError("Estado canônico ilegível e diário de recuperação ausente.")
        assinatura, raw = ultima_versao(diario)
        if anterior is not None:
            hash_anterior = hashlib.sha256(anterior).hexdigest()
            copia = caminho.with_name("estado_ilegivel_"+hash_anterior+".bin")
            if not copia.exists():
                with copia.open("xb") as f:
                    f.write(anterior)
                    f.flush()
                    os.fsync(f.fileno())
            if hashlib.sha256(copia.read_bytes()).hexdigest() != hash_anterior:
                raise ValueError("A cópia do arquivo danificado diverge. Confira a custódia.")
        fd, tmp = tempfile.mkstemp(dir=caminho.parent, prefix="restauracao-nucleo-")
        try:
            with os.fdopen(fd,"wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,caminho)
        finally:
            Path(tmp).unlink(missing_ok=True)
        if hashlib.sha256(caminho.read_bytes()).hexdigest()!=assinatura:
            raise ValueError("A restauração do estado canônico diverge do diário.")
        return ler_estado(raw)


def recuperar(foto, diario, destino):
    """Um snapshot divergente exige conciliação. Ambas as entradas ficam intactas."""
    inicial = Path(foto).read_bytes()
    anterior = ler_estado(inicial)
    row = ultima_versao(diario)
    atual = ler_estado(row[1])
    for code, ep in anterior["episodios"].items():
        if code not in atual["episodios"]:
            raise ValueError("Episódio divergente da cópia. Origens preservadas.")
        for campo in ("aprovacoes","auditorias","artefatos"):
            hist = ep.get(campo) or []
            if (atual["episodios"][code].get(campo) or [])[:len(hist)] != hist:
                raise ValueError(f"Histórico divergente de {code}/{campo}. Origens preservadas.")
    destino = Path(destino)
    if destino.exists():
        raise FileExistsError(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=destino.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(row[1])
            f.flush()
            os.fsync(f.fileno())
        os.link(temp,destino)
    finally:
        Path(temp).unlink(missing_ok=True)
    return row[0]

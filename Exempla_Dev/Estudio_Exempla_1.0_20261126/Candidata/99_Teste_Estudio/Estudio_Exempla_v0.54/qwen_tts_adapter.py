"""Qwen-TTS Adapter v0.1: fixed Embedding + Streaming + Portuguese route.

Python 3.10 x64, standard library only. No network access at runtime.
ABI: qwen3_tts_c.h, commit 16bb5afcd06311031c72a8488f8d59660dc2fb46.
The supervisor launches exactly one native worker, never retries, and records
native stdout/stderr and the last call if the worker terminates abnormally.
"""
from __future__ import annotations

import argparse
from array import array
import ctypes as C
from datetime import datetime, timedelta, timezone
import faulthandler
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import time
import traceback
import wave

VERSION = "0.1"
ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "Saida"
from qwen_config import DEFAULTS
INSTALL = Path(DEFAULTS["instalacao"])
DLL_PATH = INSTALL / "qwen3_tts.dll"
DATA_DIR = Path(DEFAULTS["modelos_dir"]).parent
MODEL_DIR = DATA_DIR / "models"
MODEL_NAME = "qwen-talker-1.7b-base-Q8_0.gguf"
TOKENIZER = MODEL_DIR / "qwen-tokenizer-12hz-Q8_0.gguf"
EMBEDDING = Path(DEFAULTS["embedding"])
VOICE_NAME = DEFAULTS["voice"]
PROGRAMA = Path(__file__).resolve().parent
DIAGNOSTIC = ROOT.parent / "DIAGNOSTICO_QWEN_TTS.txt"
PREFERRED_PYTHON = Path(sys.executable)
HEADER_URL = (
    "https://raw.githubusercontent.com/Danmoreng/qwen3-tts.cpp/"
    "16bb5afcd06311031c72a8488f8d59660dc2fb46/src/qwen3_tts_c.h"
)
HEADER_SHA256 = "96a5b93e602820f96e159ce2618cea8a101150c64d1821541f42f5f9e7c28ef5"
DLL_SHA256 = "3dcb7ca697ff89302f580c8e6667750012ba9e5141808149c36502c0875ced0a"
EMBEDDING_SHA256 = os.environ.get("EXEMPLA_QWEN_EMBEDDING_SHA256", "").lower()
TEST_TEXT = (
    "Esta é uma validação integrada do Estúdio Exempla. A voz deve permanecer "
    "clara, natural e estável do começo ao fim."
)
DEFAULT_WAV = OUTPUT_DIR / "teste_qwen_embedding_streaming.wav"
DEFAULT_REPORT = ROOT / "TESTE_QWEN_ADAPTER.txt"
EVENT_PREFIX = "@@QWEN_ADAPTER_EVENT@@"
PROTECTED_ROOTS = (PROGRAMA, INSTALL, DATA_DIR)

I32 = C.c_int32
I64 = C.c_int64
F32 = C.c_float
CHAR_PTR = C.POINTER(C.c_char)
FLOAT_PTR = C.POINTER(F32)


class qwen3_tts_context_t(C.Structure):
    """Opaque C context: no fields are accessed or invented."""


CONTEXT_PTR = C.POINTER(qwen3_tts_context_t)


class qwen3_tts_params_t(C.Structure):
    _fields_ = [
        ("max_audio_tokens", I32),
        ("temperature", F32),
        ("top_p", F32),
        ("top_k", I32),
        ("n_threads", I32),
        ("print_progress", I32),
        ("print_timing", I32),
        ("repetition_penalty", F32),
        ("language_id", I32),
        ("instruction", C.c_char_p),
        ("speaker", C.c_char_p),
        ("vocoder_left_context_sec", F32),
    ]


class qwen3_tts_result_t(C.Structure):
    _fields_ = [
        ("audio", FLOAT_PTR),
        ("audio_len", I32),
        ("sample_rate", I32),
        ("success", I32),
        ("error_msg", CHAR_PTR),
        ("t_total_ms", I64),
    ]


class qwen3_tts_streaming_params_t(C.Structure):
    _fields_ = [
        ("generation", qwen3_tts_params_t),
        ("chunk_sec", F32),
        ("left_context_sec", F32),
        ("collect_audio", I32),
    ]


class qwen3_tts_model_capabilities_t(C.Structure):
    _fields_ = [
        ("loaded", I32),
        ("supports_voice_clone", I32),
        ("supports_named_speakers", I32),
        ("supports_instruction", I32),
        ("speaker_embedding_dim", I32),
        ("speaker_count", I32),
        ("model_kind", I32),
    ]


class qwen3_tts_audio_chunk_t(C.Structure):
    _fields_ = [
        ("samples", FLOAT_PTR),
        ("n_samples", I32),
        ("sample_rate", I32),
        ("start_sample", I64),
        ("end_sample", I64),
        ("start_frame", I32),
        ("end_frame", I32),
        ("start_text_byte", I32),
        ("end_text_byte", I32),
        ("text_alignment_kind", I32),
        ("confidence", F32),
    ]


# C calling convention; int32_t return, not bool. Strong reference retained
# throughout synthesis. Only scalar metadata is copied from callback chunks.
qwen3_tts_audio_chunk_callback = C.CFUNCTYPE(
    I32, C.POINTER(qwen3_tts_audio_chunk_t), C.c_void_p
)

SIGNATURES = {
    "qwen3_tts_init": (CONTEXT_PTR, []),
    "qwen3_tts_free": (None, [CONTEXT_PTR]),
    "qwen3_tts_set_backend_preference": (I32, [I32]),
    # Keep owned char* addresses so free_string receives the original pointer.
    "qwen3_tts_get_active_backend_name": (CHAR_PTR, []),
    "qwen3_tts_get_compiled_backend_mask": (I32, []),
    "qwen3_tts_load_models_with_name": (
        I32, [CONTEXT_PTR, C.c_char_p, C.c_char_p]
    ),
    "qwen3_tts_get_model_capabilities": (
        qwen3_tts_model_capabilities_t, [CONTEXT_PTR]
    ),
    "qwen3_tts_get_last_error": (CHAR_PTR, [CONTEXT_PTR]),
    "qwen3_tts_free_string": (None, [CHAR_PTR]),
    # Both structures below are passed/returned BY VALUE, per the header.
    "qwen3_tts_free_result": (None, [qwen3_tts_result_t]),
    "qwen3_tts_synthesize_with_speaker_embedding_streaming": (
        qwen3_tts_result_t,
        [
            CONTEXT_PTR, C.c_char_p, C.c_char_p,
            qwen3_tts_streaming_params_t,
            qwen3_tts_audio_chunk_callback, C.c_void_p,
        ],
    ),
}

STRUCTURES = (
    qwen3_tts_params_t, qwen3_tts_result_t, qwen3_tts_streaming_params_t,
    qwen3_tts_model_capabilities_t, qwen3_tts_audio_chunk_t,
)
# Natural MS x64 layout derived from the ordered fields in the pinned header.
EXPECTED_LAYOUTS = {
    "qwen3_tts_params_t": (64, 8, [0, 4, 8, 12, 16, 20, 24, 28, 32, 40, 48, 56]),
    "qwen3_tts_result_t": (40, 8, [0, 8, 12, 16, 24, 32]),
    "qwen3_tts_streaming_params_t": (80, 8, [0, 64, 68, 72]),
    "qwen3_tts_model_capabilities_t": (28, 4, [0, 4, 8, 12, 16, 20, 24]),
    "qwen3_tts_audio_chunk_t": (56, 8, [0, 8, 12, 16, 24, 32, 36, 40, 44, 48, 52]),
}
GENERATION_CONFIG = {
    "max_audio_tokens": 4096, "temperature": 0.9, "top_p": 1.0,
    "top_k": 50, "n_threads": 4, "print_progress": 0, "print_timing": 1,
    "repetition_penalty": 1.05, "language_id": 2071,
    "instruction": None, "speaker": None, "vocoder_left_context_sec": 2.0,
}
STREAMING_CONFIG = {
    "chunk_sec": 0.75, "left_context_sec": 2.0, "collect_audio": 1,
}


def timestamp():
    return datetime.now(timezone(timedelta(hours=-3))).isoformat(
        timespec="milliseconds"
    )


def emit(event, **values):
    print(EVENT_PREFIX + json.dumps(
        {"event": event, "at": timestamp(), **values}, ensure_ascii=False
    ), flush=True)


def phase(name):
    emit("phase", name=name)


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_abi():
    if os.name != "nt" or C.sizeof(C.c_void_p) != 8:
        raise RuntimeError("Este ABI exige Windows x64 e Python de 64 bits.")
    layouts = {}
    for cls in STRUCTURES:
        offsets = [getattr(cls, name).offset for name, _ in cls._fields_]
        actual = (C.sizeof(cls), C.alignment(cls), offsets)
        if actual != EXPECTED_LAYOUTS[cls.__name__]:
            raise RuntimeError("Layout ABI incompatível: %s: %r" % (cls.__name__, actual))
        layouts[cls.__name__] = {
            "bytes": actual[0], "alignment": actual[1],
            "offsets": dict(zip([x[0] for x in cls._fields_], offsets)),
        }
    return layouts


def bind_api(library):
    for name, (restype, argtypes) in SIGNATURES.items():
        fn = getattr(library, name)
        fn.argtypes = argtypes
        fn.restype = restype
    return library


def validate_wav(path, expected_rate=None, expected_samples=None):
    path = Path(path)
    with path.open("rb") as file:
        header = file.read(12)
    if len(header) != 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
        raise ValueError("Cabeçalho RIFF/WAVE inválido.")
    size = path.stat().st_size
    if struct.unpack("<I", header[4:8])[0] + 8 != size:
        raise ValueError("Tamanho RIFF não corresponde ao arquivo.")
    with wave.open(str(path), "rb") as wav:
        channels, width, rate, frames, compression, _ = wav.getparams()
        if channels != 1 or width != 2 or compression != "NONE":
            raise ValueError("O WAV não é PCM mono de 16 bits.")
        if rate <= 0 or frames <= 0:
            raise ValueError("WAV sem taxa/amostras válidas.")
        if expected_rate is not None and rate != expected_rate:
            raise ValueError("A sample_rate do motor não foi preservada.")
        if expected_samples is not None and frames != expected_samples:
            raise ValueError("Número de amostras do WAV diferente do motor.")
        payload_bytes = 0
        while True:
            block = wav.readframes(65536)
            if not block:
                break
            payload_bytes += len(block)
        if payload_bytes != frames * 2 or size != 44 + payload_bytes:
            raise ValueError("Dados PCM truncados ou tamanho inesperado.")
    return {
        "wav_valid": True, "sample_rate": rate, "samples": frames,
        "duration_seconds": frames / rate, "wav_bytes": size,
        "channels": channels, "bits_per_sample": width * 8,
        "wav_sha256": sha256_file(path),
    }


def write_final_audio(result, output):
    if result.success != 1 or not result.audio:
        raise ValueError("Resultado final sem áudio completo bem-sucedido.")
    count, rate = int(result.audio_len), int(result.sample_rate)
    if count <= 0 or rate <= 0:
        raise ValueError("Resultado final com tamanho/sample_rate inválidos.")
    pcm = array("h")
    peak = 0.0
    clipped = 0
    # One float -> one PCM16 sample. No resampling, normalization or trimming.
    # Native result remains alive until conversion and WAV validation finish.
    for index in range(count):
        sample = float(result.audio[index])
        if not math.isfinite(sample):
            raise ValueError("Amostra não finita no índice %d." % index)
        peak = max(peak, abs(sample))
        if sample < -1.0 or sample > 1.0:
            clipped += 1
        value = round(max(-1.0, min(1.0, sample)) * 32768.0)
        pcm.append(max(-32768, min(32767, value)))
    if pcm.itemsize != 2:
        raise RuntimeError("array('h') não usa dois bytes nesta plataforma.")
    if sys.byteorder != "little":
        pcm.byteswap()
    with Path(output).open("xb") as raw:
        with wave.open(raw, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(pcm.tobytes())
    return {
        **validate_wav(output, rate, count),
        "native_peak_abs": peak, "clipped_samples": clipped,
        "audio_source": "resultado final collect_audio=1",
        "resampling": False,
    }


def worker(text, output):
    faulthandler.enable(file=sys.stderr, all_threads=True)
    library = None
    directory_handle = None
    context = None
    result = None
    callback = None
    errors = []
    strings_freed = 0
    result_freed = False
    context_freed = False
    completed = False

    def owned_string(function_name, *args):
        nonlocal strings_freed
        phase(function_name)
        pointer = getattr(library, function_name)(*args)
        if not pointer:
            return ""
        try:
            return C.string_at(pointer).decode("utf-8", errors="replace")
        finally:
            phase("qwen3_tts_free_string: " + function_name)
            library.qwen3_tts_free_string(pointer)
            strings_freed += 1

    try:
        phase("validacao_previa_ao_carregamento")
        emit("abi", layouts=verify_abi())
        for path in (DLL_PATH, MODEL_DIR / MODEL_NAME, TOKENIZER, EMBEDDING):
            if not path.is_file():
                raise FileNotFoundError(str(path))
        if sha256_file(DLL_PATH) != DLL_SHA256:
            raise RuntimeError("SHA-256 da DLL diverge do diagnóstico.")
        if sha256_file(EMBEDDING) != EMBEDDING_SHA256:
            raise RuntimeError("SHA-256 do embedding diverge do diagnóstico.")
        embedding_values = json.loads(EMBEDDING.read_text(encoding="utf-8"))
        if not isinstance(embedding_values, list) or len(embedding_values) != 2048:
            raise ValueError("Embedding não tem exatamente 2048 valores.")
        if not all(
            isinstance(x, (int, float)) and not isinstance(x, bool)
            and math.isfinite(x) for x in embedding_values
        ):
            raise ValueError("Embedding contém valores inválidos.")

        phase("os.add_dll_directory")
        directory_handle = os.add_dll_directory(str(INSTALL))
        phase("ctypes.CDLL: " + str(DLL_PATH))
        library = C.CDLL(str(DLL_PATH))
        emit("state", dll_loaded=True)
        bind_api(library)

        phase("qwen3_tts_set_backend_preference(AUTO=0)")
        selected = library.qwen3_tts_set_backend_preference(0)
        emit("state", backend_preference="AUTO", backend_preference_return=int(selected))
        if selected != 1:
            raise RuntimeError("qwen3_tts_set_backend_preference(AUTO) retornou %d." % selected)

        phase("qwen3_tts_init")
        context = library.qwen3_tts_init()
        if not context:
            raise RuntimeError("qwen3_tts_init retornou NULL.")
        phase("qwen3_tts_get_compiled_backend_mask")
        emit("state", compiled_backend_mask=int(
            library.qwen3_tts_get_compiled_backend_mask()
        ))
        phase("qwen3_tts_load_models_with_name: " + MODEL_NAME)
        loaded = library.qwen3_tts_load_models_with_name(
            context, str(MODEL_DIR).encode("utf-8"), MODEL_NAME.encode("utf-8")
        )
        emit("state", model_loaded=(loaded == 1), model_load_return=int(loaded))
        emit("state", active_backend=owned_string("qwen3_tts_get_active_backend_name"))
        phase("qwen3_tts_get_model_capabilities")
        caps = library.qwen3_tts_get_model_capabilities(context)
        capabilities = {name: int(getattr(caps, name)) for name, _ in caps._fields_}
        emit("state", capabilities=capabilities)
        if loaded != 1:
            raise RuntimeError("Falha no carregamento: " + owned_string(
                "qwen3_tts_get_last_error", context
            ))
        if (
            caps.loaded != 1 or caps.model_kind != 1
            or caps.supports_voice_clone != 1 or caps.speaker_embedding_dim != 2048
        ):
            raise RuntimeError("Capacidades não correspondem ao Base/embedding 2048.")

        chunks = {"count": 0, "samples": 0, "rates": set(), "errors": []}

        def on_chunk(chunk_pointer, user_data):
            # Never retain the pointer or samples buffer outside this callback.
            # collect_audio=1 supplies the complete final audio separately.
            try:
                if not chunk_pointer:
                    raise ValueError("Callback recebeu ponteiro NULL.")
                chunk = chunk_pointer.contents
                chunks["count"] += 1
                chunks["samples"] += int(chunk.n_samples)
                chunks["rates"].add(int(chunk.sample_rate))
                if chunk.n_samples < 0 or chunk.sample_rate <= 0:
                    raise ValueError("Metadados inválidos no callback.")
                if chunks["count"] == 1:
                    emit("first_chunk", samples=int(chunk.n_samples),
                         sample_rate=int(chunk.sample_rate))
            except BaseException:
                chunks["errors"].append(traceback.format_exc())
            return 1  # int32_t: always continue the requested synthesis.

        callback = qwen3_tts_audio_chunk_callback(on_chunk)
        parameters = qwen3_tts_streaming_params_t(
            generation=qwen3_tts_params_t(**GENERATION_CONFIG),
            **STREAMING_CONFIG,
        )
        emit("configuration", generation=GENERATION_CONFIG, streaming=STREAMING_CONFIG)
        emit("state", synthesis_calls=1)
        phase("qwen3_tts_synthesize_with_speaker_embedding_streaming")
        started = time.perf_counter()
        result = library.qwen3_tts_synthesize_with_speaker_embedding_streaming(
            context, text.encode("utf-8"), str(EMBEDDING).encode("utf-8"),
            parameters, callback, None,
        )
        elapsed = time.perf_counter() - started
        native_error = (
            C.string_at(result.error_msg).decode("utf-8", errors="replace")
            if result.error_msg else ""
        )
        emit("state", synthesis_success=int(result.success),
             sample_rate=int(result.sample_rate), samples=int(result.audio_len),
             engine_total_ms=int(result.t_total_ms), synthesis_wall_seconds=elapsed,
             native_error=native_error, callback_count=chunks["count"],
             callback_samples=chunks["samples"], callback_rates=sorted(chunks["rates"]),
             callback_errors=chunks["errors"])
        if result.success != 1:
            detail = native_error or owned_string("qwen3_tts_get_last_error", context)
            raise RuntimeError("Síntese retornou success=%d: %s" % (result.success, detail))
        if chunks["errors"]:
            raise RuntimeError("Erro no callback: " + "\n".join(chunks["errors"]))
        phase("gravar_e_validar_WAV_PCM16")
        emit("state", **write_final_audio(result, output))
        completed = True
    except BaseException:
        error = traceback.format_exc()
        errors.append(error)
        emit("error", kind="python_or_ctypes", detail=error)
    finally:
        # error_msg belongs to result: free_result releases BOTH allocations.
        # Do not free this same pointer separately with free_string.
        if result is not None and library is not None:
            try:
                phase("qwen3_tts_free_result")
                library.qwen3_tts_free_result(result)
                result_freed = True
            except BaseException:
                errors.append(traceback.format_exc())
                emit("error", kind="cleanup_result", detail=errors[-1])
        if context and library is not None:
            try:
                phase("qwen3_tts_free")
                library.qwen3_tts_free(context)
                context_freed = True
            except BaseException:
                errors.append(traceback.format_exc())
                emit("error", kind="cleanup_context", detail=errors[-1])
        if directory_handle is not None:
            try:
                directory_handle.close()
            except BaseException:
                errors.append(traceback.format_exc())
                emit("error", kind="cleanup_dll_directory", detail=errors[-1])
        emit("state", result_freed=result_freed, context_freed=context_freed,
             strings_freed=strings_freed)
    ok = completed and not errors and result_freed and context_freed
    emit("worker_done", ok=ok)
    return 0 if ok else 1


def protected_snapshot(root):
    """Read-only content + last-write inventory; never uses access timestamps."""
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError("Diretório protegido ausente: " + str(root))
    entries = {}
    total_bytes = 0
    for current, directories, filenames in os.walk(root, followlinks=False):
        directories.sort()
        filenames.sort()
        for name in list(directories):
            path = Path(current) / name
            rel = str(path.relative_to(root))
            if path.is_symlink():
                entries[rel] = ("link", os.readlink(path))
                directories.remove(name)
            else:
                entries[rel] = ("directory",)
        for name in filenames:
            path = Path(current) / name
            rel = str(path.relative_to(root))
            if path.is_symlink():
                entries[rel] = ("link", os.readlink(path))
                continue
            before = path.stat()
            checksum = sha256_file(path)
            after = path.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise RuntimeError("Arquivo mudou durante a leitura: " + str(path))
            entries[rel] = ("file", after.st_size, after.st_mtime_ns, checksum)
            total_bytes += after.st_size
    canonical = json.dumps(entries, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return {
        "entries": entries, "files": sum(v[0] == "file" for v in entries.values()),
        "bytes": total_bytes, "inventory_sha256": hashlib.sha256(canonical).hexdigest(),
    }


def snapshot_summary(snapshot):
    return {key: value for key, value in snapshot.items() if key != "entries"}


def validate_output_paths(output, report):
    output, report = Path(output).resolve(), Path(report).resolve()
    output.relative_to(OUTPUT_DIR.resolve())
    report.relative_to(ROOT)
    if output.suffix.lower() != ".wav" or report.suffix.lower() != ".txt":
        raise ValueError("Saídas devem ser .wav e .txt, dentro da pasta do adaptador.")
    if output.exists() or report.exists():
        raise FileExistsError("Saída/relatório já existe; nenhuma síntese será repetida.")
    if not output.parent.is_dir() or not report.parent.is_dir():
        raise FileNotFoundError("As pastas de saída precisam existir.")
    return output, report


def supervise(text, output, report):
    output, report = validate_output_paths(output, report)
    metrics = {
        "dll_loaded": False, "active_backend": "NAO_CONSULTADO",
        "model_loaded": False, "capabilities": None, "synthesis_calls": 0,
        "synthesis_success": None, "sample_rate": None, "samples": None,
        "duration_seconds": None, "engine_total_ms": None, "wav_bytes": None,
        "wav_valid": False, "result_freed": False, "context_freed": False,
        "strings_freed": 0,
    }
    baseline = {}
    issues = []
    last_phase = "preparacao"
    worker_ok = False
    return_code = None
    protected_unchanged = False
    process = None
    started = time.perf_counter()

    with report.open("x", encoding="utf-8", newline="\n", buffering=1) as log:
        def record(key, value):
            line = key + " = " + json.dumps(value, ensure_ascii=False, sort_keys=True)
            log.write(line + "\n")
            log.flush()

        log.write("TESTE QWEN TTS ADAPTER v0.1\n")
        record("INICIO", timestamp())
        record("FUSO", "America/Sao_Paulo")
        record("PYTHON", {"path": sys.executable, "version": sys.version})
        record("DIAGNOSTICO_BASE", str(DIAGNOSTIC))
        record("ABI_FONTE", HEADER_URL)
        record("ABI_FONTE_SHA256", HEADER_SHA256)
        record("ADAPTADOR_SHA256", sha256_file(__file__))
        record("CAMINHOS", {
            "dll": str(DLL_PATH), "model_dir": str(MODEL_DIR),
            "model_name": MODEL_NAME, "tokenizer": str(TOKENIZER),
            "embedding": str(EMBEDDING), "voice_name": VOICE_NAME,
            "wav": str(output), "report": str(report),
        })
        record("TEXTO", text)
        record("GERACAO", GENERATION_CONFIG)
        record("STREAMING", STREAMING_CONFIG)
        record("BACKEND_SOLICITADO", "AUTO")
        record("REGRAS", [
            "Uma única chamada de síntese, sem retries.",
            "Nenhuma instalação, ICL, CustomVoice ou reextração de voz.",
            "Sem alteração do PATH, dos modelos, do preset ou da v0.51.",
            "Buffers de callback não são retidos; usar áudio completo do resultado.",
            "Somente conversão float para PCM16; sem resampling.",
        ])
        try:
            record("ABI_LAYOUTS", verify_abi())
            if not text.strip():
                raise ValueError("Texto vazio.")
            if not PREFERRED_PYTHON.is_file():
                raise FileNotFoundError(str(PREFERRED_PYTHON))
            if Path(sys.executable).resolve() != PREFERRED_PYTHON.resolve():
                raise RuntimeError("Execute este adaptador com o Python 3.10 indicado.")
            for root in PROTECTED_ROOTS:
                print("Leitura de preservação antes do teste: " + str(root), flush=True)
                baseline[str(root)] = protected_snapshot(root)
                record("PRESERVACAO_ANTES " + str(root), snapshot_summary(baseline[str(root)]))

            child_env = os.environ.copy()
            child_env["PYTHONUTF8"] = "1"
            child_env["PYTHONDONTWRITEBYTECODE"] = "1"
            # Process-only: avoid creating a CUDA disk cache during this test.
            child_env["CUDA_CACHE_DISABLE"] = "1"
            record("AMBIENTE_FILHO", {
                "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
                "CUDA_CACHE_DISABLE": "1", "PATH": "inalterado",
            })
            command = [
                str(PREFERRED_PYTHON), "-B", "-u", str(Path(__file__).resolve()),
                "--worker", "--text", text, "--output", str(output),
            ]
            record("COMANDO_WORKER", command)
            log.write("\nREGISTRO DO PROCESSO NATIVO\n")
            process = subprocess.Popen(
                command, cwd=str(ROOT), env=child_env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            for raw_line in process.stdout:
                position = raw_line.find(EVENT_PREFIX)
                if position < 0:
                    log.write("[NATIVO] " + raw_line)
                    log.flush()
                    continue
                if position:
                    log.write("[NATIVO] " + raw_line[:position] + "\n")
                encoded = raw_line[position + len(EVENT_PREFIX):].strip()
                try:
                    event = json.loads(encoded)
                except json.JSONDecodeError:
                    log.write("[WORKER_NAO_PARSEADO] " + raw_line + "\n")
                    continue
                record("EVENTO", event)
                kind = event.get("event")
                if kind == "phase":
                    last_phase = event["name"]
                    print("Etapa: " + last_phase, flush=True)
                elif kind == "state":
                    metrics.update({k: v for k, v in event.items() if k not in ("event", "at")})
                elif kind == "error":
                    issues.append(event["detail"])
                elif kind == "worker_done":
                    worker_ok = event["ok"] is True
                elif kind == "first_chunk":
                    print("Primeiro bloco de streaming recebido.", flush=True)
            process.stdout.close()
            return_code = process.wait()
            record("WORKER_EXIT_CODE", return_code)
            record("WORKER_EXIT_CODE_HEX", "0x%08X" % (return_code & 0xFFFFFFFF))
            if return_code != 0 or not worker_ok:
                issues.append(
                    "Worker não concluiu com sucesso. Código=%r; última etapa=%s."
                    % (return_code, last_phase)
                )
                if not worker_ok and not any("Traceback" in item for item in issues):
                    record("PONTO_PROVAVEL_DE_CRASH_NATIVO", last_phase)
                    record("OBSERVACAO_CRASH", (
                        "Não haverá nova tentativa. Se o processo foi encerrado pelo "
                        "sistema, finally não pode executar; o Windows recolhe seus recursos."
                    ))
            if return_code == 0 and worker_ok:
                record("VALIDACAO_INDEPENDENTE_WAV", validate_wav(
                    output, metrics["sample_rate"], metrics["samples"]
                ))
        except BaseException:
            issues.append(traceback.format_exc())
            record("ERRO_SUPERVISOR", issues[-1])
            if process is not None and process.poll() is None:
                # Only our child is stopped, never a pre-existing Studio process.
                process.terminate()
                return_code = process.wait()
                record("WORKER_INTERROMPIDO", return_code)
        finally:
            comparisons = []
            for root in PROTECTED_ROOTS:
                key = str(root)
                if key not in baseline:
                    comparisons.append(False)
                    continue
                try:
                    print("Leitura de preservação após o teste: " + key, flush=True)
                    after = protected_snapshot(root)
                    before = baseline[key]
                    unchanged = after["entries"] == before["entries"]
                    comparisons.append(unchanged)
                    changed = sorted(
                        name for name in set(before["entries"]) | set(after["entries"])
                        if before["entries"].get(name) != after["entries"].get(name)
                    )
                    record("PRESERVACAO_DEPOIS " + key, {
                        **snapshot_summary(after), "unchanged": unchanged,
                        "changed_paths": changed,
                    })
                    if not unchanged:
                        issues.append("Alteração detectada em diretório protegido: " + key)
                except BaseException:
                    comparisons.append(False)
                    issues.append(traceback.format_exc())
                    record("ERRO_VERIFICACAO_PRESERVACAO", issues[-1])
            protected_unchanged = len(comparisons) == 3 and all(comparisons)

        approved = (
            return_code == 0 and worker_ok and not issues
            and metrics["dll_loaded"] is True and metrics["model_loaded"] is True
            and metrics["synthesis_success"] == 1 and metrics["wav_valid"] is True
            and metrics["synthesis_calls"] == 1 and metrics["result_freed"] is True
            and metrics["context_freed"] is True and protected_unchanged
        )
        log.write("\nRESUMO FINAL\n")
        for key, value in metrics.items():
            record(key.upper(), value)
        record("ULTIMA_ETAPA_WORKER", last_phase)
        record("EXCECOES_E_ERROS", issues)
        record("DIRETORIOS_PROTEGIDOS_INTACTOS", protected_unchanged)
        record("TEMPO_TOTAL_SUPERVISOR_SEGUNDOS", time.perf_counter() - started)
        record("FIM", timestamp())
        record("ESCOPO_APROVACAO", "Validade técnica; não constitui aprovação auditiva.")
        outcome = "APROVADO_TECNICAMENTE" if approved else "FALHOU"
        log.write("RESULTADO = " + outcome + "\n")
        log.flush()
        os.fsync(log.fileno())
    print("RESULTADO = " + outcome, flush=True)
    print("Relatório: " + str(report), flush=True)
    if approved:
        print("WAV: " + str(output), flush=True)
        print(json.dumps({
            key: metrics[key] for key in (
                "active_backend", "sample_rate", "samples", "duration_seconds",
                "engine_total_ms", "wav_bytes", "callback_count",
            )
        }, ensure_ascii=False), flush=True)
    return 0 if approved else 1


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace", line_buffering=True)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text", default=TEST_TEXT)
    parser.add_argument("--output", type=Path, default=DEFAULT_WAV)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        # Worker output must also remain inside this adapter's Saida directory.
        output = args.output.resolve()
        output.relative_to(OUTPUT_DIR.resolve())
        if output.exists():
            raise FileExistsError(str(output))
        return worker(args.text, output)
    return supervise(args.text, args.output, args.report)


if __name__ == "__main__":
    raise SystemExit(main())

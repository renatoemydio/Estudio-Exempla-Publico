"""Configuration only. This module never imports ctypes or loads a native DLL."""
import hashlib
import os
import sys
import math
from pathlib import Path

PYTHON = sys.executable
QWEN_HOME = Path(os.environ.get('EXEMPLA_QWEN_HOME') or Path(os.environ.get('SystemDrive','C:') + '/')/'IA/qwen-tts-studio')
QWEN_DADOS = Path(os.environ.get('EXEMPLA_QWEN_DADOS') or Path.home()/'.qwen-tts-studio')
DEFAULTS = {
    'backend': 'qwen-tts', 'python': PYTHON,
    'instalacao': str(QWEN_HOME),
    'dll': str(QWEN_HOME/'qwen3_tts.dll'),
    'modelos_dir': str(QWEN_DADOS/'models'),
    'modelo': 'qwen-talker-1.7b-base-Q8_0.gguf',
    'tokenizer': str(QWEN_DADOS/'models/qwen-tokenizer-12hz-Q8_0.gguf'),
    'embedding': os.environ.get('EXEMPLA_QWEN_EMBEDDING') or str(QWEN_DADOS/'embeddings/voz-exemplo.json'),
    'voice': os.environ.get('EXEMPLA_QWEN_VOZ') or 'Voz_Exemplo', 'modo': 'embedding', 'idioma': 'Portuguese',
    # Historical Go AudioConfig.LanguageID is a string. Preserve its JSON type.
    'language_id': '2071', 'streaming': True, 'chunk_sec': 0.75,
    'left_context_sec': 2.0, 'collect_audio': True, 'max_audio_tokens': 4096,
    'temperature': 0.9, 'top_p': 1.0, 'top_k': 50, 'n_threads': 4,
    'repetition_penalty': 1.05, 'vocoder_left_context_sec': 2.0,
    'instruction': None, 'speaker': None, 'formato': 'wav', 'timeout_segundos': 1800,
}
DLL_SHA256 = '3dcb7ca697ff89302f580c8e6667750012ba9e5141808149c36502c0875ced0a'
def assinatura_voz(audio):
    valor = audio.get('embedding_sha256') or os.environ.get('EXEMPLA_QWEN_EMBEDDING_SHA256', '')
    if not isinstance(valor, str) or len(valor) != 64 or any(c not in '0123456789abcdef' for c in valor.lower()):
        raise ValueError('Configure o SHA-256 do embedding autorizado neste perfil.')
    return valor.lower()
ADAPTER_SHA256 = '97b0e4400adf431817ad8176e0611be573dce61b0444365ce08ec80cf6566d79'

def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()

def validate(audio, app_dir):
    if audio.get('backend') != 'qwen-tts':
        raise ValueError('Backend Qwen não selecionado.')
    if not isinstance(audio.get('voice'), str) or not audio['voice'].strip():
        raise ValueError('Configure a identificação da voz no perfil.')
    for field in DEFAULTS:
        if field not in audio:
            raise ValueError('Campo Qwen ausente: audio.' + field)
    for field, expected in [('formato', 'wav'), ('modo', 'embedding'), ('idioma', 'Portuguese'),
                            ('modelo', DEFAULTS['modelo'])]:
        if audio[field] != expected:
            raise ValueError('O perfil Qwen aprovado exige %s=%r.' % (field, expected))
    if str(audio['language_id']) != '2071':
        raise ValueError('O perfil Qwen aprovado exige language_id=2071.')
    if audio['streaming'] is not True or audio['collect_audio'] is not True:
        raise ValueError('O worker aprovado exige streaming=true e collect_audio=true.')
    if audio['instruction'] is not None or audio['speaker'] is not None:
        raise ValueError('instruction e speaker devem ser null no modo embedding.')
    for key in ('max_audio_tokens', 'top_k', 'n_threads', 'timeout_segundos'):
        value = audio[key]
        if type(value) is not int or value <= 0 or value > 2147483647:
            raise ValueError('Inteiro positivo inválido: ' + key)
    for key in ('chunk_sec', 'left_context_sec', 'temperature', 'top_p',
                'repetition_penalty', 'vocoder_left_context_sec'):
        value = audio[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError('Número finito não negativo exigido: ' + key)
    if audio['chunk_sec'] <= 0 or not 0 < audio['top_p'] <= 1 or audio['repetition_penalty'] <= 0:
        raise ValueError('chunk_sec/top_p/repetition_penalty fora do intervalo permitido.')
    install = Path(audio['instalacao']).resolve()
    models = Path(audio['modelos_dir']).resolve()
    if Path(audio['dll']).resolve().parent != install:
        raise ValueError('A DLL deve estar na instalação Qwen configurada.')
    # The approved ABI selects this tokenizer by filename inside model_dir.
    if Path(audio['tokenizer']).resolve() != models / 'qwen-tokenizer-12hz-Q8_0.gguf':
        raise ValueError('Tokenizer deve ser qwen-tokenizer-12hz-Q8_0.gguf dentro de modelos_dir.')
    paths = {'python': Path(audio['python']), 'dll': Path(audio['dll']),
             'modelo': models / audio['modelo'], 'tokenizer': Path(audio['tokenizer']),
             'embedding': Path(audio['embedding']),
             'adaptador': Path(app_dir) / 'qwen_tts_adapter.py',
             'supervisor': Path(app_dir) / 'qwen_worker.py'}
    for key, path in paths.items():
        if not path.is_absolute() or not path.is_file():
            raise FileNotFoundError('Arquivo Qwen ausente/inválido: %s=%s' % (key, path))
    for field, expected in [('dll', DLL_SHA256), ('embedding', assinatura_voz(audio)), ('adaptador', ADAPTER_SHA256)]:
        if sha256(paths[field]) != expected:
            raise ValueError('SHA-256 divergente do perfil aprovado: ' + field)
    return {key: str(path.resolve()) for key, path in paths.items()}

def output_path(root, relative, permitir_existente=False):
    root = Path(root).resolve(strict=True)
    path = Path(relative)
    if not relative or path.is_absolute() or path.drive or ':' in relative:
        raise ValueError('saida_relativa deve ser um caminho relativo à raiz autorizada.')
    target = (root / path).resolve()
    target.relative_to(root)
    if target.suffix.lower() != '.wav':
        raise ValueError('O backend Qwen exige uma saída .wav.')
    if target.exists() and not permitir_existente:
        raise FileExistsError('O WAV já existe; não será sobrescrito: ' + str(target))
    return target

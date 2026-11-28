"""Incremental MCP wrapper. All historical state-machine tools stay in the original cores."""
import copy
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback
import uuid
import wave
from qwen_config import DEFAULTS, validate, output_path
from ambiente_execucao import DATA

APP = Path(__file__).resolve().parent
CONFIG = DATA / 'workers_config.json'
LEGACY_KEYS = {'modo_gpu', 'operacional_url', 'operacional_modelo', 'visual_url',
               'audio_url', 'audio_modelo', 'audio_voice', 'audio_language_id'}
EXTRA_TYPES = {
    'backend': 'string', 'python': 'string', 'instalacao': 'string', 'dll': 'string',
    'modelos_dir': 'string', 'tokenizer': 'string', 'embedding': 'string',
    'modo': 'string', 'idioma': 'string', 'streaming': 'boolean',
    'chunk_sec': 'number', 'left_context_sec': 'number', 'collect_audio': 'boolean',
    'timeout_segundos': 'integer', 'max_audio_tokens': 'integer',
    'temperature': 'number', 'top_p': 'number', 'top_k': 'integer',
    'n_threads': 'integer', 'repetition_penalty': 'number',
    'vocoder_left_context_sec': 'number',
}

def stamp():
    return datetime.now(timezone(timedelta(hours=-3))).isoformat(timespec='milliseconds')

def log(event, **values):
    with (DATA / 'estudio_workers_v052.log').open('a', encoding='utf-8') as output:
        output.write(json.dumps({'at': stamp(), 'event': event, **values}, ensure_ascii=False) + '\n')

def read_config():
    value = json.loads(CONFIG.read_text(encoding='utf-8-sig'))
    if not isinstance(value, dict) or not isinstance(value.get('audio'), dict):
        raise ValueError('workers_config.json não contém uma seção audio válida.')
    value['audio'].setdefault('formato', 'mp3')
    return value

def save_config(value, path=CONFIG):
    descriptor, temporary = tempfile.mkstemp(prefix='workers_config.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as output:
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

def migrar_config(data):
    """Aplica a migração 0.50 sem descartar campos que seu struct Go desconhece."""
    path = Path(data) / "workers_config.json"
    if not path.exists():
        return
    from controle_operador import locked
    with locked(data):
        config = json.loads(path.read_bytes())
        audio = config['audio']
        old = dict(audio)
        if not audio.get('formato'):
            audio['formato'] = 'mp3'
        if not audio.get('language_id'):
            audio['language_id'] = 'pt'
        if audio.get('url', '').rstrip('/') == 'http://127.0.0.1:8000':
            audio['url'] = 'http://127.0.0.1:8001'
        if old != audio:
            save_config(config, path)

def values_named(value, name):
    values = []
    if isinstance(value, dict):
        if name in value:
            values.append(value[name])
        for child in value.values():
            values.extend(values_named(child, name))
    elif isinstance(value, list):
        for child in value:
            values.extend(values_named(child, name))
    return values

def merge(base, update):
    base = copy.deepcopy(base)
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key] = merge(base[key], value)
        else:
            base[key] = copy.deepcopy(value)
    return base

def payload(response):
    if 'error' in response:
        raise RuntimeError(json.dumps(response['error'], ensure_ascii=False))
    result = response.get('result', {})
    if result.get('isError'):
        raise RuntimeError(json.dumps(result, ensure_ascii=False))
    for item in result.get('content', []):
        if item.get('type') == 'text':
            try:
                return json.loads(item['text'])
            except ValueError:
                continue
    raise ValueError('Resposta do núcleo não contém JSON de ferramenta.')

def tool_result(value, error=False):
    return {'content': [{'type': 'text', 'text': json.dumps(value, ensure_ascii=False, indent=2)}],
            'isError': error}

def kill_tree(process):
    if process.poll() is not None:
        return
    killer = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/taskkill.exe'
    killed = subprocess.run([str(killer), '/PID', str(process.pid), '/T', '/F'],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    if killed.returncode and process.poll() is None:
        raise RuntimeError('Não foi possível encerrar a árvore do worker: ' + killed.stderr.decode(errors='replace'))
    process.wait(timeout=15)

class Legacy:
    def __init__(self):
        migrar_config(DATA)
        self.sequence = 0
        env = os.environ.copy()
        env['ESTUDIO_EXEMPLA_DATA_DIR'] = str(DATA)
        self.process = subprocess.Popen([str(APP / 'Estudio_Exempla_Core_v0.50.exe')],
            cwd=str(APP), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=sys.stderr, text=True, encoding='utf-8', bufsize=1,
            creationflags=subprocess.CREATE_NO_WINDOW)

    def call(self, method, params=None, notification=False):
        self.sequence += 1
        message = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
        if not notification:
            message['id'] = self.sequence
        self.process.stdin.write(json.dumps(message, ensure_ascii=False) + '\n')
        self.process.stdin.flush()
        if notification:
            return None
        while True:
            line = self.process.stdout.readline()
            if not line:
                raise RuntimeError('O núcleo histórico encerrou a comunicação MCP.')
            response = json.loads(line)
            if response.get('id') == self.sequence:
                return response
            if 'id' not in response:
                print(json.dumps(response, ensure_ascii=False), flush=True)
            else:
                raise RuntimeError('ID de resposta inesperado no núcleo histórico.')

    def tool(self, name, arguments=None):
        return self.call('tools/call', {'name': name, 'arguments': arguments or {}})

    def close(self):
        try:
            self.process.stdin.close()
            self.process.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            kill_tree(self.process)

class Studio:
    def __init__(self):
        self.legacy = Legacy()
        self.gpu = {'worker_ativo': '', 'desde': '', 'job_id': ''}

    def configuration(self):
        old = payload(self.legacy.tool('exempla_workers_configuracao'))
        config = read_config()
        def update(value):
            if isinstance(value, dict):
                for key in list(value):
                    if key == 'audio' and isinstance(value[key], dict):
                        value[key] = copy.deepcopy(config['audio'])
                    else:
                        update(value[key])
            elif isinstance(value, list):
                for child in value:
                    update(child)
        update(old)
        old['versao_integracao'] = '0.52.2'
        old['backend_audio'] = config['audio'].get('backend', 'chatterbox-open-tts')
        old['runtime_qwen'] = copy.deepcopy(self.gpu)
        old['configuracao_v052'] = config
        return old

    def configure(self, args):
        from controle_operador import locked
        with locked(DATA):
            self.legacy.tool('exempla_workers_configuracao')
            return self._configure(args)

    def _configure(self, args):
        before = read_config()
        candidate = copy.deepcopy(before['audio'])
        selected = args.get('audio_backend', candidate.get('backend', 'chatterbox-open-tts'))
        if selected not in ('qwen-tts', 'chatterbox-open-tts'):
            raise ValueError('audio_backend deve ser qwen-tts ou chatterbox-open-tts.')
        if selected == 'qwen-tts' and candidate.get('backend') != 'qwen-tts':
            candidate['chatterbox_legacy'] = copy.deepcopy(before['audio'])
            saved_qwen = candidate.get('qwen_ultimo_perfil', {})
            candidate.update(DEFAULTS)
            candidate.update(saved_qwen)
        elif selected == 'chatterbox-open-tts' and candidate.get('backend') == 'qwen-tts':
            profile = {key: candidate[key] for key in DEFAULTS if key in candidate}
            previous = candidate.get('chatterbox_legacy')
            if not isinstance(previous, dict):
                raise ValueError('Perfil Chatterbox anterior ausente; configure seus campos explicitamente antes da troca.')
            candidate.update(previous)
            candidate['qwen_ultimo_perfil'] = profile
        candidate['backend'] = selected
        known = LEGACY_KEYS | {'formato'} | {'audio_' + key for key in EXTRA_TYPES}
        unexpected = set(args) - known
        if unexpected:
            raise ValueError('Parâmetros desconhecidos: ' + ', '.join(sorted(unexpected)))
        for key, value in args.items():
            if key.startswith('audio_'):
                candidate[key[6:]] = str(value) if key == 'audio_language_id' else value
        if 'formato' in args:
            candidate['formato'] = args['formato']
        if 'formato' in candidate and candidate['formato'] not in ('wav', 'mp3'):
            raise ValueError('formato deve ser wav ou mp3.')
        if selected == 'qwen-tts':
            validate(candidate, APP)
        # The original core validates all original arguments. Remove formato here:
        # v0.51's format patch uses root/99_Work and ignores the isolated DATA_DIR.
        old_args = {key: value for key, value in args.items() if key in LEGACY_KEYS}
        if old_args:
            response = self.legacy.tool('exempla_workers_configurar', old_args)
            payload(response)
        updated = merge(before, read_config())
        updated['audio'] = merge(updated['audio'], candidate)
        save_config(updated)
        log('WORKERS_CONFIGURADOS', backend=selected)
        return self.configuration()

    def authorized_root(self):
        configuration = payload(self.legacy.tool('exempla_configuracao'))
        roots = [value for value in values_named(configuration, 'raiz_exempla') if isinstance(value, str) and value]
        if not roots:
            raise ValueError('O núcleo não informou uma raiz Exempla autorizada.')
        root = Path(roots[0]).resolve(strict=True)
        from ambiente_execucao import ISOLADO, validar_area
        if ISOLADO: validar_area(root)
        if not root.is_dir():
            raise ValueError('Raiz autorizada não é um diretório.')
        return root

    def acquire(self, job_id):
        config = read_config()
        if config.get('modo_gpu') != 'EXCLUSIVO':
            raise ValueError('O worker Qwen v0.52.2 exige modo_gpu=EXCLUSIVO.')
        snapshot = payload(self.legacy.tool('exempla_workers_status'))
        runtime = snapshot.get('runtime')
        log('GPU_RESERVA_HISTORICA', fonte='exempla_workers_status.runtime',
            valor=runtime)
        if not isinstance(runtime, dict) or not isinstance(runtime.get('worker_ativo'), str):
            raise RuntimeError('Reserva de GPU histórica ausente ou inválida em exempla_workers_status.runtime.worker_ativo.')
        busy = runtime['worker_ativo']
        if busy != '' or self.gpu['worker_ativo']:
            raise RuntimeError('GPU reservada por outro worker: ' + str(busy or self.gpu))
        # The MCP dispatcher is serial, like the historical server. No delegated
        # heavy request can enter the legacy core while this reservation is held.
        self.gpu = {'worker_ativo': 'audio:qwen-tts', 'desde': stamp(), 'job_id': job_id}
        try:
            log('GPU_ADQUIRIDA', **self.gpu)
        except BaseException:
            self.gpu = {'worker_ativo': '', 'desde': '', 'job_id': ''}
            raise

    def audio(self, args):
        audio = copy.deepcopy(read_config()['audio'])
        if audio.get('backend', 'chatterbox-open-tts') == 'chatterbox-open-tts':
            return self.legacy.tool('exempla_worker_audio_gerar', args)['result']
        if audio.get('backend') != 'qwen-tts':
            raise ValueError('Backend de áudio desconhecido; nenhum fallback será usado.')
        if not isinstance(args.get('texto'), str) or not args['texto'].strip():
            raise ValueError('texto é obrigatório e não pode estar vazio.')
        for key in ('voice', 'language_id'):
            if key in args and args[key]:
                audio[key] = str(args[key])
        paths = validate(audio, APP)
        root = self.authorized_root()
        import hashlib
        import tentativas_workers as tentativas
        output = output_path(root, args.get('saida_relativa', ''), permitir_existente=True)
        assinatura = {'texto_sha256':hashlib.sha256(args['texto'].encode()).hexdigest(),'perfil_sha256':hashlib.sha256(
            json.dumps(audio,sort_keys=True).encode()).hexdigest(),'saida':str(output)}
        job_id = str(uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(assinatura,sort_keys=True)))
        job = DATA / 'Workers_Qwen' / job_id
        if output.exists() or job.is_dir():
            concluida = next((r for r in tentativas.consultar(DATA,'AUDIO') if r['id']==job_id),None)
            recibo = job/'recibo_integrado.json'
            if concluida and recibo.is_file() and output.is_file():
                doc=json.loads(recibo.read_bytes())
                prova=tentativas.arquivo(output)
                if prova==doc['saida'] and (concluida['estado']=='ADMITIDA' or concluida['saida']==prova):
                    tentativas.registrar(DATA,'AUDIO',job_id,'PERSISTIDA',saida=prova)
                    return tool_result(doc['resposta'])
            raise ValueError('A tentativa de áudio já possui arquivos. Reconcilie antes de reenviar: '+job_id)
        self.acquire(job_id)
        process = None
        job = DATA / 'Workers_Qwen' / job_id
        try:
            tentativas.registrar(DATA,'AUDIO',job_id,'ADMITIDA',assinatura)
            job.mkdir(parents=True, exist_ok=False)
            output.parent.mkdir(parents=True, exist_ok=True)
            request = {'audio': audio, 'root': str(root), 'relative': str(output.relative_to(root)),
                       'text': args['texto'], 'job_dir': str(job)}
            encoded = json.dumps(request, ensure_ascii=False).encode('utf-8')
            (job / 'pedido.json').write_bytes(encoded)
            env = os.environ.copy()
            env.update(PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', CUDA_CACHE_DISABLE='1')
            command = [paths['python'], '-B', '-u', paths['supervisor']]
            process = subprocess.Popen(command, cwd=str(APP), env=env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                stdout, stderr = process.communicate(encoded, timeout=audio['timeout_segundos'] + 30)
            except subprocess.TimeoutExpired:
                kill_tree(process)
                stdout, stderr = process.communicate()
                (job / 'supervisor.stdout.log').write_bytes(stdout)
                (job / 'supervisor.stderr.log').write_bytes(stderr)
                raise TimeoutError('Supervisor excedeu o timeout; árvore encerrada, sem retry.')
            (job / 'supervisor.stdout.log').write_bytes(stdout)
            (job / 'supervisor.stderr.log').write_bytes(stderr)
            result_file = job / 'resultado.json'
            details = json.loads(result_file.read_text(encoding='utf-8')) if result_file.is_file() else {}
            details['supervisor_exit_code'] = process.returncode
            details['job_dir'] = str(job)
            if process.returncode != 0 or details.get('ok') is not True:
                log('AUDIO_QWEN_ERRO', details=details, stderr=stderr.decode('utf-8', errors='replace'))
                return tool_result({'ok': False, 'erro': 'Falha do Qwen; nenhum fallback ou retry executado.', **details}, True)
            metrics = details['metrics']
            with wave.open(str(output), 'rb') as wav:
                if (wav.getnchannels(), wav.getsampwidth(), wav.getcomptype()) != (1, 2, 'NONE'):
                    raise ValueError('WAV não é PCM16 mono.')
                if wav.getframerate() != metrics['sample_rate'] or wav.getnframes() != metrics['samples']:
                    raise ValueError('WAV difere da sample_rate/amostras retornadas pelo motor.')
                if wav.getnframes() <= 0 or output.stat().st_size != 44 + wav.getnframes() * 2:
                    raise ValueError('WAV vazio ou com tamanho inválido.')
            prova=tentativas.arquivo(output)
            valor={'ok':True,'backend':'qwen-tts','tentativa':job_id,'saida_relativa':args['saida_relativa'],
                   'caminho_absoluto':str(output),'bytes':output.stat().st_size,**details}
            from controle_operador import write
            write(job/'recibo_integrado.json',{'saida':prova,'resposta':valor})
            tentativas.registrar(DATA,'AUDIO',job_id,'PERSISTIDA',saida=prova)
            log('AUDIO_QWEN_OK', file=str(output), job_id=job_id, exit_code=process.returncode, metrics=metrics)
            return tool_result(valor)
        except BaseException as error:
            log('AUDIO_QWEN_ERRO', job_id=job_id, erro=str(error))
            raise
        finally:
            # Never release a live native worker. The launcher also owns a Windows
            # kill-on-close Job Object for abnormal termination of the main server.
            if process is not None and process.poll() is None:
                kill_tree(process)
            self.gpu = {'worker_ativo': '', 'desde': '', 'job_id': ''}
            log('GPU_LIBERADA', job_id=job_id)

    def dispatch(self, request):
        method = request.get('method')
        params = request.get('params') or {}
        if 'id' not in request:
            self.legacy.call(method, params, notification=True)
            return None
        if method == 'tools/call':
            name = params.get('name')
            arguments = params.get('arguments') or {}
            if name == 'exempla_workers_configurar':
                return {'result': tool_result(self.configure(arguments))}
            if name == 'exempla_workers_configuracao':
                return {'result': tool_result(self.configuration())}
            if name == 'exempla_worker_audio_gerar':
                return {'result': self.audio(arguments)}
        response = self.legacy.call(method, params)
        if 'error' in response:
            return response
        if method == 'initialize':
            info = response['result'].setdefault('serverInfo', {})
            info['version'] = '0.52.2'
            response['result']['instructions'] = 'Estúdio Exempla v0.52.2: núcleos históricos preservados; áudio Chatterbox legado ou Qwen-TTS em processo auxiliar.'
        elif method == 'tools/list':
            for tool in response['result']['tools']:
                if tool['name'] == 'exempla_workers_configurar':
                    properties = tool['inputSchema']['properties']
                    properties['formato'] = {'type': 'string', 'enum': ['mp3', 'wav']}
                    for key, kind in EXTRA_TYPES.items():
                        properties['audio_' + key] = {'type': kind, 'description': 'Configuração do backend de áudio: ' + key}
                    properties['audio_backend']['enum'] = ['chatterbox-open-tts', 'qwen-tts']
                    tool['description'] += ' v0.52.2: aceita Qwen-TTS; conserva os parâmetros anteriores. language_id Qwen: string "2071".'
                elif tool['name'] == 'exempla_worker_audio_gerar':
                    tool['description'] = 'Gera áudio pelo backend configurado (Chatterbox ou Qwen-TTS), dentro da raiz autorizada; Qwen usa processo auxiliar, WAV e não tem fallback/retry.'
        elif method == 'tools/call' and params.get('name') in ('exempla_status', 'exempla_configuracao'):
            data = payload(response)
            data['versao_integracao'] = '0.52.2'
            data['diretorio_camada_v052'] = str(APP)
            data['runtime_qwen'] = copy.deepcopy(self.gpu)
            response['result'] = tool_result(data)
        return response

def main():
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace', line_buffering=True)
    sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace', line_buffering=True)
    if any(a != '--data-dir' for a in sys.argv[1::2]):
        # Preserve historical CLI/selftest behavior; controlled validation does
        # not invoke selftest, which could exercise unrelated subsystems.
        return subprocess.call([str(APP / 'Estudio_Exempla_Core_v0.50.exe'), *sys.argv[1:]], cwd=str(APP), env={**os.environ, 'ESTUDIO_EXEMPLA_DATA_DIR': str(DATA)})
    studio = Studio()
    try:
        for line in sys.stdin:
            request = None
            try:
                request = json.loads(line)
                if not isinstance(request, dict):
                    raise ValueError('Requisição JSON-RPC deve ser um objeto.')
                response = studio.dispatch(request)
                if response is None:
                    continue
            except Exception as error:
                try:
                    log('MCP_V052_ERRO', erro=str(error))
                except OSError:
                    traceback.print_exc(file=sys.stderr)
                if isinstance(request, dict) and request.get('method') == 'tools/call':
                    response = {'result': tool_result({'ok': False, 'erro': str(error), 'versao_integracao': '0.52.2'}, True)}
                else:
                    response = {'error': {'code': -32603, 'message': str(error)}}
            if isinstance(request, dict) and 'id' not in request:
                continue
            response['jsonrpc'] = '2.0'
            response['id'] = request.get('id') if isinstance(request, dict) else None
            print(json.dumps(response, ensure_ascii=False), flush=True)
    finally:
        studio.legacy.close()
    return 0

if __name__ == '__main__':
    raise SystemExit(main())

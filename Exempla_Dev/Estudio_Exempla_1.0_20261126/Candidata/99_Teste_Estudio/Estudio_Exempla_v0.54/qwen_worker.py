"""Estúdio v0.52 Qwen supervisor/native worker; approved adapter stays byte-identical."""
import argparse
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from qwen_config import validate, output_path

APP = Path(__file__).resolve().parent
PREFIX = '@@QWEN_ADAPTER_EVENT@@'

def native(request):
    audio = request['audio']
    paths = validate(audio, APP)
    output = output_path(request['root'], request['relative'])
    if sys.version_info[:2] != (3, 10):
        raise RuntimeError('O worker validado exige Python 3.10 x64.')
    spec = importlib.util.spec_from_file_location('approved_qwen_adapter', paths['adaptador'])
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    # No changes to structures, signatures, callbacks, PCM conversion or cleanup.
    adapter.INSTALL = Path(audio['instalacao'])
    adapter.DLL_PATH = Path(paths['dll'])
    adapter.MODEL_DIR = Path(audio['modelos_dir'])
    adapter.MODEL_NAME = audio['modelo']
    adapter.TOKENIZER = Path(paths['tokenizer'])
    adapter.EMBEDDING = Path(paths['embedding'])
    from qwen_config import assinatura_voz
    adapter.EMBEDDING_SHA256 = assinatura_voz(audio)
    adapter.VOICE_NAME = audio['voice']
    for key in adapter.GENERATION_CONFIG:
        if key in audio:
            adapter.GENERATION_CONFIG[key] = int(audio[key]) if key == 'language_id' else audio[key]
    for key in adapter.STREAMING_CONFIG:
        adapter.STREAMING_CONFIG[key] = int(audio[key]) if key == 'collect_audio' else audio[key]
    adapter.emit('integration', pid=os.getpid(), supervisor_pid=os.getppid(),
                 mode='embedding', voice=audio['voice'], paths=paths,
                 python=sys.executable, python_version=sys.version)
    return adapter.worker(request['text'], output)

def supervise(request):
    from qwen_process_job import ProcessJob
    audio = request['audio']
    paths = validate(audio, APP)
    output = output_path(request['root'], request['relative'])
    job = Path(request['job_dir']).resolve(strict=True)
    result_path = job / 'resultado.json'
    if result_path.exists():
        raise FileExistsError('Este job já possui resultado; não há retry.')
    env = os.environ.copy()
    env.update(PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', CUDA_CACHE_DISABLE='1')
    command = [paths['python'], '-B', '-u', str(APP / 'qwen_worker.py'), '--native']
    started = time.perf_counter()
    result = {'ok': False, 'backend': 'qwen-tts', 'supervisor_pid': os.getpid(),
              'command': command, 'paths': paths, 'native_exit_code': None,
              'timeout': False, 'retries': 0, 'metrics': {}, 'errors': []}
    process = None
    process_job = None
    stdout = stderr = b''
    try:
        process_job = ProcessJob()
        process = subprocess.Popen(command, cwd=str(APP), env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW)
        # Child waits for stdin JSON; assign ownership before sending its request.
        process_job.assign(process)
        result['native_pid'] = process.pid
        payload = json.dumps(request, ensure_ascii=False).encode('utf-8')
        try:
            stdout, stderr = process.communicate(payload, timeout=audio['timeout_segundos'])
        except subprocess.TimeoutExpired:
            result['timeout'] = True
            process.kill()  # Native child creates no subprocesses.
            stdout, stderr = process.communicate()
            result['errors'].append('Timeout; processo nativo encerrado e aguardado, sem retry.')
        result['native_exit_code'] = process.returncode
        result['native_exit_code_hex'] = '0x%08X' % (process.returncode & 0xffffffff)
        events = []
        for line in stdout.decode('utf-8', errors='replace').splitlines():
            position = line.find(PREFIX)
            if position >= 0:
                try:
                    event = json.loads(line[position + len(PREFIX):])
                except ValueError:
                    continue
                events.append(event)
                if event.get('event') == 'state':
                    result['metrics'].update({k: v for k, v in event.items() if k not in ('event', 'at')})
                if event.get('event') == 'error':
                    result['errors'].append(event.get('detail'))
        result['events'] = events
        load_start = next((e['at'] for e in events if e.get('name', '').startswith('qwen3_tts_load_models_with_name:')), None)
        load_end = next((e['at'] for e in events if e.get('model_loaded') is True), None)
        if load_start and load_end:
            result['load_wall_seconds'] = (datetime.fromisoformat(load_end) - datetime.fromisoformat(load_start)).total_seconds()
        metrics = result['metrics']
        result['ok'] = (process.returncode == 0 and not result['errors']
            and any(e.get('event') == 'worker_done' and e.get('ok') is True for e in events)
            and metrics.get('synthesis_success') == 1 and metrics.get('synthesis_calls') == 1
            and metrics.get('wav_valid') is True and metrics.get('clipped_samples') == 0
            and metrics.get('result_freed') is True and metrics.get('context_freed') is True
            and output.is_file())
        if not result['ok'] and not result['errors']:
            result['errors'].append('Worker sem conclusão válida; consulte stdout/stderr e exit code.')
    except BaseException:
        result['errors'].append(traceback.format_exc())
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            stdout, stderr = process.communicate()
            result['native_exit_code'] = process.returncode
        if process_job is not None:
            process_job.close()
        result['wall_seconds'] = time.perf_counter() - started
        (job / 'native.stdout.log').write_bytes(stdout)
        (job / 'native.stderr.log').write_bytes(stderr)
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False), flush=True)
    if result['ok']:
        return 0
    code = result['native_exit_code']
    return code if code else 1

def main():
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace', line_buffering=True)
    sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace', line_buffering=True)
    parser = argparse.ArgumentParser()
    parser.add_argument('--native', action='store_true')
    args = parser.parse_args()
    request = json.loads(sys.stdin.buffer.read().decode('utf-8'))
    return native(request) if args.native else supervise(request)

if __name__ == '__main__':
    raise SystemExit(main())

"""Validação determinística e renderização de prévias audiovisuais.

A prévia usa tempos provisórios e pode conter cartões de lacuna. A criação do
MP4 definitivo continua dependente do pipeline e das aprovações humanas.
"""
import hashlib
import json
import math
from pathlib import Path
import subprocess


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _local_file(root, relative):
    root = Path(root).resolve()
    relative = Path(relative)
    if relative.is_absolute():
        raise ValueError('Caminho absoluto não permitido no plano de edição')
    path = (root / relative).resolve()
    if root not in path.parents or not path.is_file():
        raise ValueError('Asset inexistente ou fora da raiz: ' + str(relative))
    return path


def validate_plan(plan, root):
    """Exige cobertura contígua, arquivos reais e durações inteiras positivas."""
    if plan.get('tipo') != 'PREVIA_PROVISORIA':
        raise ValueError('Este renderizador não autoriza exportação final')
    fps, total = plan.get('fps'), plan.get('total_frames')
    if type(fps) is not int or fps != 30 or type(total) is not int or total <= 0:
        raise ValueError('FPS ou total de quadros inválido')
    audio = _local_file(root, plan['audio'])
    if sha256(audio) != plan.get('audio_sha256'):
        raise ValueError('Hash do áudio não confere')
    scenes = plan.get('scenes')
    if not isinstance(scenes, list) or not scenes:
        raise ValueError('A edição precisa de cenas')
    end, seen = 0, set()
    for scene in scenes:
        required = ('scene_id', 'asset', 'asset_sha256', 'start_frame', 'end_frame',
                    'transition', 'camera_motion', 'subtitle_refs', 'audio_refs', 'estado_visual')
        if any(k not in scene for k in required):
            raise ValueError('Cena incompleta')
        sid = scene['scene_id']
        if not isinstance(sid, str) or not sid or sid in seen:
            raise ValueError('Identidade de cena inválida ou duplicada')
        seen.add(sid)
        start, stop = scene['start_frame'], scene['end_frame']
        if type(start) is not int or type(stop) is not int or start != end or stop <= start:
            raise ValueError('Duração inválida ou lacuna na cobertura')
        end = stop
        if scene['transition'] != 'cut' or scene['camera_motion'] != 'static':
            raise ValueError('A prévia atual só implementa corte e câmera estática')
        if scene['estado_visual'] not in ('MASTER_APROVADO', 'LACUNA'):
            raise ValueError('Estado visual não reconhecido')
        if not isinstance(scene['subtitle_refs'], list) or not isinstance(scene['audio_refs'], list):
            raise ValueError('Referências de áudio e legenda devem ser listas')
        for reference in scene['subtitle_refs'] + scene['audio_refs']:
            _local_file(root, reference)
        asset = _local_file(root, scene['asset'])
        if sha256(asset) != scene['asset_sha256']:
            raise ValueError('Hash do asset não confere')
    if end != total:
        raise ValueError('Edição não cobre o áudio até o último quadro')
    return True


def render_preview(plan, root, target, ffmpeg='ffmpeg', ffprobe='ffprobe'):
    """Cria somente prévia; nunca substitui um arquivo previamente existente."""
    validate_plan(plan, root)
    root, target = Path(root).resolve(), Path(target).resolve()
    if root not in target.parents or target.exists():
        raise ValueError('Destino fora da raiz ou já existente')
    target.parent.mkdir(parents=True, exist_ok=True)
    playlist = target.with_suffix('.ffconcat')
    partial = target.with_name(target.stem + '.parcial.mp4')
    if partial.exists() or playlist.exists():
        raise ValueError('Restos de render anterior exigem reconciliação')
    lines = ['ffconcat version 1.0']
    for scene in plan['scenes']:
        asset = _local_file(root, scene['asset']).as_posix()
        if "'" in asset or '\n' in asset:
            raise ValueError('Caminho incompatível com a lista concat')
        duration = (scene['end_frame'] - scene['start_frame']) / plan['fps']
        lines.extend([f"file '{asset}'", f'duration {duration:.9f}'])
    lines.append(f"file '{_local_file(root, plan['scenes'][-1]['asset']).as_posix()}'")
    playlist.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    duration = plan['total_frames'] / plan['fps']
    cmd = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-n', '-safe', '0',
           '-f', 'concat', '-i', str(playlist), '-i', str(_local_file(root, plan['audio'])),
           '-map', '0:v:0', '-map', '1:a:0', '-vf', 'fps=30,format=yuv420p',
           '-t', f'{duration:.9f}', '-c:v', 'libx264', '-preset', 'veryfast',
           '-crf', '21', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', str(partial)]
    subprocess.run(cmd, check=True)
    raw = subprocess.check_output([ffprobe, '-v', 'error', '-show_streams', '-show_format',
                                   '-of', 'json', str(partial)], text=True, encoding='utf-8')
    info = json.loads(raw)
    video = next((s for s in info['streams'] if s.get('codec_type') == 'video'), {})
    audio = next((s for s in info['streams'] if s.get('codec_type') == 'audio'), {})
    actual_duration = float(info['format']['duration'])
    if (video.get('codec_name') != 'h264' or video.get('width') != 1080 or
            video.get('height') != 1920 or video.get('r_frame_rate') != '30/1' or
            audio.get('codec_name') != 'aac' or not math.isfinite(actual_duration) or
            abs(actual_duration - duration) > 0.08):
        raise ValueError('MP4 não passou na inspeção técnica')
    partial.rename(target)
    return {'arquivo': str(target), 'sha256': sha256(target), 'duracao_segundos': actual_duration,
            'duracao_planejada_segundos': duration, 'video': 'H.264 1080x1920 30fps',
            'audio': 'AAC', 'lacunas': [x['scene_id'] for x in plan['scenes']
                                         if x['estado_visual'] == 'LACUNA']}

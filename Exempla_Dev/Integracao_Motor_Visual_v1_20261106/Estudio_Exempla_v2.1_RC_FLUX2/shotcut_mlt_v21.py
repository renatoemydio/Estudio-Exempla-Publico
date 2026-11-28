"""Projetos Shotcut provisórios, verificáveis e confinados à raiz local.

Os tempos dos trechos são editoriais, não alinhamento acústico. Esta camada
não cria SRT definitivo nem altera aprovações, roteiro ou masters.
"""
import html
import json
import math
from pathlib import Path
import re
import textwrap
import wave
import xml.etree.ElementTree as ET

from montagem_v21 import _local_file, sha256, validate_plan
from pipeline_media import bind_scene_words


def _local_output(root, relative):
    root = Path(root).resolve()
    relative = Path(relative)
    if relative.is_absolute():
        raise ValueError('O destino deve ser relativo à raiz local')
    target = (root / relative).resolve()
    if root not in target.parents:
        raise ValueError('Destino fora da raiz local')
    return target


def _audio_seconds(path):
    with wave.open(str(path), 'rb') as audio:
        if not audio.getframerate() or not audio.getnframes():
            raise ValueError('Áudio vazio ou sem taxa válida')
        return audio.getnframes() / audio.getframerate()


def make_timeline(plan, narrative, script, root):
    """Verifica quadros e vincula texto exato; não presume alinhamento de fala."""
    validate_plan(plan, root)
    if plan.get('tempos') != 'PROVISORIOS_NAO_ALINHADOS':
        raise ValueError('A montagem exige tempos declarados provisórios')
    if sha256(script) != plan.get('roteiro_sha256'):
        raise ValueError('Roteiro não corresponde à prévia')
    if sha256(narrative) != plan.get('plano_origem_sha256'):
        raise ValueError('Dossiê não corresponde à prévia')
    document = json.loads(narrative.read_text(encoding='utf-8-sig'))
    text = script.read_text(encoding='utf-8-sig')
    words = re.findall(r'\S+', text)
    bound = bind_scene_words(document['scenes'], text)
    if len(bound) != len(plan['scenes']):
        raise ValueError('Número de cenas difere do dossiê')
    audio = _local_file(root, plan['audio'])
    seconds = _audio_seconds(audio)
    planned = plan['total_frames'] / plan['fps']
    if not math.isfinite(seconds) or planned < seconds or planned - seconds > 1 / plan['fps'] + 1e-7:
        raise ValueError('A linha do tempo deve cobrir o áudio com até um quadro de sobra')
    scenes = []
    for visual, item in zip(plan['scenes'], bound):
        if visual['scene_id'] != f"CENA_{item['n']:02d}":
            raise ValueError('Identidade ou ordem de cenas diverge do dossiê')
        # Scene times are already frame integers; verify they reflect the
        # provisional dossier within one frame, including its rounded end.
        for key, ms in [('start_frame', item['start']), ('end_frame', item['end'])]:
            if abs(visual[key] / plan['fps'] - ms / 1000) > 1 / plan['fps'] + 1e-7:
                raise ValueError('Quadros da cena diferem do dossiê provisório')
        caption = ' '.join(words[item['word_start']:item['word_end'] + 1])
        scenes.append({
            'scene_id': visual['scene_id'], 'asset': visual['asset'],
            'asset_sha256': visual['asset_sha256'], 'master_sha256': visual.get('master_sha256'),
            'estado_visual': visual['estado_visual'],
            'start_frame': visual['start_frame'], 'end_frame': visual['end_frame'],
            'transition': 'cut',
            'camera_motion': 'zoom_in_4pct' if visual['estado_visual'] == 'MASTER_APROVADO' else 'static',
            'subtitle': {'text': caption, 'word_start': item['word_start'], 'word_end': item['word_end'],
                         'start_frame': visual['start_frame'], 'end_frame': visual['end_frame'],
                         'status': 'PROVISORIA_NAO_ALINHADA'}
        })
    if ' '.join(s['subtitle']['text'] for s in scenes) != ' '.join(words):
        raise ValueError('Texto das legendas diverge do roteiro')
    return {'tipo': 'PREVIA_PROVISORIA', 'episodio': plan['episodio'],
            'fps': plan['fps'], 'largura': 1080, 'altura': 1920,
            'total_frames': plan['total_frames'], 'audio': plan['audio'],
            'audio_sha256': plan['audio_sha256'], 'audio_duracao_segundos': seconds,
            'roteiro_sha256': plan['roteiro_sha256'], 'plano_origem_sha256': plan['plano_origem_sha256'],
            'aviso': 'PRÉVIA DIAGNÓSTICA: imagens pendentes, legendas e tempos não alinhados; sem aprovação audiovisual.',
            'scenes': scenes}


def _property(parent, name, value):
    prop = ET.SubElement(parent, 'property', {'name': name})
    prop.text = str(value)
    return prop


def _caption_html(value):
    lines = textwrap.wrap(value, width=35, break_long_words=False, break_on_hyphens=False)
    content = '<br/>'.join(html.escape(line) for line in lines)
    return ('<html><body style="font-family:Sans Serif; font-size:48px; font-weight:600; '
            'color:#ffffff;"><p align="center">' + content + '</p></body></html>')


def _project_xml(timeline, root):
    total = timeline['total_frames']
    mlt = ET.Element('mlt', {'LC_NUMERIC': 'C', 'producer': 'tractor0', 'version': '7.41.0'})
    ET.SubElement(mlt, 'profile', {'description': 'Exempla vertical 1080x1920 30 fps',
                  'width': '1080', 'height': '1920', 'progressive': '1',
                  'sample_aspect_num': '1', 'sample_aspect_den': '1',
                  'display_aspect_num': '9', 'display_aspect_den': '16',
                  'frame_rate_num': '30', 'frame_rate_den': '1', 'colorspace': '709'})
    black = ET.SubElement(mlt, 'producer', {'id': 'black', 'in': '0', 'out': str(total - 1)})
    for k, v in [('mlt_service', 'color'), ('resource', '0x000000ff'), ('length', total),
                 ('mlt_image_format', 'rgba'), ('set.test_audio', 0)]:
        _property(black, k, v)
    bg = ET.SubElement(mlt, 'playlist', {'id': 'background'})
    ET.SubElement(bg, 'entry', {'producer': 'black', 'in': '0', 'out': str(total - 1)})
    for scene in timeline['scenes']:
        sid = scene['scene_id']
        length = scene['end_frame'] - scene['start_frame']
        producer = ET.SubElement(mlt, 'producer', {'id': sid, 'in': '0', 'out': str(length - 1)})
        for k, v in [('resource', _local_file(root, scene['asset']).as_posix()),
                     ('mlt_service', 'qimage'), ('length', length), ('ttl', 1),
                     ('eof', 'pause'), ('shotcut:caption', sid + ' — ' + scene['estado_visual'])]:
            _property(producer, k, v)
        if scene['camera_motion'] == 'zoom_in_4pct':
            filt = ET.SubElement(producer, 'filter', {'id': 'zoom_' + sid, 'in': '0', 'out': str(length - 1)})
            for k, v in [('mlt_service', 'affine'), ('shotcut:filter', 'affineSizePosition'),
                         ('transition.fill', 1), ('transition.distort', 0),
                         ('transition.halign', 'center'), ('transition.valign', 'middle'),
                         ('transition.rect', f'0=0 0 1080 1920 1;{length - 1}=-22 -38 1124 1996 1')]:
                _property(filt, k, v)
        filt = ET.SubElement(producer, 'filter', {'id': 'legenda_' + sid, 'in': '0', 'out': str(length - 1)})
        for k, v in [('mlt_service', 'qtext'), ('shotcut:filter', 'richText'),
                     ('geometry', '70 1500 940 260 1'), ('bgcolour', '0x000000b0'),
                     ('html', _caption_html(scene['subtitle']['text']))]:
            _property(filt, k, v)
    video = ET.SubElement(mlt, 'playlist', {'id': 'video_playlist'})
    _property(video, 'shotcut:video', 1)
    _property(video, 'shotcut:name', 'V1 — imagens e legendas provisórias')
    for scene in timeline['scenes']:
        length = scene['end_frame'] - scene['start_frame']
        ET.SubElement(video, 'entry', {'producer': scene['scene_id'], 'in': '0', 'out': str(length - 1)})
    audio = ET.SubElement(mlt, 'producer', {'id': 'narracao', 'in': '0', 'out': str(total - 1)})
    # avformat-novalidate does not probe duration or select streams. Declare
    # both explicitly so Shotcut shows an editable audio clip and MLT does not
    # silently substitute empty audio. The source is a verified mono WAV.
    for k, v in [('resource', _local_file(root, timeline['audio']).as_posix()),
                 ('mlt_service', 'avformat-novalidate'), ('length', total),
                 ('audio_index', 0), ('video_index', -1), ('eof', 'pause'),
                 ('seekable', 1), ('mute_on_pause', 0), ('shotcut:caption', 'Narração candidata')]:
        _property(audio, k, v)
    track = ET.SubElement(mlt, 'playlist', {'id': 'audio_playlist'})
    _property(track, 'shotcut:audio', 1)
    _property(track, 'shotcut:name', 'A1 — narração candidata')
    ET.SubElement(track, 'entry', {'producer': 'narracao', 'in': '0', 'out': str(total - 1)})
    tractor = ET.SubElement(mlt, 'tractor', {'id': 'tractor0', 'in': '0', 'out': str(total - 1)})
    _property(tractor, 'shotcut', 1)
    _property(tractor, 'shotcut:projectNote', timeline['aviso'])
    ET.SubElement(tractor, 'track', {'producer': 'background'})
    ET.SubElement(tractor, 'track', {'producer': 'video_playlist'})
    ET.SubElement(tractor, 'track', {'producer': 'audio_playlist', 'hide': 'video'})
    for index, service in [(1, 'qtblend'), (2, 'mix')]:
        transition = ET.SubElement(tractor, 'transition', {'id': 'transition_' + str(index)})
        for k, v in [('a_track', 0), ('b_track', index), ('mlt_service', service),
                     ('always_active', 1)]:
            _property(transition, k, v)
        if service == 'mix':
            _property(transition, 'sum', 1)
    ET.indent(mlt, space='  ')
    return ET.tostring(mlt, encoding='utf-8', xml_declaration=True)


def create_project(root, plan_relative, narrative_relative, script_relative, output_relative):
    """Gera linha do tempo e projeto sem substituir resultados existentes."""
    root = Path(root).resolve()
    plan_path = _local_file(root, plan_relative)
    narrative = _local_file(root, narrative_relative)
    script = _local_file(root, script_relative)
    output = _local_output(root, output_relative)
    plan = json.loads(plan_path.read_text(encoding='utf-8-sig'))
    timeline = make_timeline(plan, narrative, script, root)
    xml = _project_xml(timeline, root)
    output.mkdir(parents=True, exist_ok=True)
    plan_out, project_out = output / 'LINHA_DO_TEMPO_PROVISORIA.json', output / 'EPISODIO_PREVIA_SHOTCUT.mlt'
    if plan_out.exists() or project_out.exists():
        raise ValueError('Projeto ou linha do tempo já existem; não serão sobrescritos')
    with plan_out.open('x', encoding='utf-8', newline='\n') as handle:
        json.dump(timeline, handle, ensure_ascii=False, indent=2)
        handle.write('\n')
    with project_out.open('xb') as handle:
        handle.write(xml)
    return {'ok': True, 'tipo': 'PREVIA_PROVISORIA',
            'linha_do_tempo': str(plan_out), 'linha_sha256': sha256(plan_out),
            'projeto': str(project_out), 'projeto_sha256': sha256(project_out),
            'frames': timeline['total_frames'], 'audio_segundos': timeline['audio_duracao_segundos'],
            'lacunas': [s['scene_id'] for s in timeline['scenes'] if s['estado_visual'] == 'LACUNA'],
            'legendas': 'PROVISORIAS_NAO_ALINHADAS'}

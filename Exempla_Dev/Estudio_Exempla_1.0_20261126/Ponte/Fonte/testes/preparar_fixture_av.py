"""Constrói um portão audiovisual sintético. Não inicia modelos nem toca episódios reais."""
import json
import struct
import sys
import wave
import zlib
from pathlib import Path

here = Path(__file__).resolve()
mobile = here.parents[1]
root = mobile.parent
app = root / 'Distribuicao_Operacional'
sys.path.insert(0, str(app))
from controle_local_v21 import LocalCore
from pipeline_runtime import digest, fingerprint

episode = sys.argv[1]
if not episode.startswith('EP_FIXTURE_PONTE_') or not episode.replace('_', '').isalnum():
    raise ValueError('Nome de fixture inválido.')
base = mobile / 'Ensaios' / episode
data, folder = base / 'Estado', base / 'Episodio'
data.mkdir(parents=True, exist_ok=False)
folder.mkdir()
(data / 'pipeline_config.json').write_text(json.dumps({'episodes': {
    episode: {'episode_dir': str(folder.relative_to(root)), 'kind': 'TEST_FIXTURE'}
}}), encoding='utf8')
core = LocalCore(data, root)
core.criar(episode, 'SIMULAÇÃO AUDIOVISUAL', 'FIXTURE_SINTETICA')

def file(name, value):
    p = folder / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(value)
    return p

def png(rgb):
    def chunk(name, value):
        return struct.pack('>I', len(value)) + name + value + struct.pack('>I', zlib.crc32(name + value))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 2, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress((b'\x00' + bytes(rgb) * 2) * 2)) + chunk(b'IEND', b''))

def artifact(kind, p, status='CANDIDATO'):
    core.registrar_artefato(episode, kind, str(p.relative_to(root)), status, digest(p))

script = file('roteiro.txt', b'SIMULACAO DE ROTEIRO AUDIOVISUAL')
artifact('ROTEIRO_CANDIDATO', script)
core.transicionar(episode, 'ROTEIRO_AGUARDANDO_RENATO')
core.aprovar(episode, 'SCRIPT_APPROVAL', 'APROVADO', 'SIMULACAO DE GATE 1, NAO E DECISAO REAL',
             fingerprint(core.snapshot(episode, 'SCRIPT_APPROVAL')))
core.transicionar(episode, 'ROTEIRO_APROVADO')
audio = folder / 'audio.wav'
with wave.open(str(audio), 'wb') as out:
    out.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
    out.writeframes(b'\x01\x00' * 16000)
sheet = file('prancha.png', png((30, 100, 150)))
dossier = file('dossie.md', b'DOSSIE SINTETICO')
artifact('AUDIO', audio)
core.registrar_auditoria(episode, 'AUDIO', 'LOCAL', 'APROVADA', digest(audio), 'TECNICA_LOCAL',
                         observacao='FIXTURE: integridade WAV; nao e escuta humana.')
artifact('CONTACT_SHEET', sheet)
artifact('DOSSIER_PRODUCAO', dossier)
job = folder / 'job'
job.mkdir()
(job / 'job.json').write_text('{"escopo":"FIXTURE_SINTETICA"}', encoding='utf8')
frames, selections, states = [], {}, {}
for i in range(1, 4):
    ident = 'P%02d' % i
    master = job / (ident + '.png')
    master.write_bytes(png((i * 50, i * 40, i * 30)))
    checksum = digest(master)
    artifact('IMAGEM_CENA_%02d_MASTER' % i, master, 'APROVADO')
    frames.append({'quadro': ident, 'master_sha256': checksum, 'problemas': []})
    selections[ident] = {'tentativa': 1, 'master_sha256': checksum}
    states[ident] = {'selecionada': 1, 'tentativas': {'1': {
        'master': master.name, 'master_sha256': checksum, 'status': 'CONCLUIDA'}}}
review = {'origem': 'USUARIO', 'resultado': 'APROVADA', 'declaracao': 'SIMULACAO - NAO E APROVACAO HUMANA',
          'escopo': 'FIXTURE_SINTETICA', 'contact_sheet_sha256': digest(sheet), 'avaliacoes': frames}
review_path = job / 'revisao_sintetica.json'
review_path.write_text(json.dumps(review), encoding='utf8')
approval = {'origem': 'USUARIO', 'resultado': 'APROVADA', 'declaracao': review['declaracao'],
            'contact_sheet_sha256': digest(sheet), 'revisao_sha256': digest(review_path), 'selecao': selections}
state = {'job_sha256': digest(job / 'job.json'), 'quadros': states,
         'aprovacoes_visuais': [approval], 'auditorias_visuais': []}
(job / 'estado.json').write_text(json.dumps(state), encoding='utf8')
for step in ('AUDIO_CANDIDATO', 'DECUPAGEM_CONSOLIDADA', 'VISUAL_EM_PRODUCAO',
             'AUDITORIA_VISUAL_LOCAL', 'AGUARDANDO_APROVACAO_AV'):
    core.transicionar(episode, step)
core.vincular_visual(episode, digest(sheet), [x['master_sha256'] for x in frames],
                     str(review_path.relative_to(root)), digest(review_path), 'REVISAO_VISUAL',
                     str(job.relative_to(root)))
print(json.dumps({'estado': str(data), 'episodio': episode, 'escopo': 'FIXTURE_SINTETICA'}))

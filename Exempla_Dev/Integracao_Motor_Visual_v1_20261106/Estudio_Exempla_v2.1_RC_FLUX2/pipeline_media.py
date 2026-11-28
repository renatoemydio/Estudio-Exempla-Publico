"""CPU-only media and identity checks; never estimate word times from text."""
import argparse
import array
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import textwrap
import unicodedata
import wave
from pipeline_runtime import Problem, atomic_json, digest


def normalized(text):
    return ''.join(c.lower() for c in unicodedata.normalize('NFKC', text) if c.isalnum())


def bind_scene_words(scenes,script):
    """Bind exact narrative excerpts to words, without assigning any times."""
    words=re.findall(r'\S+',script)
    cursor=0; result=[]
    for scene in scenes:
        if 'word_start' in scene and 'word_end' in scene:
            first,last=scene['word_start'],scene['word_end']
            if first!=cursor or not first<=last<len(words):
                raise Problem('FAIXAS_PALAVRAS_INVALIDAS','Faixas de cenas devem cobrir o roteiro em ordem.')
        else:
            excerpt=re.findall(r'\S+',scene.get('narr',''))
            if not excerpt or cursor+len(excerpt)>len(words) or [normalized(w) for w in excerpt]!=[
                    normalized(w) for w in words[cursor:cursor+len(excerpt)]]:
                raise Problem('DECUPAGEM_FAIXAS_AMBIGUAS',
                    'Trecho não determina faixa inequívoca; conservar o dossiê e explicitar a divisão visual.')
            first,last=cursor,cursor+len(excerpt)-1
        bound=dict(scene,word_start=first,word_end=last)
        if scene.get('end',0)-scene.get('start',0)>3500 and scene.get('function'):
            bound.setdefault('long_function',scene['function'])
        result.append(bound); cursor=last+1
    if cursor!=len(words):
        raise Problem('DECUPAGEM_ROTEIRO_INCOMPLETA','Há palavras do roteiro fora da decupagem.')
    return result


def verify_png(path, master=False):
    from PIL import Image
    with Image.open(path) as img:
        img.verify()
    with Image.open(path) as img:
        img.load()
        if img.format != 'PNG' or img.mode != 'RGB' or img.width * 16 != img.height * 9:
            raise Problem('IMAGEM_INVALIDA', 'Exige PNG RGB vertical 9:16.', evidence=str(path))
        if master and img.size != (2160, 3840):
            raise Problem('MASTER_DIMENSOES', 'Master deve medir 2160×3840.')
        return dict(width=img.width, height=img.height, mode=img.mode, format=img.format,
                    sha256=digest(path), bytes=Path(path).stat().st_size)


def master(source, target):
    from PIL import Image
    info = verify_png(source)
    target = Path(target)
    if target.exists():
        raise Problem('CONFLITO_MASTER', 'Não substituir um master existente sem revisão.', human=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as img:
        img.resize((2160, 3840), Image.Resampling.LANCZOS).save(target, format='PNG')
    result = verify_png(target, True)
    result.update(origem=info, metodo='Pillow LANCZOS CPU', geracao_nativa=False,
                  revisar_tamanho=result['bytes'] < 2_000_000)
    return result


def contact_sheet(sources, target):
    from PIL import Image, ImageDraw
    if not sources:
        raise Problem('SEM_MASTERS', 'Contact sheet exige todos os masters aprovados.')
    hashes = []
    for numero, source in enumerate(sources, 1):
        rotulo = re.search(r'(?i)(?:^|_)cena[-_](\d+)(?:_|\.)', Path(source).name)
        if rotulo and int(rotulo[1]) != numero:
            raise Problem('ORDEM_DAS_CENAS', 'A numeração do master diverge da posição na prancha.', evidence=str(source))
        hashes.append(verify_png(source, True)['sha256'])
    if len(hashes) != len(set(hashes)):
        raise Problem('MASTER_DUPLICADO', 'Masters byte-idênticos em cenas distintas exigem revisão.')
    columns, width, height, label = min(4, len(sources)), 216, 384, 30
    rows = (len(sources) + columns - 1) // columns
    board = Image.new('RGB', (columns * width, rows * (height + label)), '#eeeeea')
    draw = ImageDraw.Draw(board)
    for i, source in enumerate(sources):
        x, y = (i % columns) * width, (i // columns) * (height + label)
        with Image.open(source) as img:
            board.paste(img.resize((width, height), Image.Resampling.LANCZOS), (x, y + label))
        draw.text((x + 8, y + 8), f'CENA {i + 1:02d}', fill='#202020')
    target = Path(target)
    if target.exists():
        raise Problem('CONFLITO_CONTACT_SHEET', 'Contact sheet existente exige nova revisão.', human=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    board.save(target, 'PNG')
    with Image.open(target) as img:
        img.verify()
    return dict(ordem=[str(Path(x).name) for x in sources], hashes=hashes,
                sha256=digest(target), criacao='derivado_dos_masters_persistidos')


def pcm_silences(path, minimum_ms=150, threshold_db=-40):
    """Measure sustained silence from the same 16 kHz PCM submitted to Whisper."""
    with wave.open(str(path), 'rb') as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, 16000):
            raise Problem('PCM_ALINHAMENTO_INVALIDO', 'Exige PCM mono de 16 bits a 16 kHz.')
        samples = array.array('h')
        samples.frombytes(source.readframes(source.getnframes()))
        if sys.byteorder != 'little':
            samples.byteswap()
        rate = source.getframerate()
    if not samples:
        raise Problem('PCM_ALINHAMENTO_INVALIDO', 'O PCM de alinhamento está vazio.')
    threshold = int(32767 * 10 ** (threshold_db / 20))
    minimum = rate * minimum_ms / 1000
    spans, begin = [], None
    for index, sample in enumerate(samples):
        if abs(sample) <= threshold:
            if begin is None:
                begin = index
        elif begin is not None:
            if index - begin >= minimum:
                spans.append((round(begin * 1000 / rate), round(index * 1000 / rate)))
            begin = None
    if begin is not None and len(samples) - begin >= minimum:
        spans.append((round(begin * 1000 / rate), round(len(samples) * 1000 / rate)))
    return spans, round(len(samples) * 1000 / rate)


def _dtw_words(script, raw, audio_duration_ms, silences):
    """DTW points are approximate token instants, not measured word edges.

    Estimate adjacent word edges halfway between their closest points; use the
    measured silence edges where a sustained pause separates those points.
    Refuse ambiguity rather than substituting Whisper's unrelated offsets.
    """
    if silences is None:
        raise Problem('SILENCIO_NAO_MEDIDO', 'DTW exige as pausas medidas no PCM submetido.', human=True)
    previous_end = 0
    for span in silences:
        if (len(span) != 2 or not all(type(x) is int for x in span) or
                not 0 <= span[0] < span[1] <= audio_duration_ms or span[0] < previous_end):
            raise Problem('SILENCIO_INVALIDO', 'Pausas fora da duração ou em ordem inválida.')
        previous_end = span[1]
    words = re.findall(r'\S+', script)
    tokens = []
    for segment in raw.get('transcription', []):
        for token in segment.get('tokens', []):
            text = token.get('text', '')
            if not text or text.startswith(('[', '<|')) or not normalized(text):
                continue
            point = token.get('t_dtw')
            if type(point) is not int or not 0 <= point * 10 <= audio_duration_ms:
                raise Problem('DTW_AUSENTE_OU_INVALIDO', 'Token sem ponto DTW utilizável.', human=True)
            point *= 10  # whisper.cpp uses 10 ms units for its token timestamps.
            if tokens and point < tokens[-1][1]:
                raise Problem('DTW_FORA_DE_ORDEM', 'Pontos DTW fora de ordem.', human=True)
            if any(start < point < end for start, end in silences):
                raise Problem('DTW_EM_SILENCIO', 'Ponto de palavra dentro de silêncio medido.', human=True)
            tokens.append((normalized(text), point))
    if not tokens:
        raise Problem('DTW_AUSENTE_OU_INVALIDO', 'Whisper não retornou pontos DTW lexicais.', human=True)
    if ''.join(t[0] for t in tokens) != normalized(script):
        raise Problem('AUDIO_DIVERGE_ROTEIRO', 'Transcrição acústica difere do roteiro.', human=True)
    anchors, index = [], 0
    for word in words:
        required = len(normalized(word))
        if not required:
            raise Problem('PALAVRA_SEM_LETRAS', 'Palavra sem conteúdo lexical exige revisão.', human=True)
        count, points = 0, []
        while count < required and index < len(tokens):
            token, point = tokens[index]
            count += len(token)
            if count > required:
                raise Problem('OFFSET_NAO_RESOLVE_PALAVRAS', 'Token abrange mais de uma palavra.', human=True)
            points.append(point)
            index += 1
        if count != required:
            raise Problem('PALAVRA_SEM_OFFSET', 'Palavra sem pontos DTW.', human=True)
        anchors.append(points)
    boundaries = []
    for left, right in zip(anchors, anchors[1:]):
        low, high = left[-1], right[0]
        if low >= high:
            raise Problem('DTW_LIMITE_AMBIGUO', 'Palavras vizinhas não têm pontos separáveis.', human=True)
        pauses = [(a, b) for a, b in silences if low <= a and b <= high]
        if pauses:
            boundaries.append(max(pauses, key=lambda x: x[1] - x[0]))
        else:
            midpoint = (low + high) // 2
            boundaries.append((midpoint, midpoint))
    start = max([end for _, end in silences if end <= anchors[0][0]] or [0])
    finish = min([begin for begin, _ in silences if begin >= anchors[-1][-1]] or [audio_duration_ms])
    result = []
    for i, word in enumerate(words):
        begin = start if i == 0 else boundaries[i-1][1]
        end = finish if i == len(words)-1 else boundaries[i][0]
        if not 0 <= begin < end <= audio_duration_ms:
            raise Problem('DTW_LIMITE_AMBIGUO', 'Limite estimado sem duração válida.', human=True)
        result.append(dict(text=word, start=begin, end=end, pontos_dtw_ms=anchors[i],
                           limites_estimados=True))
    return result


def align_words(script, raw, audio_duration_ms, silences=None, require_dtw=False):
    """Use DTW when present; legacy offsets are only retained for old callers."""
    has_dtw = any('t_dtw' in token for segment in raw.get('transcription', [])
                  for token in segment.get('tokens', [])
                  if normalized(token.get('text', '')) and not token.get('text', '').startswith(('[', '<|')))
    if has_dtw or (require_dtw and raw.get('provenance') != 'TEST_FIXTURE'):
        return _dtw_words(script, raw, audio_duration_ms, silences)
    words = re.findall(r'\S+', script)
    tokens = []
    for segment in raw.get('transcription', []):
        for token in segment.get('tokens', []):
            text = token.get('text', '')
            if not text or text.startswith('[_') or text.startswith('<|') or text.startswith('['):
                continue
            offset = token.get('offsets')
            if not isinstance(offset, dict) or not all(isinstance(offset.get(k), (int,float))
                                                      for k in ('from','to')):
                raise Problem('TIMESTAMPS_PALAVRAS_AUSENTES', 'Tokens sem offsets acústicos confiáveis.')
            tokens.append(dict(text=text, start=int(offset['from']), end=int(offset['to'])))
    if not tokens:
        # Explicit per-word fixtures and other word aligners must carry provenance.
        if raw.get('provenance') not in ('TEST_FIXTURE', 'AUDIO_WORD_ALIGNMENT'):
            raise Problem('ALINHAMENTO_SEM_PALAVRAS', 'Whisper não retornou tokens de palavras.')
        tokens = [dict(text=x['text'], start=x['start'], end=x['end']) for x in raw.get('words', [])]
    source = ''.join(normalized(x['text']) for x in tokens)
    expected = ''.join(normalized(x) for x in words)
    if not source or source != expected:
        raise Problem('AUDIO_DIVERGE_ROTEIRO', 'Transcrição acústica difere do roteiro; não fabricar alinhamento.',
                      evidence={'roteiro': expected, 'transcricao': source}, human=True)
    result, pos, cumulative = [], 0, 0
    spans = []
    previous = 0
    for token in tokens:
        if not 0 <= token['start'] <= token['end'] <= audio_duration_ms or token['start'] < previous:
            raise Problem('TIMESTAMPS_INVALIDOS', 'Offsets acústicos fora da duração ou ordem.')
        previous = token['start']
        n = len(normalized(token['text']))
        if n:
            spans.append((cumulative, cumulative+n, token['start'], token['end']))
            cumulative += n
    for word in words:
        length = len(normalized(word))
        matches = [x for x in spans if x[0] < pos+length and x[1] > pos]
        if not matches:
            raise Problem('PALAVRA_SEM_OFFSET', 'Não há offset acústico de ' + word)
        result.append(dict(text=word, start=matches[0][2], end=matches[-1][3]))
        pos += length
    # A BPE token spanning two words cannot supply separate word boundaries.
    for a,b in zip(result, result[1:]):
        if a['end'] > b['start']:
            raise Problem('OFFSET_NAO_RESOLVE_PALAVRAS', 'Whisper retornou unidade maior que uma palavra; alinhar melhor.')
    return result


def timestamp(ms):
    ms = int(ms)
    return f'{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}'


def subtitle_lines(words):
    text = ' '.join(x['text'] for x in words)
    if len(text) <= 34:
        return [text]
    if len(text) > 48:
        return None
    choices = []
    for i in range(1,len(words)):
        a = ' '.join(x['text'] for x in words[:i])
        b = ' '.join(x['text'] for x in words[i:])
        if max(len(a),len(b)) <= 34:
            choices.append((abs(len(a)-len(b)), [a,b]))
    return min(choices, default=(0,None))[1]


def make_srt(words):
    if not words:
        raise Problem('SRT_SEM_PALAVRAS', 'Não gerar SRT vazio.')
    # Dynamic programming finds blocks using actual acoustic offsets first.
    # Hard constraints remain hard; no padding speech times to fit numbers.
    n = len(words)
    best = {n: (0, [])}
    for i in range(n-1,-1,-1):
        candidates = []
        for j in range(i+1,min(n,i+8)+1):
            block = words[i:j]
            lines = subtitle_lines(block)
            duration = (block[-1]['end'] - block[0]['start'])/1000
            if not lines or duration <= 0 or duration > 3.5 or j not in best:
                continue
            cps = len(' '.join(lines))/duration
            if cps > 20:
                continue
            penalty = (3 if len(block)<2 else 0) + (2 if duration<0.8 else 0)
            penalty += abs(duration-1.8) + (1 if duration>3.2 else 0) + max(0,cps-17)
            # Prefer a boundary at a measured pause; retain a readable solution
            # when an isolated short word makes a strict split impossible.
            penalty += 5 * sum(1 for a,b in zip(block,block[1:]) if b['start']-a['end'] >= 300)
            if re.search(r'[.!?;:,]$',block[-1]['text']):
                penalty -= .5
            cost = penalty + best[j][0]
            candidates.append((cost,[dict(start=block[0]['start'],end=block[-1]['end'],
                                           lines=lines, cps=round(cps,2))]+best[j][1]))
        if candidates:
            best[i] = min(candidates, key=lambda x:x[0])
    if 0 not in best:
        raise Problem('SRT_ILEGIVEL', 'Não foi possível cumprir limites sem inventar tempos.', human=True)
    cues = best[0][1]
    for a,b in zip(cues,cues[1:]):
        if a['end']>b['start']:
            raise Problem('SRT_SOBREPOSTO', 'Offsets produzem legendas sobrepostas.')
    output = '\n\n'.join(str(i+1)+'\n'+timestamp(x['start'])+' --> '+timestamp(x['end'])+'\n'+
                         '\n'.join(x['lines']) for i,x in enumerate(cues))+'\n'
    if normalized(' '.join(' '.join(x['lines']) for x in cues)) != normalized(' '.join(x['text'] for x in words)):
        raise Problem('SRT_DIVERGENTE', 'SRT não preserva as palavras alinhadas.')
    return output, cues


def validate_candidate_srt(text, words):
    """Confere um SRT editorial explícito contra palavras e limites acústicos.

    Aceita pequenas margens sobre os limites estimados, sem inferir tempos do
    texto. Não registra escuta humana nem altera o áudio ou as decisões.
    """
    if not isinstance(text,str) or not words:
        raise Problem('SRT_CANDIDATO_INVALIDO','SRT ou alinhamento ausente.',human=True)
    timing=re.compile(r'^(\d{2,}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2,}):(\d{2}):(\d{2}),(\d{3})$')
    def milliseconds(parts):
        h,m,s,ms=map(int,parts)
        if m>=60 or s>=60:raise Problem('SRT_CANDIDATO_INVALIDO','Tempo SRT inválido.',human=True)
        return ((h*60+m)*60+s)*1000+ms
    blocks=re.split(r'\n[ \t]*\n',text.replace('\r\n','\n').strip())
    cues=[];cursor=0;previous=0
    for number,block in enumerate(blocks,1):
        lines=block.split('\n')
        match=timing.fullmatch(lines[1]) if len(lines)>=3 else None
        content=lines[2:]
        if lines[0]!=str(number) or not match or not 1<=len(content)<=2 or any(not x or x!=x.strip() for x in content):
            raise Problem('SRT_CANDIDATO_INVALIDO','Bloco SRT inválido ou com três linhas.',human=True)
        start=milliseconds(match.groups()[:4]);end=milliseconds(match.groups()[4:])
        parts=' '.join(content).split()
        if not parts or len(parts)>8 or cursor+len(parts)>len(words):
            raise Problem('SRT_CANDIDATO_INVALIDO','Quantidade de palavras por bloco inválida.',human=True)
        bound=words[cursor:cursor+len(parts)]
        if parts!=[x['text'] for x in bound]:
            raise Problem('SRT_CANDIDATO_TEXTO_DIVERGENTE','SRT não preserva palavras e pontuação do roteiro.',human=True)
        next_start=words[cursor+len(parts)]['start'] if cursor+len(parts)<len(words) else bound[-1]['end']+350
        if (start<previous or end<=start or end-start>3500 or
            not bound[0]['start']-150<=start<=bound[0]['start']+150 or
            not bound[-1]['end']-150<=end<=min(bound[-1]['end']+350,next_start)):
            raise Problem('SRT_CANDIDATO_TEMPO_DIVERGENTE','Tempo fora dos limites acústicos ou sobreposto.',human=True)
        duration=(end-start)/1000
        cps=len(' '.join(content))/duration
        if max(map(len,content))>34 or (len(content)==2 and len(' '.join(content))>48) or cps>20:
            raise Problem('SRT_CANDIDATO_ILEGIVEL','SRT ultrapassa limites de linhas ou leitura.',human=True)
        cues.append(dict(start=start,end=end,lines=content,cps=round(cps,2)))
        previous=end;cursor+=len(parts)
    if cursor!=len(words):
        raise Problem('SRT_CANDIDATO_TEXTO_DIVERGENTE','SRT omite palavras do roteiro.',human=True)
    return cues


def real_map(scenes, words, duration_ms):
    """Scene ranges cover measured audio; word boundaries may be estimates."""
    if not scenes:
        raise Problem('MAPA_SEM_CENAS','O mapa não possui cenas.')
    result, boundaries = [], [0]
    last_word = -1
    for i,scene in enumerate(scenes):
        first, last = scene.get('word_start'), scene.get('word_end')
        if (not isinstance(first,int) or not isinstance(last,int) or
            first != last_word+1 or not first <= last < len(words)):
            raise Problem('MAPA_PALAVRAS_INVALIDO', 'Definir faixas contíguas de palavras para cada cena.')
        if i:
            boundaries.append(words[first]['start'])
        last_word = last
    if last_word != len(words)-1:
        raise Problem('MAPA_INCOMPLETO','Últimas palavras sem cobertura visual.')
    boundaries.append(duration_ms)
    for i,scene in enumerate(scenes):
        start,end = boundaries[i:i+2]
        if end <= start:
            raise Problem('CENA_SEM_DURACAO','Cenas não podem ter duração zero.')
        if end-start >3500 and not scene.get('long_function'):
            raise Problem('CENA_LONGA_SEM_FUNCAO','Cena acima de 3,5s exige função identificada.')
        if end-start >5000 and not scene.get('deliberate_exception'):
            raise Problem('CENA_LONGA_SEM_EXCECAO','Cena acima de 5s exige exceção deliberada.')
        result.append({**scene,'start_real_ms':start,'end_real_ms':end,
                       'narracao_real':' '.join(x['text'] for x in words[scene['word_start']:scene['word_end']+1])})
    return result


def candidate_real_map(value, words, duration_ms, approved):
    """Validate an explicitly chosen shot map without granting its approval.

    `approved` maps each frame ID to its already verified hash and prompt.
    The caller must verify the files and the audio/script/SRT provenance first.
    """
    shots = value.get('planos')
    if (value.get('schema') != 'EXEMPLA_MAPA_MONTAGEM_CANDIDATO_V1' or
            value.get('estado') != 'CANDIDATO_PARA_REVISAO_HUMANA' or
            value.get('duracao_audio_ms') != duration_ms or
            not isinstance(shots, list) or not 1 <= len(shots) <= 150):
        raise Problem('MAPA_CANDIDATO_INVALIDO', 'Identidade, duração ou lista de planos inválida.', human=True)
    if not isinstance(words, list) or not words:
        raise Problem('MAPA_PALAVRAS_INVALIDO', 'Alinhamento de palavras ausente.', human=True)
    result, cursor, previous_end, used = [], 0, 0, set()
    for index, shot in enumerate(shots, 1):
        start, end = shot.get('inicio_ms'), shot.get('fim_ms')
        indexes = shot.get('palavras_indices')
        frame = shot.get('quadro')
        expected = approved.get(frame)
        if (shot.get('n') != index or type(start) is not int or type(end) is not int or
                start != previous_end or end <= start or shot.get('duracao_ms') != end-start or
                not isinstance(indexes, list) or not indexes or
                any(type(i) is not int for i in indexes) or
                indexes != list(range(cursor, cursor+len(indexes))) or indexes[-1] >= len(words)):
            raise Problem('MAPA_CANDIDATO_INTERVALO_INVALIDO', 'Planos ou palavras não são contíguos.', human=True)
        if (not expected or shot.get('master_sha256') != expected['sha256'] or
                shot.get('master') != expected['path'] or shot.get('prompt') != expected['prompt']):
            raise Problem('MAPA_CANDIDATO_MASTER_DIVERGENTE', 'Master ou prompt não corresponde à sequência aprovada.', human=True)
        segment = words[cursor:cursor+len(indexes)]
        narration = ' '.join(item['text'] for item in segment)
        if (shot.get('trecho_narrado') != narration or segment[0]['start'] < start or
                segment[-1]['end'] > end):
            raise Problem('MAPA_CANDIDATO_FALA_DIVERGENTE', 'Fala ou tempo não corresponde ao alinhamento.', human=True)
        if any(not isinstance(shot.get(k), str) or not shot[k].strip() for k in
               ('acao', 'funcao_candidata', 'continuidade')):
            raise Problem('MAPA_CANDIDATO_INCOMPLETO', 'Plano sem ação, função ou continuidade.', human=True)
        if end-start > 5000:
            raise Problem('MAPA_CANDIDATO_DURACAO_EXCEPCIONAL', 'Plano acima de cinco segundos exige revisão explícita.', human=True)
        result.append({'n': index, 'quadro': frame, 'master': shot['master'],
            'master_sha256': shot['master_sha256'], 'start_real_ms': start, 'end_real_ms': end,
            'narracao_real': narration, 'action': frame + ' — ' + shot['acao'],
            'function': shot['funcao_candidata'], 'prompt': shot['prompt'],
            'continuity': shot['continuidade']})
        cursor += len(indexes); previous_end = end; used.add(frame)
    if cursor != len(words) or previous_end != duration_ms or used != set(approved):
        raise Problem('MAPA_CANDIDATO_INCOMPLETO', 'Planos não cobrem áudio, palavras ou todos os masters.', human=True)
    return result


def update_candidate_dossier_map(text, mapped, duration_ms):
    """Update only shot timings while preserving the explicit v5.5 columns."""
    headings=list(re.finditer(r'(?m)^(#{1,6})[^\n]*Mapa de Montagem[^\n]*\n',text))
    if len(headings)!=1:
        raise Problem('SECAO_MAPA_AMBIGUA','Dossiê deve ter uma seção inequívoca para o Mapa de Montagem.')
    match=headings[0];level=len(match.group(1))
    following=re.search(r'(?m)^#{1,'+str(level)+r'}\s',text[match.end():])
    end=match.end()+following.start() if following else len(text)
    section=text[match.end():end];lines=section.splitlines(keepends=True)
    expected=['Plano','Quadro','Trecho narrado','Início','Fim','Duração','Ação','Função',
              'Personagens e objetos','Movimento','Prompt específico','Continuidade']
    headers=[i for i,line in enumerate(lines) if line.startswith('|') and
             [x.strip() for x in line.strip().strip('|').split('|')]==expected]
    if len(headers)!=1:
        raise Problem('MAPA_DOSSIE_COLUNAS_DIVERGENTES','O mapa deve preservar todas as colunas v5.5.',human=True)
    start=headers[0]+2;found=0
    for i,item in enumerate(mapped):
        pos=start+i
        if pos>=len(lines) or not lines[pos].startswith('|'):
            raise Problem('MAPA_DOSSIE_PLANOS_DIVERGENTES','Quantidade de planos no dossiê diverge.',human=True)
        cells=[x.strip() for x in lines[pos].strip().strip('|').split('|')]
        if (len(cells)!=len(expected) or cells[0]!=str(item['n']) or cells[1]!=item['quadro'] or
                cells[2]!=item['narracao_real'] or cells[6]!=item['action'].split(' — ',1)[-1] or
                cells[7]!=item['function'] or not cells[8] or not cells[9] or
                cells[10]!=item['prompt'] or cells[11]!=item['continuity']):
            raise Problem('MAPA_DOSSIE_CONTEUDO_DIVERGENTE','Plano ou conteúdo do dossiê diverge do mapa conferido.',human=True)
        cells[3]=f"{item['start_real_ms']/1000:.3f}"
        cells[4]=f"{item['end_real_ms']/1000:.3f}"
        cells[5]=f"{(item['end_real_ms']-item['start_real_ms'])/1000:.3f}"
        lines[pos]='| '+' | '.join(cells)+' |\n';found+=1
    if found!=len(mapped) or (start+found<len(lines) and lines[start+found].startswith('|')):
        raise Problem('MAPA_DOSSIE_PLANOS_DIVERGENTES','Quantidade de planos no dossiê diverge.',human=True)
    if not mapped or mapped[-1]['end_real_ms']!=duration_ms:
        raise Problem('MAPA_DOSSIE_DURACAO_DIVERGENTE','Mapa não cobre o áudio medido.',human=True)
    return text[:match.end()]+''.join(lines)+text[end:]


def update_dossier_map(text,mapped,duration_ms):
    headings=list(re.finditer(r'(?m)^(#{1,6})[^\n]*(?:Mapa de Montagem|Mapa de montagem)[^\n]*\n',text))
    if len(headings)!=1:
        raise Problem('SECAO_MAPA_AMBIGUA','Dossiê deve ter uma seção inequívoca para o Mapa de Montagem.')
    match=headings[0]
    level=len(match.group(1))
    following=re.search(r'(?m)^#{1,'+str(level)+r'}\s',text[match.end():])
    end=match.end()+following.start() if following else len(text)
    replacement=match.group(0)+'\nTempos derivados do alinhamento acústico do MP3; duração medida: '+str(duration_ms)+' ms. Limites de palavras estimados requerem conferência auditiva.\n\n'
    replacement+='| Cena | Início ms | Fim ms | Trecho narrado | Ação | Função | Prompt canônico | Continuidade |\n'
    replacement+='|---|---:|---:|---|---|---|---|---|\n'
    replacement+='\n'.join('| '+' | '.join(str(v).replace('|','/').replace('\n',' ') for v in (
        s['n'],s['start_real_ms'],s['end_real_ms'],s['narracao_real'],s['action'],s['function'],s.get('prompt',''),s['continuity']))+' |' for s in mapped)
    return text[:match.start()]+replacement+'\n\n'+text[end:]


def inventory(root, excluded=('99_Work','07_Final')):
    root = Path(root).resolve()
    result = []
    for p in sorted(root.rglob('*')):
        if p.is_file() and not any(x in p.relative_to(root).parts for x in excluded):
            if p.name.endswith(('_Manifesto.json','_Inventario.json')):
                continue  # no self-referential hash; explicitly stated in manifest
            if root not in p.resolve().parents:
                raise Problem('INVENTARIO_LINK_EXTERNO','Link externo na árvore canônica.')
            result.append(dict(path=p.relative_to(root).as_posix(),bytes=p.stat().st_size,sha256=digest(p)))
    return result


if __name__ == '__main__':
    # Called only with a request file in the authorized episode by the approved
    # preinstalled image Python. No model or GPU imports are performed.
    parser = argparse.ArgumentParser()
    parser.add_argument('request')
    args = parser.parse_args()
    request = json.loads(Path(args.request).read_text(encoding='utf-8'))
    if request['operation'] == 'master':
        result = master(request['source'],request['target'])
    elif request['operation'] == 'contact':
        result = contact_sheet(request['sources'],request['target'])
    elif request['operation'] == 'verify':
        result = verify_png(request['source'], request.get('master',False))
    else:
        raise ValueError('Operação de imagem desconhecida.')
    atomic_json(request['result'], result)

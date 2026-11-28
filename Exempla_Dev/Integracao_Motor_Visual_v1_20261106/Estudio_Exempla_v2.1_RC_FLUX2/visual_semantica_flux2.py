"""Interpretação conservadora dos achados semânticos; não é aprovação humana.

O modelo observa imagens; este módulo confere se cada juízo tem evidência e
um vínculo com critérios explícitos do quadro. A ausência de critérios ou a
incerteza não vira aprovação nem reprovação automática.
"""
import re,unicodedata

TIPOS = ('CONFORME', 'CONTRADICAO', 'ESSENCIAL_AUSENTE', 'VARIACAO_ESTETICA',
         'SECUNDARIO_IRRELEVANTE', 'FORA_ENQUADRAMENTO',
         'MOVIMENTO_NAO_SOLICITADO', 'DEFORMACAO_GRAVE', 'INDETERMINADO')
REGRAS = ('ESSENCIAL_VISIVEL', 'PODE_FICAR_FORA', 'SECUNDARIO')


def _normal(text):
    return ' '.join(text.casefold().split())


def _inconsistent_label(kind, evidence):
    """Revisa automaticamente só sinais explícitos; dúvidas não viram aprovação."""
    value=unicodedata.normalize('NFKD',evidence.casefold()).encode('ascii','ignore').decode()
    negated_absence=bool(re.search(r'\bnao\s+(?:esta\s+)?ausente\b',value))
    normalized=re.sub(r'\bnao\s+(?:esta\s+)?ausente\b','presente',value)
    negative=bool(re.search(r'\b(?:nao|nem|nunca|sem|ausente|ausencia|falta|nenhum|nenhuma|inexistente|invisivel|not|never|without|absent|missing)\b',normalized))
    # "no ônibus" é português afirmativo; aceitar "no" em inglês apenas
    # em construções explícitas como "no umbrella visible".
    negative=negative or bool(re.search(r'\bno\s+(?:[a-z0-9-]+\s+){1,6}(?:visible|seen|shown)\b',normalized))
    positive=negated_absence or bool(re.search(r'\b(?:esta|e|is)\s+(?:claramente\s+)?(?:presente|visivel|visible)\b',normalized))
    if kind=='CONFORME' and negative:return True
    if kind in ('ESSENCIAL_AUSENTE','CONTRADICAO') and (not negative or positive):return True
    return False


def criterios(frame):
    prompt = frame.get('prompt')
    values = frame.get('criterios_auditoria', [])
    if not isinstance(prompt, str) or not isinstance(values, list):
        raise ValueError('Prompt ou critérios semânticos inválidos')
    by_text = {}
    for value in values:
        if (not isinstance(value, dict) or set(value) != {'trecho', 'regra'} or
            not isinstance(value['trecho'], str) or not value['trecho'].strip() or
            value['regra'] not in REGRAS):
            raise ValueError('Critério semântico inválido')
        key = _normal(value['trecho'])
        if key not in _normal(prompt) or key in by_text:
            raise ValueError('Critério deve ser trecho único literal do quadro')
        by_text[key] = value['regra']
    return by_text


def interpretar(value, frame):
    """Transforma observações em problemas rastreáveis e falha fechada.

    Não verifica se o modelo enxergou corretamente: essa limitação exige
    validação empírica e, quando indicado, revisão humana.
    """
    if (not isinstance(value, dict) or set(value) != {'itens', 'incerteza', 'observacoes'} or
        not isinstance(value['itens'], list) or type(value['incerteza']) is not bool or
        not isinstance(value['observacoes'], str) or len(value['observacoes']) > 320):
        raise ValueError('Resposta semântica inválida')
    rules = criterios(frame)
    problems, covered = [], set()
    for item in value['itens']:
        if (not isinstance(item, dict) or set(item) != {'tipo', 'trecho', 'evidencia'} or
            item['tipo'] not in TIPOS or not isinstance(item['trecho'], str) or
            len(item['trecho']) > 320 or not isinstance(item['evidencia'], str) or
            not item['evidencia'].strip() or len(item['evidencia']) > 320):
            raise ValueError('Achado sem tipo, trecho ou evidência válida')
        key = _normal(item['trecho'])
        rule = rules.get(key)
        kind = item['tipo']
        if rule:
            covered.add(key)
        detail = kind + ': ' + item['evidencia'].strip()
        if len(item['evidencia'].strip())>=200:
            category = 'INDETERMINADA'
            detail = 'Evidência atingiu o limite e pode estar truncada: ' + detail
        elif rule == 'ESSENCIAL_VISIVEL' and _inconsistent_label(kind,item['evidencia']):
            category = 'INDETERMINADA'
            detail = 'Classificação incompatível ou não demonstrada pela evidência: ' + detail
        elif kind == 'CONFORME':
            category = None if rule else 'INDETERMINADA'
        elif kind in ('CONTRADICAO', 'ESSENCIAL_AUSENTE'):
            if rule == 'ESSENCIAL_VISIVEL':
                category = 'ELIMINATORIA'
            elif kind == 'ESSENCIAL_AUSENTE' and rule in ('PODE_FICAR_FORA', 'SECUNDARIO'):
                category = 'VARIACAO_TOLERAVEL'
            else:
                category = 'INDETERMINADA'
        elif kind == 'FORA_ENQUADRAMENTO':
            category = ('ELIMINATORIA' if rule == 'ESSENCIAL_VISIVEL' else
                        'VARIACAO_TOLERAVEL' if rule in ('PODE_FICAR_FORA', 'SECUNDARIO') else
                        'INDETERMINADA')
        elif kind in ('VARIACAO_ESTETICA', 'SECUNDARIO_IRRELEVANTE', 'MOVIMENTO_NAO_SOLICITADO'):
            category = 'INDETERMINADA' if rule == 'ESSENCIAL_VISIVEL' else 'VARIACAO_TOLERAVEL'
        else:
            # Deformidade exige conferência independente; o modelo pode
            # confundir uma relação espacial com anatomia, como na evidência P01.
            category = 'INDETERMINADA'
        if category:
            problems.append({'categoria': category, 'descricao': detail[:320],
                             'tipo': kind, 'trecho': item['trecho']})
    missing = [text for text, rule in rules.items() if rule == 'ESSENCIAL_VISIVEL' and text not in covered]
    if not any(rule == 'ESSENCIAL_VISIVEL' for rule in rules.values()):
        problems.append({'categoria': 'INDETERMINADA',
                         'descricao': 'Não há critérios essenciais explícitos para conferir a cobertura do quadro.'})
    if missing:
        problems.append({'categoria': 'INDETERMINADA',
                         'descricao': 'Critérios essenciais não avaliados: ' + ', '.join(missing)[:270]})
    if value['incerteza'] or not value['itens']:
        problems.append({'categoria': 'INDETERMINADA', 'descricao': 'A análise visual ficou inconclusiva.'})
    return {'problemas': problems, 'observacoes': value['observacoes']}

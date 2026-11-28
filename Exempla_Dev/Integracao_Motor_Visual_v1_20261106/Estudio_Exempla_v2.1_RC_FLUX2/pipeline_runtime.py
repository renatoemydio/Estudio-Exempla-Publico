"""Persistent dependency scheduler. The historical Core owns episode state."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import copy
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import uuid
from pipeline_contract import ISSUE_CLASSES, ISSUE_STATES


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as src:
        for block in iter(lambda: src.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def episode_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'EP[A-Z0-9_]{1,90}', value):
        raise ValueError('Identificador de episódio inválido.')
    return value


def inside(root, relative):
    root = Path(root).resolve()
    path = Path(relative)
    if path.is_absolute() or '..' in path.parts:
        raise ValueError('O caminho deve ser relativo e não pode conter ..')
    result = (root / path).resolve()
    if result == root or root not in result.parents:
        raise ValueError('Caminho fora da área autorizada.')
    return result


def atomic_json(path, value, expected=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # A checksum comparison also catches external edits within a running call.
    if expected is not None and (not path.is_file() or digest(path) != expected):
        raise RuntimeError('CONFLITO_EXTERNO: ' + str(path))
    if expected is None and path.exists():
        raise RuntimeError('CONFLITO_EXTERNO: arquivo surgiu durante a execução: ' + str(path))
    fd, temp = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as out:
            json.dump(value, out, ensure_ascii=False, indent=2)
            out.write('\n')
            out.flush()
            os.fsync(out.fileno())
        if expected is None:
            os.rename(temp, path)  # Windows rename refuses an existing target.
        else:
            if digest(path) != expected:
                raise RuntimeError('CONFLITO_EXTERNO: ' + str(path))
            os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return digest(path)


class EpisodeBusy(RuntimeError):
    pass


class EpisodeMutex:
    """Nonrecursive Windows named mutex, shared across all pipeline instances."""
    _guard = threading.Lock()
    _local_owned = set()

    def __init__(self, root, episode):
        self.name = 'Local\\Exempla_Episode_' + fingerprint([os.path.normcase(str(Path(root).resolve())), episode])[:32]
        self.handle = None

    def __enter__(self):
        with self._guard:
            if self.name in self._local_owned:
                raise EpisodeBusy('Orquestrador já ativo para este episódio.')
            self._local_owned.add(self.name)
        try:
            if os.name != 'nt':
                raise RuntimeError('A exclusão entre processos exige Windows.')
            k = ctypes.WinDLL('kernel32', use_last_error=True)
            k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            k.CreateMutexW.restype = wintypes.HANDLE
            k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            k.WaitForSingleObject.restype = wintypes.DWORD
            k.ReleaseMutex.argtypes = [wintypes.HANDLE]
            k.ReleaseMutex.restype = wintypes.BOOL
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            k.CloseHandle.restype = wintypes.BOOL
            self.k = k
            self.handle = k.CreateMutexW(None, False, self.name)
            if not self.handle:
                raise ctypes.WinError(ctypes.get_last_error())
            code = k.WaitForSingleObject(self.handle, 0)
            if code not in (0, 0x80):
                k.CloseHandle(self.handle)
                self.handle = None
                if code == 0x102:
                    raise EpisodeBusy('Outro processo executa este episódio.')
                raise ctypes.WinError(ctypes.get_last_error())
            self.abandoned = code == 0x80
            return self
        except BaseException:
            with self._guard:
                self._local_owned.discard(self.name)
            raise

    def __exit__(self, *args):
        try:
            if self.handle:
                if not self.k.ReleaseMutex(self.handle):
                    raise ctypes.WinError(ctypes.get_last_error())
                self.k.CloseHandle(self.handle)
                self.handle = None
        finally:
            with self._guard:
                self._local_owned.discard(self.name)


class Problem(RuntimeError):
    def __init__(self, code, message, classification='BLOQUEIO_DE_RAMO', evidence=None,
                 human=False):
        if classification not in ISSUE_CLASSES:
            raise ValueError('Classificação de issue inválida.')
        self.code, self.classification = code, classification
        self.evidence, self.human = evidence, human
        super().__init__(message)


class GateWait(Exception):
    def __init__(self, gate, artifacts=None):
        self.gate, self.artifacts = gate, artifacts or []


@dataclass
class Stage:
    name: str
    dependencies: tuple
    action: object
    branch: str = 'comum'
    probe: object = None
    signature: object = None
    retry_limit: int = 0


class Pipeline:
    def __init__(self, data_dir, root, episode):
        self.data_dir, self.root = Path(data_dir).resolve(), Path(root).resolve()
        self.episode = episode_id(episode)
        self.run_path = self.data_dir / 'pipeline_runs' / (episode + '.json')
        self.ledger_path = self.data_dir / 'pipeline_runs' / episode / 'pipeline_issues.json'
        self.run = self.ledger = None
        self.run_hash = self.ledger_hash = None

    def validate_run(self, run):
        if (run.get('episodio'), run.get('versao')) != (self.episode, '2.0'):
            raise ValueError('Identidade/versão do pipeline incompatível.')
        if run.get('root') and os.path.normcase(run['root']) != os.path.normcase(str(self.root)):
            raise ValueError('Raiz persistente diverge da raiz atual; não reconciliar em outro projeto.')
        for key in ('etapas', 'artefatos', 'retries'):
            if not isinstance(run.get(key), dict):
                raise ValueError('Campo persistente inválido: ' + key)
        if type(run.get('revision', 0)) is not int or run.get('revision', 0) < 0:
            raise ValueError('Revisão persistente inválida.')

    def load(self):
        self.run_hash = self.ledger_hash = None
        try:
            self.run = json.loads(self.run_path.read_text(encoding='utf-8-sig'))
            self.run_hash = digest(self.run_path)
            self.validate_run(self.run)
        except FileNotFoundError:
            self.run = dict(run_id=str(uuid.uuid4()), episodio=self.episode, versao='2.0',
                inicio=now(), ultima_atualizacao=now(), etapas={}, ramo_audio='PENDENTE',
                ramo_visual='PENDENTE', gate_atual=None, issues=[], artefatos={}, retries={},
                estado_final='PENDENTE')
        except (ValueError, TypeError, KeyError) as error:
            raise Problem('ESTADO_CORROMPIDO', str(error), 'BLOQUEIO_GLOBAL', str(self.run_path))
        try:
            self.ledger = json.loads(self.ledger_path.read_text(encoding='utf-8-sig'))
            self.ledger_hash = digest(self.ledger_path)
            snapshot = self.ledger.get('run_snapshot')
            if self.ledger.get('episodio') != self.episode or not isinstance(self.ledger.get('issues'), list):
                raise ValueError('Ledger não pertence a esta execução.')
            if snapshot is not None:
                self.validate_run(snapshot)
                if snapshot.get('run_id') != self.ledger.get('run_id'):
                    raise ValueError('Checkpoint e ledger não pertencem à mesma execução.')
            if self.run_hash is None:
                if snapshot is None:
                    raise ValueError('Estado ausente sem checkpoint recuperável; preservar o ledger.')
                self.run = copy.deepcopy(snapshot)
            elif self.ledger.get('run_id') != self.run['run_id']:
                raise ValueError('Ledger não pertence a esta execução.')
            elif snapshot is not None:
                if snapshot.get('revision', 0) > self.run.get('revision', 0):
                    # The atomic ledger commit completed before interruption of
                    # the run write. Restore its complete execution checkpoint.
                    self.run = copy.deepcopy(snapshot)
                elif fingerprint(snapshot) != fingerprint(self.run):
                    raise ValueError('Estado diverge do checkpoint transacional; não sobrescrever edição externa.')
            if any(x.get('classificacao') not in ISSUE_CLASSES or x.get('status') not in ISSUE_STATES
                   for x in self.ledger['issues']):
                raise ValueError('Issue persistente inválida.')
        except FileNotFoundError:
            if self.run_hash:
                raise Problem('LEDGER_AUSENTE', 'Execução existente perdeu seu ledger.', 'BLOQUEIO_GLOBAL')
            self.ledger = dict(run_id=self.run['run_id'], episodio=self.episode, issues=[])
        except (ValueError, TypeError, KeyError) as error:
            raise Problem('LEDGER_CORROMPIDO', str(error), 'BLOQUEIO_GLOBAL', str(self.ledger_path))
        # Ledger first: a crash between ledger and run cannot lose an issue.
        self.run['issues'] = [x['id'] for x in self.ledger['issues']]

    def save(self):
        self.run['ultima_atualizacao'] = now()
        self.run['issues'] = [x['id'] for x in self.ledger['issues']]
        self.run['revision'] = self.run.get('revision', 0) + 1
        self.ledger['run_snapshot'] = copy.deepcopy(self.run)
        self.ledger_hash = atomic_json(self.ledger_path, self.ledger, self.ledger_hash)
        self.run_hash = atomic_json(self.run_path, self.run, self.run_hash)

    def issue(self, stage, error, blocked=()):
        key = fingerprint([stage, error.code])[:24]
        issue = next((x for x in self.ledger['issues'] if x['id'] == key), None)
        if issue is None:
            issue = dict(id=key, timestamp=now(), episodio=self.episode, etapa=stage,
                classificacao=error.classification, codigo=error.code, mensagem=str(error),
                evidencia=error.evidence, dependencias_bloqueadas=list(blocked),
                tentativa_correcao=[], resultado_correcao=None, status='ABERTA', historico=[])
            self.ledger['issues'].append(issue)
        else:
            issue.update(evidencia=error.evidence, mensagem=str(error),
                         dependencias_bloqueadas=list(blocked))
        issue['status'] = ('AGUARDANDO_HUMANO' if error.human else
                           'BLOQUEANTE' if error.classification != 'ERRO_NAO_BLOQUEANTE' else 'ABERTA')
        issue['historico'].append(dict(timestamp=now(), evento='OBSERVADA', evidencia=error.evidence))
        return issue

    def corrected(self, stage):
        for issue in self.ledger['issues']:
            if issue['etapa'] == stage and issue['status'] not in ('CORRIGIDA', 'ACEITA_COMO_LIMITACAO'):
                issue.update(status='CORRIGIDA', resultado_correcao='Etapa concluída e artefatos verificados.')
                issue['tentativa_correcao'].append(dict(timestamp=now(), acao='REEXECUCAO_VERIFICADA'))
                issue['historico'].append(dict(timestamp=now(), evento='CORRIGIDA'))
        record = self.run['etapas'].get(stage, {})
        if record.get('estado') == 'CONCLUIDA':
            record.pop('erro', None)
            record.pop('bloqueada_por', None)

    def resolve_audit_wait(self, evidence):
        # Receiving a rejection resolves the wait, never the visual failure.
        for issue in self.ledger['issues']:
            if (issue['codigo'] == 'AUDITORIA_CHATGPT_PENDENTE'
                    and issue.get('evidencia') == evidence
                    and issue['status'] not in ('CORRIGIDA', 'ACEITA_COMO_LIMITACAO')):
                issue.update(status='CORRIGIDA',
                    resultado_correcao='Auditoria ChatGPT recebida para este arquivo/hash; resultado visual permanece separado.')
                issue['tentativa_correcao'].append(dict(timestamp=now(), acao='AUDITORIA_CHATGPT_RECEBIDA'))
                issue['historico'].append(dict(timestamp=now(), evento='CORRIGIDA', evidencia=evidence))

    def proofs(self, paths):
        result = []
        for item in paths:
            path = Path(item).resolve()
            if self.root not in path.parents or not path.is_file():
                raise Problem('ARTEFATO_FORA_DO_ROOT', 'Saída inválida: ' + str(path))
            result.append(dict(path=str(path.relative_to(self.root)), sha256=digest(path),
                               bytes=path.stat().st_size))
        return result

    def valid(self, record):
        for proof in record.get('outputs', []):
            try:
                p = inside(self.root, proof['path'])
                if not p.is_file() or digest(p) != proof['sha256']:
                    return False
            except (OSError, ValueError, KeyError):
                return False
        return record.get('estado') == 'CONCLUIDA'

    @staticmethod
    def order(stages):
        stages = list(stages)
        indexed = {s.name: s for s in stages}
        if len(indexed) != len(stages):
            raise Problem('DAG_DUPLICADO', 'Nome de etapa repetido.', 'BLOQUEIO_GLOBAL')
        pending, done = stages[:], []
        while pending:
            ready = [s for s in pending if all(d in [x.name for x in done] for d in s.dependencies)]
            if not ready:
                raise Problem('DAG_INVALIDO', 'Ciclo ou dependência inexistente.', 'BLOQUEIO_GLOBAL')
            for s in ready:
                done.append(s)
                pending.remove(s)
        return done

    def execute(self, stages, continue_errors=True):
        ordered = self.order(stages)
        self.run['gate_atual'] = None
        self.run['artefatos_para_usuario'] = []
        self.run['estado_final'] = 'EXECUTANDO'
        interrupted = []
        for name, record in self.run['etapas'].items():
            if record['estado'] == 'EXECUTANDO':
                interrupted.append(name)
                record['estado'] = 'PENDENTE'
                record['reconciliar'] = True
        self.run['interrompidas_reconciliadas'] = interrupted
        self.save()
        for stage in ordered:
            records = self.run['etapas']
            record = records.setdefault(stage.name, dict(estado='PENDENTE', tentativas=0, outputs=[]))
            blocked = [d for d in stage.dependencies if records.get(d, {}).get('estado') != 'CONCLUIDA']
            if blocked:
                record.update(estado='IGNORADA_POR_DEPENDENCIA', bloqueada_por=blocked)
                self.issue(stage.name, Problem('DEPENDENCIA_INCOMPLETA', 'Dependências incompletas.',
                    'BLOQUEIO_SEQUENCIAL', blocked), blocked)
                self.save()
                continue
            signature = fingerprint(stage.signature() if callable(stage.signature) else stage.signature)
            if record['estado'] == 'CONCLUIDA':
                if not self.valid(record) or record.get('signature') != signature:
                    record['estado'] = 'BLOQUEADA'
                    self.issue(stage.name, Problem('ARTEFATO_OU_ENTRADA_ALTERADO',
                        'Resultado concluído mudou; não sobrescrever nem regenerar silenciosamente.',
                        evidence=record.get('outputs'), human=True))
                    self.save()
                    continue
                if stage.probe is None:
                    self.corrected(stage.name)
                    continue
                record['estado'] = 'PENDENTE'
            try:
                # Read-only/adoption probes must still validate hashes and approval.
                adopted = stage.probe(self, record) if stage.probe else None
                if adopted:
                    record.update(estado='CONCLUIDA', outputs=self.proofs(adopted if isinstance(adopted, list) else []),
                                  signature=signature, reutilizada=True)
                    self.corrected(stage.name)
                    self.save()
                    continue
                if stage.retry_limit and record['tentativas'] >= stage.retry_limit:
                    record['estado'] = 'FALHOU'
                    raise Problem('LIMITE_TENTATIVAS', 'Limite persistente de tentativas alcançado.',
                                  evidence={'tentativas': record['tentativas']})
                record.update(estado='EXECUTANDO', inicio=now(), signature=signature)
                record['tentativas'] += 1
                # A stage action checkpoints before irreversible worker submission.
                self.save()
                outputs = stage.action(self, record) or []
                record.update(estado='CONCLUIDA', fim=now(), outputs=self.proofs(outputs))
                self.corrected(stage.name)
            except GateWait as gate:
                record.update(estado='AGUARDANDO_GATE', fim=now())
                self.run.update(gate_atual=gate.gate, artefatos_para_usuario=gate.artifacts,
                                estado_final='AGUARDANDO_GATE')
                self.save()
                break
            except Exception as error:
                if not isinstance(error, Problem):
                    error = Problem('EXCECAO_' + type(error).__name__, str(error),
                                    'BLOQUEIO_GLOBAL' if isinstance(error, OSError) and error.errno in (13, 28, 30)
                                    else 'BLOQUEIO_DE_RAMO')
                record.update(estado='FALHOU' if record['estado'] == 'EXECUTANDO' else 'BLOQUEADA',
                              fim=now(), erro=str(error))
                dependents = [s.name for s in ordered if stage.name in s.dependencies]
                self.issue(stage.name, error, dependents)
                if error.classification == 'BLOQUEIO_GLOBAL' or not continue_errors:
                    self.run['estado_final'] = 'BLOQUEADA'
                    self.save()
                    break
            self.save()
        else:
            self.run['estado_final'] = ('CONCLUIDA' if all(self.run['etapas'][s.name]['estado'] == 'CONCLUIDA'
                for s in ordered) else 'BLOQUEADA')
        for branch in ('audio', 'visual'):
            subset = [self.run['etapas'][s.name]['estado'] for s in ordered
                      if s.branch == branch and s.name in self.run['etapas']]
            self.run['ramo_' + branch] = ('CONCLUIDA' if subset and all(x == 'CONCLUIDA' for x in subset)
                                         else 'BLOQUEADA' if any(x in ('FALHOU','BLOQUEADA','IGNORADA_POR_DEPENDENCIA')
                                                                 for x in subset) else 'PENDENTE')
        self.save()
        return self.summary()

    def summary(self):
        issues = [x for x in self.ledger['issues'] if x['status'] not in ('CORRIGIDA','ACEITA_COMO_LIMITACAO')]
        return dict(estado=self.run['estado_final'], etapa=next((k for k,v in self.run['etapas'].items()
            if v['estado'] not in ('CONCLUIDA',)), None), gate=self.run['gate_atual'],
            ramo_audio=self.run['ramo_audio'], ramo_visual=self.run['ramo_visual'],
            issues_abertas=issues, issues_bloqueantes=[x for x in issues if x['classificacao'] != 'ERRO_NAO_BLOQUEANTE'],
            artefatos=self.run['artefatos'], artefatos_para_usuario=self.run.get('artefatos_para_usuario', []),
            proxima_acao=('Aguardar decisão humana de ' + self.run['gate_atual'] if self.run['gate_atual']
                         else 'Resolver as dependências indicadas e executar novamente.' if issues else 'Execução concluída.'),
            run_id=self.run['run_id'])

    def status(self, detailed=False):
        # No writes, no recovery and no probes/workers on a status query.
        if not self.run_path.exists() and not self.ledger_path.exists():
            return dict(estado='PENDENTE', etapa=None, gate=None, ramo_audio='PENDENTE',
                        ramo_visual='PENDENTE', issues_abertas=[], issues_bloqueantes=[], artefatos={},
                        proxima_acao='Executar o pipeline.')
        self.load()
        result = self.summary()
        if detailed:
            result.update(execucao=self.run, ledger=self.ledger)
        return result

    def record_emergency(self,error):
        """Preserve corrupt originals; a separately named issue survives restart."""
        value=dict(id=uuid.uuid4().hex,timestamp=now(),episodio=self.episode,etapa='PREFLIGHT',
            classificacao=getattr(error,'classification','BLOQUEIO_GLOBAL'),
            codigo=getattr(error,'code','FALHA_PERSISTENCIA'),mensagem=str(error),
            evidencia=getattr(error,'evidence',None),dependencias_bloqueadas=['PIPELINE'],
            tentativa_correcao=[],resultado_correcao=None,status='BLOQUEANTE')
        target=self.data_dir/'pipeline_runs'/self.episode/('emergency_'+value['id']+'.json')
        atomic_json(target,value)
        return str(target)

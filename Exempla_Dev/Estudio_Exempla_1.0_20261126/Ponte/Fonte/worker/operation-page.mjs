const escape = {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'};
export const safeText = value => String(value).replace(/[&<>"']/g, character => escape[character]);

const taskStatus = {
  PENDENTE: 'Pendente', EM_EXECUCAO: 'Atribuída', REIVINDICADA: 'Atribuída',
  EM_ANDAMENTO: 'Em andamento', EXECUTANDO: 'Em execução', CONCLUIDA: 'Concluída',
  ERRO: 'Erro', BLOQUEADA: 'Bloqueada',
};

function timeLabel(value) {
  if (value == null || !Number.isFinite(new Date(value).getTime())) return '—';
  return new Intl.DateTimeFormat('pt-BR', {timeZone:'America/Sao_Paulo',
    dateStyle:'short', timeStyle:'medium'}).format(new Date(value));
}

function commandLabel(command) {
  if (command?.state === 'CONCLUIDO') return command.result?.pausado ? 'Pausa registrada no computador.' : 'Retomada registrada no computador.';
  if (['PENDENTE','ATRIBUIDO'].includes(command?.state)) return 'Aguardando confirmação do computador.';
  if (command?.state === 'EXPIRADO') return 'O computador não recebeu o pedido a tempo.';
  if (command?.state === 'INCERTO') return 'Resultado incerto. Confira o painel antes de pedir novamente.';
  if (command?.state === 'ERRO') return command.result?.erro || 'O comando retornou um erro.';
  return '';
}

export function operationPage(state, token, command) {
  const production = state.dados?.producao;
  const control = production?.controle;
  const visual = production?.visual;
  const gpu = production?.gpu;
  const ready = Boolean(state.conectado && control);
  const inUse = gpu?.reserva_estudio || visual?.executando > 0;
  const queued = visual?.pendentes > 0;
  const work = !ready ? 'Estado atual indisponível' : control.pausado ? (inUse || queued ? 'Pausa em andamento' : 'Pausado') :
    inUse ? 'Operação em andamento' : queued ? 'Fila visual aguardando' :
    visual?.estado === 'disponivel' ? 'Disponível' : 'Ativo · motor sem sinal';
  const message = commandLabel(command);
  const commandOpen = ['PENDENTE','ATRIBUIDO'].includes(command?.state);
  const disabled = !ready || !token || commandOpen;
  const action = control?.pausado ? 'retomar' : 'pausar';
  const rows = (production?.tarefas || []).slice(0,40).map(task => `<tr><td>${safeText(task.id)}</td><td>${safeText(task.episodio || '—')}</td><td>${safeText(taskStatus[task.status] || task.status || '—')}</td></tr>`).join('');
  const release = control?.liberacao;
  const releaseStatus = !ready || !control?.pausado ? '' :
    release?.confirmada ? 'Descarga de memória confirmada pela medição da placa.' :
    inUse || queued ? 'Aguardando o término da operação e da fila visual.' :
    release?.solicitada_em ? 'Descarga solicitada. A medição ainda aguarda confirmação.' :
    visual?.estado !== 'disponivel' ? 'Motor visual sem resposta para conferir a descarga.' :
    control.estado_liberacao === 'execucao_nao_identificada' ?
      'A última execução do motor aguarda identificação como trabalho do Estúdio.' : '';
  const notice = production?.avisos;
  const resume = control?.eventos?.findLast(event => event.pausado === false);
  const resumeStatus = !ready ? 'Último registro do computador' :
    notice?.aviso_indisponivel ? 'Envio do aviso indisponível' :
    notice?.aviso_entregue === resume?.revisao && notice?.entregues > 0 ?
      `ChatGPT aceitou o aviso para ${Number(notice.entregues)} de ${Number(notice.destinatarios)} conversas inscritas` :
    notice?.destinatarios > 0 ? 'Aguardando aceite do aviso pelo ChatGPT' : 'Disponível para consulta no ChatGPT';
  const gpuText = ready && gpu ? gpu.reserva_estudio ? 'Reservada pelo Estúdio' :
    visual?.executando > 0 ? 'Motor visual em uso' : 'Sem reserva do Estúdio' : 'Medição atual indisponível';
  const details = ready && visual?.estado === 'disponivel' ? `${visual.executando} renderizando · ${visual.pendentes} na fila visual` :
    'Fila visual indisponível para consulta';
  return `<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <meta http-equiv="refresh" content="${commandOpen ? 4 : 12}"><title>Estúdio Exempla</title>
  <style>
  :root{color-scheme:dark;font-family:system-ui,sans-serif;background:#17191b;color:#f5f0e7;--gold:#ecc880;--muted:#bfc5c6;--stroke:#464a4a}
  body{margin:0}main{max-width:1030px;margin:auto;padding:clamp(20px,5vw,58px)}h1{font:600 clamp(34px,6vw,52px) Georgia,serif;color:var(--gold);margin:0 0 8px}
  h2{font-size:1.05rem;margin:0 0 10px}p{line-height:1.55;margin:6px 0}.muted{color:var(--muted)}
  .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:28px 0 20px}.card{background:#232628;border:1px solid var(--stroke);padding:17px;border-radius:8px}
  .value{font-weight:650}.status{color:var(--gold);min-height:1.6rem}button{font:650 1rem system-ui;border:0;border-radius:5px;background:var(--gold);color:#191815;padding:11px 15px;cursor:pointer}
  button:disabled{opacity:.62;cursor:default}button:focus-visible,a:focus-visible{outline:2px solid white;outline-offset:3px}section{margin-top:24px}
  .table{overflow:auto}table{width:100%;border-collapse:collapse;text-align:left}td,th{padding:9px;border-bottom:1px solid var(--stroke);overflow-wrap:anywhere}th{color:var(--gold)}
  </style><main><h1>Estúdio Exempla</h1><p class="muted">Painel de operação · Atualização automática</p>
  <div class="cards"><section class="card"><h2>Conexão</h2><p class="value">${state.conectado ? 'Computador conectado' : 'Computador desconectado'}</p>
  <p class="muted">Último sinal ${timeLabel(state.atualizado)}</p></section>
  <section class="card"><h2>Operação</h2><p class="value">${work}</p><p class="muted">${safeText(details)}</p></section>
  <section class="card"><h2>Placa de vídeo</h2><p class="value">${gpuText}</p><p class="muted">${ready && gpu?.nome ? safeText(gpu.nome) : ''}
  ${ready && Number.isFinite(gpu?.vram_mib) ? `<br>${gpu.vram_mib} de ${gpu.vram_total_mib} MiB em uso` : ''}</p></section></div>
  <form method="post" action="/operacao"><input type="hidden" name="token" value="${safeText(token || '')}">
  <input type="hidden" name="revisao" value="${Number.isSafeInteger(control?.revisao) ? control.revisao : ''}">
  <button type="submit" name="acao" value="${action}"${disabled ? ' disabled' : ''}>${action === 'retomar' ? 'Retomar' : 'Pausar e liberar placa'}</button></form>
  ${message ? `<p class="status" role="status">${safeText(message)}</p>` : ''}
  ${releaseStatus ? `<p class="status">${safeText(releaseStatus)}</p>` : ''}
  ${resume ? `<p class="muted">Última retomada ${timeLabel(resume.quando)} · ${resumeStatus}</p>` : ''}
  <section><h2>Fila de produção${ready ? '' : ' · último registro'}</h2>${rows ? `<div class="table"><table><thead><tr><th>Tarefa</th><th>Episódio</th><th>Situação</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="muted">Nenhuma tarefa disponível para consulta.</p>'}</section></main></html>`;
}

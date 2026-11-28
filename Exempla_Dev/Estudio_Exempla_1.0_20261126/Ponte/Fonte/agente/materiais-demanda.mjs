import fs from 'node:fs/promises';
import {createHash} from 'node:crypto';

export function criarTransferencia(db,abrir,enviar) {
  db.exec('CREATE TABLE IF NOT EXISTS materiais_demanda(id TEXT PRIMARY KEY,versao TEXT NOT NULL,estado TEXT NOT NULL,tentativas INTEGER NOT NULL,proxima INTEGER NOT NULL,erro TEXT)');
  const gravar=db.prepare('INSERT INTO materiais_demanda VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET versao=excluded.versao,estado=excluded.estado,tentativas=excluded.tentativas,proxima=excluded.proxima,erro=excluded.erro');
  const obter=db.prepare('SELECT * FROM materiais_demanda WHERE id=?');
  const intervalos=[15000,30000,60000,120000,900000];
  let ocupado=false;
  async function ciclo(pendentes) {
    if(ocupado) return;
    ocupado=true;
    try {
      for(const item of pendentes){
        let row=obter.get(item.id);
        if(row?.versao!==item.versao) row=null;
        if(row && (row.estado==='DISPONIVEL' || row.tentativas>=intervalos.length || row.proxima>Date.now())) continue;
        const tentativas=(row?.tentativas||0)+1;
        try{
          const doc=await abrir('materiais',{id:item.id,versao:item.versao});
          const dados={assinavel:doc.assinavel,materiais:doc.materiais.map(({local,...m})=>m)};
          const route='/agent/editorial/'+item.id+'/'+item.versao;
          let estado=await enviar(route,dados,'POST');
          for(const sha of estado.faltam) {
            const part=doc.materiais.find(m=>m.sha256===sha);
            if(!part) throw new Error('Material solicitado fora da demanda.');
            const bytes=await fs.readFile(part.local);
            if(bytes.length!==part.bytes || createHash('sha256').update(bytes).digest('hex')!==sha)
              throw new Error('O arquivo mudou antes do envio.');
            const ack=await enviar(route+'/'+sha,bytes,'PUT');
            if(ack.sha256!==sha) throw new Error('Assinatura remota divergente.');
          }
          if(!estado.preparado) estado=await enviar(route,dados,'POST');
          if(estado.preparado!==true) throw new Error('Conferência remota pendente.');
          await abrir('enviado',{id:item.id,versao:item.versao});
          gravar.run(item.id,item.versao,'DISPONIVEL',0,0,null);
        }catch(error){
          gravar.run(item.id,item.versao,'COMUNICACAO_PENDENTE',tentativas,Date.now()+intervalos[tentativas-1],String(error.message).slice(0,250));
        }
        break;
      }
    }finally{ocupado=false;}
  }
  function resumo(pendentes){
    return pendentes.map(x=>obter.get(x.id)).filter(x=>x?.estado==='COMUNICACAO_PENDENTE')
      .map(({id,estado,tentativas,erro})=>({id,estado,tentativas,erro}));
  }
  function reconectar(){
    db.prepare("UPDATE materiais_demanda SET tentativas=0,proxima=0 WHERE estado='COMUNICACAO_PENDENTE'").run();
  }
  function disponivel(item){
    const gravado=obter.get(item.id);
    return gravado?.estado==='DISPONIVEL' && gravado.versao===item.versao;
  }
  return {ciclo,resumo,reconectar,disponivel};
}

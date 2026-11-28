"""Prepara a prancha de candidatas e vincula a revisão de sequência sem aprovar o audiovisual."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import controle_operador as api
import lote_audiovisual as lote


def preparar(code):
    from PIL import Image, ImageDraw, ImageFont
    ep,ctrl,mf,rows=lote.dados(code)
    before=lote.sha(mf)
    visual=ep/"99_Work/02_Visual"
    audio=lote.arquivo(ep,"99_Work/01_Audio/"+code+"_Narracao_PARA_ESCUTA_CANDIDATA.mp3",ep)
    roteiro=lote.arquivo(ep,"03_Audio/"+code+"_Texto-da-Narracao.txt",ep)
    if roteiro!=lote.conferir_roteiro(code,api.canonical()):
        raise ValueError("O texto destinado à escuta diverge do roteiro registrado.")
    dossie=lote.arquivo(ep,"01_Dossie de Producao/"+code+"_Dossie-de-Producao_CANDIDATO.md",ep)
    comparacao=lote.arquivo(audio.parent,code+"_Comparacao_Whisper_CANDIDATA.json",ep)
    qa=api.read(comparacao)
    wav=lote.arquivo(audio.parent,code+"_Narracao_CANDIDATA.wav",ep)
    if qa["roteiro_sha256"]!=lote.sha(roteiro) or qa["audio_sha256"]!=lote.sha(wav):
        raise ValueError("O relatório de conferência auditiva pertence a outra versão de texto ou voz.")
    sonda=shutil.which("ffprobe")
    if not sonda:
        raise ValueError("O verificador local de áudio não foi localizado.")
    medicao=subprocess.run([sonda,"-v","error","-select_streams","a:0","-show_entries",
                            "stream=codec_name,sample_rate,channels:format=duration","-of","json",str(audio)],
                           check=True,capture_output=True,text=True,timeout=30)
    arquivo_audio=json.loads(medicao.stdout)
    duracao=float(arquivo_audio["format"]["duration"])
    if len(arquivo_audio["streams"])!=1 or arquivo_audio["streams"][0]["codec_name"]!="mp3" or duracao<=0:
        raise ValueError("A narração de escuta não tem uma faixa MP3 válida.")
    paths,records=[],[]
    for row in rows:
        if not row["arquivo_candidato"]:
            raise ValueError("Cena "+row["cena"]+" ainda sem candidata.")
        path=lote.arquivo(ctrl,row["arquivo_candidato"],ep)
        if not path.name.startswith(code+"_CENA"+row["cena"]+"_"):
            raise ValueError("Arquivo divergente da numeração do manifesto.")
        lote.png(path)
        paths.append(path)
        records.append({"cena":row["cena"],"arquivo":os.path.relpath(path,ctrl),"sha256":lote.sha(path),
                        "auditoria":row["auditoria"],"observacao":row["observacao"]})
    if len({r["sha256"] for r in records})!=len(records):
        raise ValueError("Duas candidatas têm conteúdo idêntico. Rever sequência.")
    sheet_path=visual/(code+"_Prancha_de_Revisao_"+before[:12]+".png")
    title=api.canonical()["episodios"][code]["titulo"]
    cols=5
    w,h=200,356
    sheet=Image.new("RGB",(36+cols*(w+12),95+((len(rows)+cols-1)//cols)*(h+35)), "#f6f2ea")
    dr=ImageDraw.Draw(sheet)
    fonts=Path(os.environ["WINDIR"])/"Fonts"
    titlefont=ImageFont.truetype(str(fonts/"georgiab.ttf"),30)
    label=ImageFont.truetype(str(fonts/"segoeuib.ttf"),17)
    dr.text((20,12),code+" · "+title,fill="#2d211a",font=titlefont)
    dr.text((20,57),"Prancha de revisão audiovisual · "+str(len(rows))+" cenas",fill="#674a30",font=label)
    for i,path in enumerate(paths):
        x=18+(i%cols)*(w+12)
        y=88+(i//cols)*(h+35)
        dr.text((x,y),rows[i]["cena"],font=label,fill="#2d211a")
        with Image.open(path) as im:
            im.load()
            if im.format!="PNG" or im.mode!="RGB":
                raise ValueError("Candidata fora do padrão PNG RGB.")
            sheet.paste(im.resize((w,h),Image.Resampling.LANCZOS),(x,y+24))
    fd,name=tempfile.mkstemp(prefix=code+"_",suffix=".tmp",dir=visual)
    os.close(fd)
    tmp=Path(name)
    try:
        sheet.save(tmp,format="PNG",compress_level=5)
        lote.nova_copia(tmp,sheet_path,lote.sha(tmp))
    finally:
        tmp.unlink(missing_ok=True)
    if lote.sha(mf)!=before:
        raise ValueError("Manifesto mudou durante a preparação da prancha.")
    index={"episodio":code,"titulo":title,"manifesto_sha256":before,"roteiro":os.path.relpath(roteiro,ctrl),
           "roteiro_sha256":lote.sha(roteiro),"dossie":os.path.relpath(dossie,ctrl),"dossie_sha256":lote.sha(dossie),
           "audio":os.path.relpath(audio,ctrl),"audio_sha256":lote.sha(audio),"audio_estado":"CANDIDATO_PARA_ESCUTA",
           "duracao_mp3_segundos":round(duracao,3),"comparacao_de_escuta":os.path.relpath(comparacao,ctrl),
           "diferencas_do_reconhecedor":qa["distancia_palavras"],"prancha":os.path.relpath(sheet_path,ctrl),
           "prancha_sha256":lote.sha(sheet_path),"cenas":records}
    src=ctrl/(code+"_INDICE_REVISAO_"+before[:12]+".json")
    if src.exists() and api.read(src)!=index:
        raise ValueError("Índice prévio divergente.")
    if not src.exists():
        api.write(src,index)
    return src


def apresentar(code,parecer):
    if len(parecer.strip())<45:
        raise ValueError("Falta o parecer de sequência.")
    ep,ctrl,mf,_=lote.dados(code)
    with api.locked(ctrl):
        h=lote.sha(mf)
        src=ctrl/(code+"_INDICE_REVISAO_"+h[:12]+".json")
        index=api.read(src)
        for key in ("roteiro","dossie","prancha","audio"):
            if lote.sha(lote.arquivo(ctrl,index[key],ep))!=index[key+"_sha256"]:
                raise ValueError("O arquivo vinculado mudou: "+key)
        for r in index["cenas"]:
            if lote.sha(lote.arquivo(ctrl,r["arquivo"],ep))!=r["sha256"]:
                raise ValueError("Candidata alterada: "+r["cena"])
        dest=ctrl/(code+"_CHECKPOINT_AUDIOVISUAL.json")
        if dest.exists():
            if api.read(dest).get("manifesto_sha256")==h:
                return dest
            prev=api.read(dest)["manifesto_sha256"]
            lote.nova_copia(dest,ctrl/(code+"_CHECKPOINT_"+prev[:12]+".json"),lote.sha(dest))
        api.write(dest,{**index,"indice":src.name,"revisao_interna":parecer,
                        "estado":"AGUARDA_APROVACAO_AUDIOVISUAL","aprovacao_humana":None,"preparado_em":api.utc()})
        return dest


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("episodio")
    parser.add_argument("--parecer")
    opts=parser.parse_args()
    print(apresentar(opts.episodio,opts.parecer) if opts.parecer else preparar(opts.episodio))

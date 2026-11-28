"""Consome os blocos MCP de texto, imagem e áudio e as partes de um original grande."""
import base64
from io import BytesIO
import json
import struct
import wave
import zlib
from homologar import DADOS,episodio,mcp,registrar,sha,salvar

def executar(root,dist,saida):
    from caixa_producao import Caixa
    from materiais_conferencia import arq
    ep=episodio(root);data=root/DADOS;box=Caixa(data)
    script=ep/"roteiro.txt";script.write_text("A peça verde está no centro.",encoding="utf8")
    audio=ep/"teste.wav"
    with wave.open(str(audio),"wb") as f:
        f.setparams((1,2,8000,0,"NONE","not compressed"));f.writeframes(b"\x00\x01"*800)
    img=ep/"material.png"
    def bloco(t,b):return struct.pack(">I",len(b))+t+b+struct.pack(">I",zlib.crc32(t+b))
    pixel=b"\0\x00\x88\x00"
    img.write_bytes(b"\x89PNG\r\n\x1a\n"+bloco(b"IHDR",struct.pack(">2I5B",1,1,8,2,0,0,0))+bloco(b"IDAT",zlib.compress(pixel))+bloco(b"IEND",b""))
    grande=ep/"original.bin";grande.write_bytes(bytes(range(256))*(49153))
    docs=[arq(ep,p,role) for p,role in [(script,"texto"),(img,"imagem"),(audio,"audio"),(grande,"original")]]
    ident=box.propor("materiais",{"ordem":"ordem-h","episodio":"EP991","etapa":"AUDITORIA_VISUAL","responsavel":"CHATGPT","arquivos":docs})
    row=box.obter(ident);idversao={"id":ident,"versao":row["versao"]}
    def abrir(papel,**kw):return mcp(root,"abrir_material",{**idversao,"papel":papel,**kw},blocos=True)
    assert abrir("texto")[1]["text"]==script.read_text("utf8")
    retorno=base64.b64decode(abrir("imagem")[1]["data"])
    assert zlib.decompress(retorno.split(b"IDAT")[1][:-16])==pixel
    with wave.open(BytesIO(base64.b64decode(abrir("audio")[1]["data"]))) as w: assert (w.getnframes(),w.getframerate())==(800,8000)
    offset=0;partes=[]
    while offset<grande.stat().st_size:
        b=abrir("original",inicio=offset,limite=1024*1024)
        chunk=json.loads(b[1]["text"])
        part=base64.b64decode(chunk["base64"]);assert chunk["inicio"]==offset and len(part)>0
        partes.append(part);offset+=len(part)
    assert b"".join(partes)==grande.read_bytes()
    audio.write_bytes(audio.read_bytes()[:-1])
    erro=mcp(root,"abrir_material",{**idversao,"papel":"texto"},falha=True)
    assert "diverg" in str(erro)
    img.unlink()
    assert mcp(root,"abrir_material",{**idversao,"papel":"imagem"},falha=True)
    registrar(saida,"materiais",dist,{"CM-04-MCP":{"texto_integral":True,"pixel":"008800","amostras":800,"partes":len(partes),
                 "arquivo_grande":sha(grande),"essenciais_adulterados_recusados":2}})

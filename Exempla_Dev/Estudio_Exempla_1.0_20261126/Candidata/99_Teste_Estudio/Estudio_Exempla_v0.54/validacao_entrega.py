"""Verificação documental e física da pasta canônica, inclusive depois do transporte."""
import re
import unicodedata


def conferir_conteudo(folder, rows, code):
    from entrega_audiovisual import catalogar,dados,sha
    fisico=catalogar(folder)
    if sorted(rows,key=lambda r:r["arquivo"])!=sorted(fisico,key=lambda r:r["arquivo"]):
        raise ValueError("A relação de arquivos da entrega diverge da pasta reaberta.")
    inventario=code+"_Inventario.json"
    manifesto=code+"_Manifesto.json"
    base=[r for r in fisico if r["arquivo"] not in (inventario,manifesto)]
    if dados(folder/inventario)!=base or dados(folder/manifesto).get("arquivos")!=base:
        raise ValueError("Inventário ou manifesto interno incompatível com os arquivos presentes.")
    mapa=dados(folder/"05_Edicao"/(code+"_Mapa_Real.json"))
    nomes={code+s for s in ("_Auditoria_Final.json","_LEIA-ME.md","_Inventario.json","_Manifesto.json")}
    nomes.update(pasta+"/"+code+fim for pasta,fim in [
        ("01_Dossie de Producao","_Dossie-de-Producao_COMPLETO.md"),("02_Imagens/02_Contact-Sheet","_Contact-Sheet_FINAL.png"),
        ("03_Audio","_Narracao_FINAL.mp3"),("03_Audio","_Texto-da-Narracao.txt"),("04_Legendas","_Legenda_FINAL.srt"),
        ("05_Edicao","_Mapa_Real.json"),("06_Publicacao","_Publicacao-YouTube.md")])
    nomes.update(f"02_Imagens/01_Masters_2160x3840/{code}_Cena-{i:02}_MASTER-2160x3840.png" for i in range(1,len(mapa)+1))
    final="07_Final/"+code+"_Video_FINAL_2160x3840.mp4"
    if (folder/final).is_file(): nomes.add(final)
    if not mapa or {r["arquivo"] for r in fisico}!=nomes: raise ValueError("A edição inclui material alheio ou omite um arquivo canônico.")
    return {"arquivos":len(fisico),"cenas":len(mapa),"manifesto":sha(folder/manifesto),"inventario":sha(folder/inventario)}


def conferir_documentos(dossie, kit):
    def secoes(texto):
        texto="".join(c for c in unicodedata.normalize("NFD",texto.casefold()) if not unicodedata.combining(c))
        grupos=re.split(r"(?m)^[ \t]*#{1,6}[ \t]+([^\n]+?)[ \t]*$",texto)
        return [(t,corpo.strip()) for t,corpo in zip(grupos[1::2],grupos[2::2]) if corpo.strip()]
    exigencias={"dossie":("roteiro","pesquisa|fontes","auditoria","batidas","personagens","parametros","mapa de montagem",
                         "prompts|ordem.*visual","audio|narracao","legendas|srt","edicao","publicacao","revisoes"),
                "publicacao":("titulo","descricao","gancho|capa","hashtags","playlist","comentario")}
    info={}
    for papel,documento in (("dossie",dossie),("publicacao",kit)):
        blocos=secoes(documento)
        titulos=[]
        for campo in exigencias[papel]:
            titulo=next((t for t,_ in blocos if re.search(campo,t)),None)
            if not titulo: raise ValueError("Campo ausente no documento "+papel+": "+campo)
            titulos.append(titulo)
        if papel=="publicacao" and not any("fonte" in t or "fonte" in corpo for t,corpo in blocos):
            raise ValueError("Identifique a fonte na ficha de publicação.")
        info[papel]=titulos
    return info

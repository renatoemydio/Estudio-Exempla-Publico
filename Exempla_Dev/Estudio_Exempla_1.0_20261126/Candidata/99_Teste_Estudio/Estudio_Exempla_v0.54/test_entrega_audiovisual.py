"""Ensaio exclusivamente sintético. Nenhuma decisão ou geração em episódio real."""
import argparse
import array
import csv
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import entrega_audiovisual as av

CODE = "EP_FIXTURE_MIDIA_100"
TEXTO = "A porta se abriu e a luz entrou."


def arquivo(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if av.ler(path) != text:
            raise ValueError("Insumo de ensaio alterado: " + str(path))
    else:
        path.write_text(text, encoding="utf-8")


def criar_voz(ep):
    audio = ep / "Insumos/Voz/Narracao.mp3"
    if audio.exists():
        return audio
    audio.parent.mkdir(parents=True, exist_ok=True)
    wav = audio.parent / "fonte.wav"
    env = os.environ.copy()
    env["EXEMPLA_VOZ_TESTE_DESTINO"] = str(wav)
    script = """
$ErrorActionPreference='Stop'
$v=New-Object -ComObject SAPI.SpVoice
$t=New-Object -ComObject SAPI.SpObjectToken
$t.SetId('HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Speech\\Voices\\Tokens\\TTS_MS_PT-BR_MARIA_11.0',$null,$false)
$v.Voice=$t
$f=New-Object -ComObject SAPI.SpFileStream
$f.Open($env:EXEMPLA_VOZ_TESTE_DESTINO,3,$false)
$v.AudioOutputStream=$f
$v.Rate=0
try { $v.Speak('A porta se abriu e a luz entrou.',0) } finally { $f.Close() }
"""
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], env=env, check=True,
                   capture_output=True, creationflags=av.FLAGS)
    av.rodar([av.ferramentas()[1], "-v", "error", "-n", "-i", wav, "-vn", "-c:a", "libmp3lame", "-q:a", "2", audio])
    return audio


def preparar(ep):
    if ep.name != CODE or ep.is_relative_to(av.PROJETO / "01_Episódios em Produção"):
        raise ValueError("Aceitação só em episódio sintético identificado.")
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        python = Path(os.environ["EXEMPLA_PYTHON_IMAGEM"])
        av.rodar([python, "-B", __file__, "--preparar", ep])
        ctrl = ep / "99_Work/01_Controle"
        return ctrl / (CODE + "_CHECKPOINT_AUDIOVISUAL.json"), ctrl / "Plano_de_montagem.json", ctrl / "ordem_ensaio.json"
    ep.mkdir(parents=True, exist_ok=True)
    av.gravar(ep / "ENSAIO_ISOLADO.json", {"escopo": "FIXTURE", "episodio": CODE})
    ins, ctrl = ep / "Insumos", ep / "99_Work/01_Controle"
    ctrl.mkdir(parents=True, exist_ok=True)
    audio = criar_voz(ep)
    roteiro, dossie, pub = ins / "Roteiro.txt", ins / "Dossie.md", ins / "Ficha.md"
    arquivo(roteiro, TEXTO + "\n")
    arquivo(dossie, "# Episódio sintético de aceitação\n\n## Roteiro narrado\n\n" + TEXTO +
            "\n\n## Mapa de Montagem\n\nUma porta se abre. Duas cenas distinguem a porta e a luz projetada.\n"
            "\n## Continuidade\n\nO mesmo batente de madeira liga os dois quadros.\n")
    arquivo(pub, "# Teste interno de produção\n\nDestino de publicação desativado. Material exclusivamente sintético.\n")
    frames = []
    for ix in (1, 2):
        frame = ins / f"Cena{ix:02}.png"
        if not frame.exists():
            im = Image.new("RGB", (360, 640), "#26303c")
            d = ImageDraw.Draw(im)
            d.rectangle((0, 450, 360, 640), fill="#4a443d")
            d.rectangle((95, 105, 260, 464), fill="#8b7356")
            d.rectangle((105, 117, 249, 455), fill="#ceb38b" if ix == 1 else "#f6deb2")
            if ix == 1:
                d.polygon([(108,117),(211,135),(211,445),(108,455)], fill="#6a4934")
                d.ellipse((192,290,200,299), fill="#ccaa6a")
                d.polygon([(211,451),(249,452),(333,590),(274,590)], fill="#b69e73")
            else:
                d.polygon([(105,117),(131,138),(131,444),(105,455)], fill="#6a4934")
                d.polygon([(132,452),(249,452),(359,639),(25,639)], fill="#e3c797")
            im.save(frame)
        frames.append(frame)
    board = ins / "Prancha.png"
    if not board.exists():
        sheet = Image.new("RGB", (360, 320))
        for index, image in enumerate(frames):
            with Image.open(image) as item:
                sheet.paste(item.resize((180, 320)), (index*180, 0))
        sheet.save(board)
    mf = ctrl / (CODE + "_MANIFESTO-DE-CENAS.csv")
    if not mf.exists():
        with mf.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter=";")
            writer.writerow(["cena", "arquivo_candidato"])
            for ix, img in enumerate(frames, 1):
                writer.writerow([f"{ix:02}", os.path.relpath(img, ctrl)])
    ck = {"episodio": CODE, "titulo": "Ensaio sintético de voz e montagem", "manifesto_sha256": av.sha(mf),
          "estado": "AGUARDA_APROVACAO_AUDIOVISUAL", "aprovacao_humana": None, "cenas": [
              {"cena": f"{n:02}", "arquivo": os.path.relpath(img, ctrl), "sha256": av.sha(img)}
              for n, img in enumerate(frames, 1)]}
    for label, path in {"audio": audio, "prancha": board, "dossie": dossie, "roteiro": roteiro}.items():
        ck[label], ck[label + "_sha256"] = os.path.relpath(path, ctrl), av.sha(path)
    cp = ctrl / (CODE + "_CHECKPOINT_AUDIOVISUAL.json")
    av.gravar(cp, ck)
    plano = ctrl / "Plano_de_montagem.json"
    common = {"continuity": "Mesmo batente de madeira e parede azul.", "function": "Mostrar o efeito da abertura."}
    av.gravar(plano, {"checkpoint_sha256": av.sha(cp), "zip_solicitado": True,
              "publicacao": {"arquivo": pub.relative_to(ep).as_posix(), "sha256": av.sha(pub)},
              "cenas": [{**common, "n": 1, "word_start": 0, "word_end": 3, "action": "A porta entreabre.",
                         "prompt": "Batente, porta entreaberta e primeira faixa de luz.", "previa_inicio_ms": 0},
                        {**common, "n": 2, "word_start": 4, "word_end": 7, "action": "A luz entra pela porta.",
                         "prompt": "Batente e faixa larga de luz amarela sobre o piso.", "previa_inicio_ms": 1400}]})
    return cp, plano, ctrl / "ordem_ensaio.json"


class Limites(unittest.TestCase):
    def test_ensaio_recusa_episodio_real(self):
        with self.assertRaisesRegex(ValueError, "marcador"):
            av.carregar(av.PROJETO / "01_Episódios em Produção/EP933_TESTE", {}, "ENTREGA", None, True)

    def test_destino_fora_da_raiz(self):
        with tempfile.TemporaryDirectory() as area:
            with self.assertRaises(ValueError):
                av.dentro(Path(area), Path(area).parent / "externo")

    def test_copia_conflitante_preservada(self):
        with tempfile.TemporaryDirectory() as area:
            a, b = Path(area) / "a", Path(area) / "b"
            a.write_bytes(b"novo")
            b.write_bytes(b"anterior")
            with self.assertRaises(ValueError):
                av.instalar(a, b)
            self.assertEqual(b.read_bytes(), b"anterior")

    def test_rejeita_tres_linhas_de_legenda(self):
        words = [{"text": w, "start": i*300, "end": (i+1)*300} for i, w in enumerate(["A", "luz", "entrou."])]
        with self.assertRaisesRegex(Exception, "três linhas"):
            av.media().validate_candidate_srt("1\n00:00:00,000 --> 00:00:01,000\nA\nluz\nentrou.\n", words)


def verificar_midias(ep, final):
    """Mede pixels e amostras da exportação aberta pelo decodificador."""
    ff = av.ferramentas()[1]
    movie = next(ep / row["arquivo"] for row in final["arquivos"] if row["arquivo"].endswith(".mp4"))
    canon_audio = ep / "03_Audio" / (CODE + "_Narracao_FINAL.mp3")
    def imagem(path, instante=None):
        args = [ff, "-v", "error"]
        if instante is not None:
            args += ["-ss", f"{instante:.3f}"]
        args += ["-i", path, "-an", "-frames:v", "1", "-vf", "scale=36:64:flags=area",
                 "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
        raw = av.rodar(args).stdout
        if len(raw) != 36 * 64 * 3:
            raise AssertionError("Amostra de vídeo incompleta.")
        return raw[:36*48*3]
    def pcm(path):
        raw = av.rodar([ff, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "4000", "-f", "s16le", "pipe:1"]).stdout
        points = array.array("h")
        points.frombytes(raw)
        return points
    mapped = av.dados(ep / "05_Edicao" / (CODE + "_Mapa_Real.json"))
    originals = [imagem(ep / "Insumos" / f"Cena{s['n']:02}.png") for s in mapped]
    scores = []
    for n, scene in enumerate(mapped):
        actual = imagem(movie, (scene["start_real_ms"] + scene["end_real_ms"])/2000)
        differences = [sum(abs(a-b) for a, b in zip(actual, src))/len(src) for src in originals]
        if differences.index(min(differences)) != n or differences[n] > 12:
            raise AssertionError("Os pixels do quadro não correspondem à cena de ensaio.")
        scores.append({"cena": n+1, "erro_medio_rgb_0_a_255": round(differences[n], 3)})
    reference, sound = pcm(canon_audio), pcm(movie)
    length = min(len(reference), len(sound))
    if length < 400 or abs(len(reference)-len(sound)) > 400:
        raise AssertionError("Faixa de voz decodificada diverge da duração de referência.")
    corr = []
    for shift in range(-40, 41):
        points = range(40, length-40, 3)
        xx = sum(reference[i]**2 for i in points)
        yy = sum(sound[i+shift]**2 for i in points)
        xy = sum(reference[i]*sound[i+shift] for i in points)
        corr.append((xy/math.sqrt(xx*yy) if xx and yy else 0, shift))
    score, lag = max(corr)
    if score < 0.95:
        raise AssertionError("A forma de onda da exportação não corresponde à voz examinada.")
    return {"cenas": scores, "voz_correlacao_amostras": round(score, 6), "deslocamento_ms": lag/4,
            "amostragem_hz": 4000, "metodo_visual": "Amostra central de cada cena comparada às duas imagens de origem."}


def aceitar(ep):
    cp, plano, order = preparar(ep)
    logs = []

    def registrar_ordem(ate):
        av.gravar(order, {"id": "ORDEM_FIXTURE_" + ate, "episodios": [CODE], "ate": ate, "escopo": "FIXTURE"})

    def testar_recusa(titulo, action):
        try:
            action()
        except (ValueError, RuntimeError) as ex:
            logs.append({"ensaio": titulo, "resultado": "RECUSADO", "motivo": str(ex)})
        else:
            raise AssertionError("A proteção não recusou " + titulo)

    def executar(etapa, cb=None):
        return av.executar(ep, plano, etapa=etapa, obter_decisao=cb, ensaio=True)

    clin = av.sha(cp)
    event_path = ep / "99_Work/01_Controle/Decisao_simulada.json"

    def prova(code, hash_value):
        if not event_path.exists():
            return None
        event = av.dados(event_path)
        return event if event["episodio"] == code and event["checkpoint_sha256"] == hash_value else None

    registrar_ordem("APROVACAO_AUDIOVISUAL")
    previa = executar("PREVIA")
    testar_recusa("Escopo da ordem termina no portão", lambda: executar("ENTREGA", prova))
    registrar_ordem("ENTREGA")
    testar_recusa("Silêncio não permite finais", lambda: executar("ENTREGA"))
    testar_recusa("Retorno vazio não permite finais", lambda: executar("ENTREGA", lambda *args: None))
    mock = {"id": "DECISAO_SIMULADA_MIDIA_100", "gate": "AUDIOVISUAL_APPROVAL", "origem": "FIXTURE",
            "resultado": "APROVADO", "episodio": CODE, "checkpoint_sha256": clin,
            "declaracao": "Somente para este ensaio isolado de mídia, aprovo a simulação da decisão."}
    testar_recusa("Decisão de outra versão", lambda: executar("ENTREGA", lambda *args: {**mock, "checkpoint_sha256": "0"*64}))
    testar_recusa("Resposta do avaliador", lambda: executar("ENTREGA", lambda *args: {**mock, "origem": "CHATGPT"}))
    av.gravar(event_path, mock)
    frame = ep / "Insumos/Cena01.png"
    original = frame.read_bytes()
    try:
        frame.write_bytes(original + b"ALTERACAO_SOMENTE_FIXTURE")
        testar_recusa("Arquivo de cena alterado após aprovação", lambda: executar("ENTREGA", prova))
    finally:
        frame.write_bytes(original)
    final = executar("ENTREGA", prova)
    times = [(ep / row["arquivo"]).stat().st_mtime_ns for row in final["arquivos"]]
    if executar("ENTREGA", prova) != final or times != [(ep / row["arquivo"]).stat().st_mtime_ns for row in final["arquivos"]]:
        raise AssertionError("Reentrega alterou a edição.")
    logs.append({"ensaio": "Repetição com conferência de todos os hashes e mtimes", "resultado": "SEM_DUPLICACAO"})
    testar_recusa("Revogação verificada mesmo após recibo", lambda: executar("ENTREGA", lambda *args: {**mock, "resultado": "REJEITADO"}))
    summary = {"escopo": "FICTICIO_IDENTIFICADO", "episodio": CODE, "sintese": "SAPI Microsoft Maria PT-BR",
               "modelo_acustico": "whisper.cpp small DTW em CPU", "previa": previa,
               "entrega": final, "ensaios": logs, "conteudo_decodificado": verificar_midias(ep, final), "nenhuma_decisao_real": True}
    av.gravar(ep.parent / "ACEITACAO_MIDIA.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--aceitacao", type=Path)
    parser.add_argument("--preparar", type=Path)
    args = parser.parse_args()
    if args.preparar:
        preparar(args.preparar.resolve())
    elif args.aceitacao:
        value = aceitar(args.aceitacao.resolve())
        print(json.dumps({k: value["entrega"][k] for k in ("estado", "episodio", "escopo", "publicado")}, ensure_ascii=False))
    else:
        unittest.main(argv=["entrega"], verbosity=2)


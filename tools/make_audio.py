"""Génère la voix enregistrée de l'appli : un mp3 par texte japonais que l'appli peut lire
(kana, kanji, phrases, répliques des scènes), dans audio/, et met à jour VOICE_FILES dans app/source.html.

Pourquoi : le bouton son reposait uniquement sur la voix japonaise du navigateur, absente sur beaucoup
d'appareils (Firefox, Windows sans pack japonais, certains Android) : le bouton restait muet.

Prononciation : on part du rōmaji affiché dans l'appli (converti en kana puis en phonèmes), pas d'une
devinette de dictionnaire, donc la voix dit exactement la lecture affichée (三 = san, 四 = yon).
Voix : Kokoro (licence Apache 2.0). Les textes courts sont vérifiés avec un logiciel de dictée japonais
(ReazonSpeech via sherpa-onnx) et on garde la voix et la vitesse les mieux reconnues.

Usage :
  pip install kokoro-onnx misaki fugashi unidic-lite jaconv mojimoji pyopenjtalk-plus sherpa-onnx soundfile
  python3 tools/make_audio.py MODELS_DIR
MODELS_DIR contient kokoro.onnx et voices.bin (github.com/thewh1teagle/kokoro-onnx, model-files-v1.0)
et sherpa-onnx-zipformer-ja-reazonspeech-2024-08-01/ (github.com/k2-fsa/sherpa-onnx, asr-models).
Il faut aussi ffmpeg et node. Puis : python3 tools/build.py
"""
import json, sys, os, re, hashlib, subprocess, unicodedata, difflib, pathlib, tempfile
import numpy as np, soundfile as sf, jaconv, pyopenjtalk, sherpa_onnx
from kokoro_onnx import Kokoro
from misaki import ja
ROOT = pathlib.Path(__file__).resolve().parent.parent
S = sys.argv[1]; OUT = ROOT / "audio"; OUT.mkdir(exist_ok=True)
TMP = tempfile.mkdtemp()
SRC = (ROOT / "app" / "source.html").read_text(encoding="utf-8")
EXTRACT = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const code = src.slice(src.indexOf('const HB = '), src.indexOf('const INTERVAL')) + '\n;({ITEMS, SCENES})';
const { ITEMS, SCENES } = vm.runInNewContext(code, {});
const L = [];
Object.values(ITEMS).forEach(it => L.push(it.cat === 'phrase' ? { t: it.jp, ro: it.ro, src: 'phrase' } : { t: it.c, ro: it.ro, src: it.cat }));
SCENES.forEach(sc => sc.steps.forEach(st => L.push({ t: st[0], ro: st[1], src: 'scene' })));
console.log(JSON.stringify({ L }));
"""
d = json.loads(subprocess.run(["node", "-e", EXTRACT, str(ROOT / "app" / "source.html")], capture_output=True, text=True, check=True).stdout)
K = Kokoro(f"{S}/kokoro.onnx", f"{S}/voices.bin"); G = ja.JAG2P()
M = f"{S}/sherpa-onnx-zipformer-ja-reazonspeech-2024-08-01"
ASR = sherpa_onnx.OfflineRecognizer.from_transducer(encoder=f"{M}/encoder-epoch-99-avg-1.int8.onnx", decoder=f"{M}/decoder-epoch-99-avg-1.onnx", joiner=f"{M}/joiner-epoch-99-avg-1.int8.onnx", tokens=f"{M}/tokens.txt", num_threads=4)
BASE = dict(zip("a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no ha hi fu he ho ma mi mu me mo ya yu yo ra ri ru re ro wa wo ga gi gu ge go za ji zu ze zo da de do ba bi bu be bo pa pi pu pe po".split(),
  "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをがぎぐげござじずぜぞだでどばびぶべぼぱぴぷぺぽ"))
for c, k in [("ky", "き"), ("sh", "し"), ("ch", "ち"), ("ny", "に"), ("hy", "ひ"), ("my", "み"), ("ry", "り"), ("gy", "ぎ"), ("j", "じ"), ("by", "び"), ("py", "ぴ")]:
    for v, s in zip("auo", "ゃゅょ"): BASE[c + v] = k + s
BASE.update({"je": "じぇ", "she": "しぇ", "che": "ちぇ", "fa": "ふぁ", "fi": "ふぃ", "fe": "ふぇ", "fo": "ふぉ", "ti": "てぃ", "di": "でぃ", "wi": "うぃ", "we": "うぇ", "tu": "とぅ"})
MAC = {"ā": "aー", "ī": "iー", "ū": "uー", "ē": "eー", "ō": "oー", "â": "aー", "ô": "oー", "û": "uー"}
def ro2kana(ro):
    s = ro.lower()
    for k, v in MAC.items(): s = s.replace(k, v)
    s = s.replace("-", "").replace("’", "'").replace("(…)", " ").replace("…", " ")
    out, i = "", 0
    while i < len(s):
        c = s[i]
        if c in "ー": out += "ー"; i += 1; continue
        if c == "'": i += 1; continue
        if not c.isalpha(): out += {",": "、", ".": "。", "?": "？", "!": "！"}.get(c, c); i += 1; continue
        if c == "n" and (i + 1 >= len(s) or s[i + 1] not in "aiueoy" or s[i + 1 : i + 2] == "'"):
            out += "ん"; i += 1; continue
        if c == "t" and s[i + 1 : i + 3] == "ch": out += "っ"; i += 1; continue
        if i + 1 < len(s) and s[i + 1] == c and c not in "aiueon": out += "っ"; i += 1; continue
        for L in (3, 2, 1):
            if s[i : i + L] in BASE: out += BASE[s[i : i + L]]; i += L; break
        else: raise ValueError(f"romaji? {ro!r} at {s[i:]!r}")
    return out
def kana2ph(kana):
    """kana words separated by spaces -> Kokoro phonemes, using misaki's own kana table."""
    toks = []
    for w in re.findall(r"[^\s、。？！]+|[、。？！]", kana):
        if w in "、。？！": toks.append({"、": ",", "。": ".", "？": "?", "！": "!"}[w]); continue
        toks.append(G._romaji_word(ja.Word(w, w, 6)))
    ph = " ".join(toks); ph = re.sub(r" ([,.?!])", r"\1", ph)
    return ph.replace("っ", "")
def norm(s):
    s = jaconv.kata2hira(unicodedata.normalize("NFKC", s))
    s = re.sub(r"[^ぁ-ゖ]", "", s)
    return s
def reading_of(text):  # recognizer output -> hiragana reading
    try: return norm(pyopenjtalk.g2p(text, kana=True))
    except Exception: return norm(text)
def flat(s):  # compare pronunciations loosely: long vowels and small tsu
    s = norm(s); s = re.sub(r"(?<=[おこそとのほもよろごぞどぼぽょ])う", "", s); s = re.sub(r"(?<=[えけせてねへめれげぜでべぺ])い", "", s)
    return s.replace("を", "お")
def synth(ph, voice, speed):
    a, sr = K.create(ph, voice=voice, speed=speed, lang="ja", is_phonemes=True)
    return np.concatenate([np.zeros(int(sr * .06), a.dtype), a, np.zeros(int(sr * .15), a.dtype)]), sr
def hear(a, sr):
    st = ASR.create_stream(); st.accept_waveform(sr, np.concatenate([np.zeros(sr // 2, "float32"), a.astype("float32"), np.zeros(sr // 2, "float32")])); ASR.decode_stream(st); return st.result.text
def score(target, heard):
    t, h = flat(target), flat(reading_of(heard)) if heard else ""
    if t == h: return 1.0
    return difflib.SequenceMatcher(None, t, h).ratio() * (0.95 if h.startswith(t) else 0.9)
VOICES = ["jf_alpha", "jf_nezumi", "jf_gongitsune", "jf_tebukuro", "jm_kumo"]
def clean(t): return re.sub(r"（…）", "", t).strip()
files, rows, done = {}, [], set()
for x in d["L"]:
    text = clean(x["t"]); kana = ro2kana(x["ro"]); ph = kana2ph(kana)
    key = hashlib.sha1(ph.encode()).hexdigest()[:10]; files[text] = key
    if key in done: continue
    done.add(key)
    if (OUT / f"{key}.mp3").exists(): continue  # déjà généré (même prononciation)
    short = x["src"] in ("kana", "kanji")
    cands = [(v, sp, p2) for p2 in ([ph, ph + "ː"] if x["src"] == "kana" else [ph]) for v in VOICES for sp in (0.9, 0.75)] if short else [("jf_alpha", 0.9, ph), ("jf_alpha", 0.8, ph), ("jf_nezumi", 0.9, ph)]
    best = None
    for v, sp, p2 in cands:
        a, sr = synth(p2, v, sp); heard = hear(a, sr); sc = score(kana, heard)
        if not best or sc > best[0] + 1e-9: best = (sc, v, sp, a, sr, heard)
        if sc >= 1.0: break
    sc, v, sp, a, sr, heard = best
    wav = os.path.join(TMP, key + ".wav"); sf.write(wav, a, sr)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-ac", "1", "-ar", "24000", "-c:a", "libmp3lame", "-b:a", "48k", str(OUT / f"{key}.mp3")], check=True)
    print(f"{sc:.2f} {v:13} {sp} | {text} | {kana} | {heard}", flush=True)
for f in OUT.glob("*.mp3"):
    if f.stem not in done: f.unlink()  # plus utilisé
line = "const VOICE_FILES = " + json.dumps(files, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + ";"
SRC = re.sub(r"^const VOICE_FILES = .*;$", lambda m: line, SRC, count=1, flags=re.M)
(ROOT / "app" / "source.html").write_text(SRC, encoding="utf-8")
print(len(files), "textes,", len(done), "fichiers dans audio/")

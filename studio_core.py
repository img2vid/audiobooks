"""Audiobook Studio: native-notebook processing, no web server."""
from pathlib import Path
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
import asyncio, difflib, hashlib, json, re, subprocess, unicodedata
from collections import Counter
import numpy as np
import soundfile as sf

LANG = {
    "en": ("English","a",["en"],"eng","en_US"),
    "hi": ("Hindi","h",["en","hi"],"hin+eng","hi_IN"),
    "es": ("Spanish","e",["es"],"spa","es_ES"),
    "fr": ("French","f",["fr"],"fra","fr_FR"),
    "it": ("Italian","i",["it"],"ita","it_IT"),
    "pt": ("Portuguese","p",["pt"],"por","pt_PT"),
    "ja": ("Japanese","j",["ja","en"],"jpn","ja_JP"),
    "zh": ("Chinese","z",["ch_sim","en"],"chi_sim","zh_CN"),
    "de": ("German","",["de"],"deu","de_DE"),
    "ru": ("Russian","",["ru"],"rus","ru_RU"),
    "ar": ("Arabic","",["ar"],"ara","ar_SA")
}
VOICES = {
    "a": "af_heart af_bella af_nicole af_aoede af_kore af_sarah af_nova af_sky af_alloy af_jessica af_river am_adam am_fenrir am_michael am_puck am_echo am_eric am_liam am_onyx am_santa",
    "b": "bf_alice bf_emma bf_isabella bf_lily bm_fable bm_george bm_lewis bm_daniel",
    "e": "ef_dora em_alex em_santa", "f": "ff_siwis",
    "h": "hf_alpha hf_beta hm_omega hm_psi",
    "i": "if_sara im_nicola", "p": "pf_dora pm_alex pm_santa",
    "j": "jf_alpha jf_gongitsune jf_nebula jf_tebukuro jm_kumo",
    "z": "zf_xiaobei zf_xiaoni zf_xiaoxiao zf_xiaoyi zm_yunjian zm_yunxi zm_yunxia zm_yunyang"
}
EDGE_DEFAULT = {"en":"en-US-AriaNeural","hi":"hi-IN-SwaraNeural","es":"es-ES-ElviraNeural","fr":"fr-FR-DeniseNeural","it":"it-IT-ElsaNeural","pt":"pt-BR-FranciscaNeural","ja":"ja-JP-NanamiNeural","zh":"zh-CN-XiaoxiaoNeural","de":"de-DE-KatjaNeural","ru":"ru-RU-SvetlanaNeural","ar":"ar-SA-HamedNeural"}
RATE = 24000

def gpu():
    import torch
    return torch.cuda.is_available()

def run(*cmd, **kw):
    return subprocess.run([str(x) for x in cmd], check=True, **kw)

def async_call(coro):
    # IPython already owns an event loop; isolate async network calls.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()

@lru_cache(maxsize=2)
def reader(language):
    import easyocr
    return easyocr.Reader(LANG[language][2], gpu=gpu(), verbose=False)

def extract(path, language="en", force_ocr=False, dpi=300, use_easyocr=True):
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        import fitz, io, pytesseract
        from PIL import Image, ImageOps
        pages = []
        with fitz.open(path) as doc:
            for i, p in enumerate(doc):
                text = p.get_text(sort=True).strip()
                if force_ocr or len(text) < 30:
                    im = ImageOps.autocontrast(Image.open(io.BytesIO(p.get_pixmap(dpi=dpi).tobytes("png"))).convert("L"))
                    try:
                        if not use_easyocr:
                            raise RuntimeError("CPU OCR selected")
                        boxes = reader(language).readtext(np.asarray(im), detail=1, paragraph=False, workers=0)
                        lines = []
                        for box, word, confidence in sorted(boxes, key=lambda b:(min(pt[1] for pt in b[0]), min(pt[0] for pt in b[0]))):
                            top = min(pt[1] for pt in box)
                            left = min(pt[0] for pt in box)
                            height = max(pt[1] for pt in box)-top
                            if not word.strip(): continue
                            match = next((l for l in reversed(lines[-5:]) if abs(l[0]-top) < .55*max(height,l[1],1)), None)
                            if match is None:
                                lines.append([top,height,[(left,word)]])
                            else:
                                match[2].append((left,word))
                        text = "\n".join(" ".join(w for _,w in sorted(l[2])) for l in lines)
                        if not text.strip(): raise RuntimeError("No OCR output")
                    except Exception as e:
                        print("Page",i+1,"Tesseract fallback:",e)
                        text = pytesseract.image_to_string(im, lang=LANG[language][3])
                pages.append(text)
                print(f"Page {i+1}/{len(doc)}", flush=True)
        text = "\n\n".join(pages)
    elif ext == ".docx":
        from docx import Document
        doc = Document(path)
        text = "\n\n".join(p.text for p in doc.paragraphs)
    elif ext == ".epub":
        from ebooklib import epub
        from bs4 import BeautifulSoup
        book = epub.read_epub(str(path),options={"ignore_ncx":True})
        parts = []
        for idref, _ in book.spine:
            item = book.get_item_with_id(idref)
            if item is None: continue
            soup = BeautifulSoup(item.get_content(),"html.parser")
            for tag in soup(["script","style","head","nav"]): tag.decompose()
            parts.append(soup.get_text("\n",strip=True))
        text = "\n\n".join(parts)
    elif ext in {".html",".htm"}:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(path.read_bytes(),"html.parser")
        for tag in soup(["script","style","head","nav"]): tag.decompose()
        text = soup.get_text("\n",strip=True)
    elif ext == ".rtf":
        from striprtf.striprtf import rtf_to_text
        text = rtf_to_text(path.read_text(errors="replace"))
    elif ext in {".txt",".md"}:
        text = path.read_text(encoding="utf-8-sig",errors="replace")
    else:
        raise ValueError("Unsupported input format: "+ext)
    text = text.replace("\r\n","\n").replace("\r","\n").replace("\u00ad","").replace("\u00a0"," ")
    for a,b in zip("ﬀﬁﬂﬃﬄ",("ff","fi","fl","ffi","ffl")): text=text.replace(a,b)
    if not text.strip(): raise ValueError("No text extracted")
    return text.strip()

def correct(text,language="en",protected="",dictionary=True):
    """Conservative, offline dictionary correction; always review the result."""
    from importlib.resources import files
    from symspellpy import SymSpell, Verbosity
    report = []
    text = unicodedata.normalize("NFC",text)
    text = re.sub(r"(?<=\w)-\n(?=[a-z])","",text)
    text = re.sub(r"[ \t]+(?=\n)","",text)
    text = re.sub(r"\n{3,}","\n\n",text)
    if not dictionary: return text,report
    tokens = re.findall(r"[^\W\d_]+",text,re.UNICODE)
    counts=Counter(w.casefold() for w in tokens)
    protect={w.casefold() for w in re.split(r"[\s,]+",protected) if w}
    candidates=sorted({w for w in tokens if w.islower() and len(w)>=5 and counts[w.casefold()]==1 and w.casefold() not in protect})
    if not candidates: return text,report
    # Hunspell bulk validation avoids replacing correctly spelled rare words.
    hun=LANG[language][4]
    try:
        unknown=set(run("hunspell","-l","-d",hun,input="\n".join(candidates),text=True,capture_output=True).stdout.splitlines())
    except (OSError,subprocess.CalledProcessError):
        unknown=set(candidates) if language=="en" else set()
    replacements={}
    if language=="en":
        sym=SymSpell(max_dictionary_edit_distance=1,prefix_length=7)
        with files("symspellpy").joinpath("frequency_dictionary_en_82_765.txt").open("r",encoding="utf8") as f:
            sym.load_dictionary(f,0,1)
        for w in candidates:
            if w not in unknown: continue
            suggestions=sym.lookup(w,Verbosity.CLOSEST,max_edit_distance=1,include_unknown=False)
            if len(suggestions)==1 and suggestions[0].distance==1 and suggestions[0].count>=10000:
                replacements[w]=suggestions[0].term
    else:
        # Hunspell provides language-specific suggestions. Only unambiguous single-word ones.
        for w in candidates:
            if w not in unknown: continue
            try:
                result=run("hunspell","-a","-d",hun,input=w+"\n",text=True,capture_output=True).stdout
                suggestions=[l.split(": ",1)[1].split(", ") for l in result.splitlines() if l.startswith("& ") and ": " in l]
                if len(suggestions)==1 and len(suggestions[0])==1 and suggestions[0][0].isalpha():
                    replacements[w]=suggestions[0][0]
            except (OSError,subprocess.CalledProcessError): break
    for w,new in sorted(replacements.items()):
        report.append(w+" -> "+new)
    return re.sub(r"[^\W\d_]+",lambda m:replacements.get(m.group(),m.group()),text),report

def split_chapters(text,auto=False,manual="",custom_regex="",every=0):
    if every:
        if every<50: raise ValueError("Choose at least 50 words per chapter")
        words=text.split()
        return [{"title":f"Chapter {i//every+1}","text":" ".join(words[i:i+every])} for i in range(0,len(words),every)]
    chapters=[]; title="Opening"; body=[]
    markers={x.strip() for x in manual.splitlines() if x.strip()}
    rx=re.compile(custom_regex,re.I) if custom_regex else None
    def flush():
        if "".join(body).strip(): chapters.append({"title":title,"text":"\n".join(body).strip()})
    for line in text.splitlines():
        s=line.strip()
        mark=re.fullmatch(r"={2,}\s*(.+?)\s*={2,}",s)
        automatic=auto and re.fullmatch(r"(?:chapter|part|book)\s+(?:\d+|[ivxlcdm]+|[a-z-]+)(?:\s*[:.—–-].*)?|prologue|epilogue|preface|introduction|conclusion",s,re.I)
        if mark or s in markers or automatic or (rx and rx.search(s)):
            flush(); body=[]; title=mark.group(1) if mark else s
        else: body.append(line)
    flush()
    if not chapters: raise ValueError("No chapter text")
    return chapters

def voices(engine,language):
    if engine=="kokoro":
        code=LANG[language][1]
        return (VOICES.get(code,"")+" "+(VOICES["b"] if code=="a" else "")).split()
    import edge_tts
    try:
        return [v["ShortName"] for v in async_call(edge_tts.list_voices()) if v["ShortName"].startswith(language+"-")]
    except Exception:
        return [EDGE_DEFAULT[language]]

def chunks(text,size=420):
    # Preserve the exact non-whitespace token sequence.
    buf=""
    for word in text.split():
        if buf and len(buf)+len(word)+1>size:
            yield buf; buf=""
        buf=(buf+" "+word).strip()
        if len(buf)>size and len(word)>size:
            # Long unspaced CJK text is split by character rather than sent as a giant chunk.
            for i in range(0,len(buf),size): yield buf[i:i+size]
            buf=""
    if buf: yield buf

def source_words(text,language):
    if language in ("zh","ja"):
        return re.findall(r"[\u3400-\u9fff\u3040-\u30ff]|[^\s\u3400-\u9fff\u3040-\u30ff]+",text)
    return text.split()

def norm(w):
    return re.sub(r"[^\w]","",w.casefold())

@lru_cache(maxsize=2)
def pipeline(code):
    from kokoro import KPipeline
    return KPipeline(lang_code=code,device="cuda" if gpu() else "cpu")

@lru_cache(maxsize=2)
def whisper(size,device):
    from faster_whisper import WhisperModel
    return WhisperModel(size,device=device,compute_type="float16" if device=="cuda" else "int8")

def recognize(audio,language,size):
    from scipy.signal import resample_poly
    audio=resample_poly(audio,2,3).astype(np.float32)
    device="cuda" if gpu() else "cpu"
    try:
        segs,_=whisper(size,device).transcribe(audio,language=language,word_timestamps=True,condition_on_previous_text=False)
        return [(w.word.strip(),float(w.start),float(w.end)) for seg in segs for w in (seg.words or []) if w.word.strip()]
    except Exception:
        if device=="cpu": raise
        print("CUDA alignment unavailable; retrying on CPU")
        segs,_=whisper(size,"cpu").transcribe(audio,language=language,word_timestamps=True,condition_on_previous_text=False)
        return [(w.word.strip(),float(w.start),float(w.end)) for seg in segs for w in (seg.words or []) if w.word.strip()]

async def edge_audio(text,voice,speed):
    import edge_tts, inspect
    kw={}
    if "boundary" in inspect.signature(edge_tts.Communicate.__init__).parameters: kw["boundary"]="WordBoundary"
    com=edge_tts.Communicate(text,voice=voice,rate=f"{round((speed-1)*100):+d}%",**kw)
    data=bytearray(); spoken=[]
    async for c in com.stream():
        if c["type"]=="audio": data.extend(c["data"])
        elif c["type"]=="WordBoundary":
            start=c["offset"]/1e7
            spoken.append((c["text"],start,start+c["duration"]/1e7))
    if not data: raise RuntimeError("No Edge audio received")
    raw=run("ffmpeg","-v","error","-f","mp3","-i","pipe:0","-ar",RATE,"-ac",1,"-f","f32le","pipe:1",input=bytes(data),capture_output=True).stdout
    return np.frombuffer(raw,dtype=np.float32).copy(),spoken

def align(source,spoken,duration):
    # Use matching recognized words as anchors, interpolate only between anchors.
    # At least one positive interval per displayed token, with monotonic boundaries.
    n=len(source)
    if not n: return []
    anchors={0:0.0,n:duration}
    for a,b,k in difflib.SequenceMatcher(None,[norm(w) for w in source],[norm(w[0]) for w in spoken],autojunk=False).get_matching_blocks():
        for j in range(k):
            if a+j>0: anchors[a+j]=min(duration,max(0.0,spoken[b+j][1]))
    idx=sorted(anchors)
    times=np.interp(np.arange(n+1),idx,[anchors[i] for i in idx])
    times=np.maximum.accumulate(times)
    return [{"w":word,"start":float(times[i]),"end":float(times[i+1])} for i,word in enumerate(source)]

def narrate(text,language,engine,voice,speed,wav,timings,model="small"):
    wav=Path(wav); timings=Path(timings); wav.parent.mkdir(parents=True,exist_ok=True)
    tmp=wav.with_suffix(".partial.wav"); all_words=[]; offset=0.0
    if speed<0.5 or speed>2: raise ValueError("Speed must be 0.5–2.0")
    with sf.SoundFile(tmp,"w",samplerate=RATE,channels=1,subtype="PCM_16") as f:
        for i,chunk in enumerate(chunks(text),1):
            if engine=="kokoro":
                code=voice[0]
                if voice not in voices(engine,language): raise ValueError("Invalid Kokoro voice for language")
                segments=[]
                for result in pipeline(code)(chunk,voice=voice,speed=speed):
                    if result.audio is None: continue
                    audio=result.audio.detach().cpu().numpy() if hasattr(result.audio,"detach") else np.asarray(result.audio)
                    segments.append(np.asarray(audio,dtype=np.float32).reshape(-1))
                if not segments: raise RuntimeError("Kokoro generated no audio")
                audio=np.concatenate(segments)
                spoken=recognize(audio,language,model)
            elif engine=="edge":
                audio,spoken=async_call(edge_audio(chunk,voice,speed))
                if not spoken: spoken=recognize(audio,language,model)
            else: raise ValueError("Unknown narration engine")
            if len(audio)==0 or not np.isfinite(audio).all(): raise RuntimeError("Empty or invalid audio")
            dur=len(audio)/RATE
            local=align(source_words(chunk,language),spoken,dur)
            for w in local:
                w["start"]+=offset; w["end"]+=offset
            all_words.extend(local); f.write(np.clip(audio,-1,1)); offset+=dur
            print(f"Chunk {i}: {offset:.1f}s",flush=True)
    if not all_words: raise RuntimeError("No word timings generated")
    tmp.replace(wav)
    timings.write_text(json.dumps({"words":all_words,"duration":offset,"engine":engine,"voice":voice},ensure_ascii=False),encoding="utf8")

def ass_time(s):
    cs=max(0,round(s*100)); h,cs=divmod(cs,360000); m,cs=divmod(cs,6000); sec,cs=divmod(cs,100)
    return f"{h}:{m:02}:{sec:02}.{cs:02}"

def esc(s):
    return s.replace("\\","＼").replace("{","｛").replace("}","｝").replace("\n",r"\N")

def subtitles(words,title,out,cover_seconds=3,font="DejaVu Sans",size=92,accent="FFD500"):
    # Font fallback can be chosen by the user in the notebook.
    if not re.fullmatch(r"[0-9A-Fa-f]{6}",accent): raise ValueError("Accent must be a six-digit hex color")
    if "," in font or "\n" in font: raise ValueError("Invalid font")
    bgr=accent[4:6]+accent[2:4]+accent[:2]
    header=f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Word,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,5,45,45,45,1
Style: Title,{font},48,&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,3,2,8,45,45,40,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events=[]
    if cover_seconds>0:
        events.append(f"Dialogue: 0,{ass_time(0)},{ass_time(cover_seconds)},Title,,0,0,0,,{esc(title)}")
    for w in words:
        start=w["start"]+cover_seconds; end=w["end"]+cover_seconds
        if end-start<.02: continue
        word=w["w"]; k=min(len(word)-1,max(0,len(word)//3))
        if not word: continue
        mark=esc(word[:k])+r"{\c&H"+bgr+r"&}"+esc(word[k])+r"{\c&HFFFFFF&}"+esc(word[k+1:])
        events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Word,,0,0,0,,{mark}")
    Path(out).write_text(header+"\n".join(events)+"\n",encoding="utf8")

def render(cover,wav,timing,title,out,cover_seconds=3,font="DejaVu Sans",size=92,accent="FFD500",preset="veryfast"):
    from PIL import Image,ImageOps,ImageFilter
    cover=Path(cover); wav=Path(wav); out=Path(out).resolve()
    work=out.parent/(out.stem+"_work"); work.mkdir(parents=True,exist_ok=True)
    with Image.open(cover) as im:
        im=ImageOps.exif_transpose(im).convert("RGB")
        bg=ImageOps.fit(im,(1280,720)).filter(ImageFilter.GaussianBlur(24))
        fg=ImageOps.contain(im,(1280,720)); bg.paste(fg,((1280-fg.width)//2,(720-fg.height)//2))
        bg.save(work/"cover.png")
    data=json.loads(Path(timing).read_text(encoding="utf8"))
    subtitles(data["words"],title,work/"words.ass",cover_seconds,font,size,accent)
    tmp=out.with_suffix(".partial.mp4")
    run("ffmpeg","-y","-v","error","-loop",1,"-framerate",24,"-i","cover.png","-i",wav.resolve(),"-vf","subtitles=words.ass,format=yuv420p","-af",f"adelay={round(cover_seconds*1000)}:all=1","-t",f"{data['duration']+cover_seconds:.3f}","-c:v","libx264","-preset",preset,"-crf",21,"-pix_fmt","yuv420p","-c:a","aac","-b:a","160k","-ar",48000,"-movflags","+faststart",tmp,cwd=work)
    tmp.replace(out)
    return out

def concat(parts,out):
    out=Path(out).resolve()
    listing=out.parent/"concat.txt"
    # The notebook creates ASCII filenames and never interpolates user input into a shell.
    listing.write_text("\n".join("file '"+str(Path(p).resolve()).replace("'","'\\''")+"'" for p in parts)+"\n",encoding="utf8")
    tmp=out.with_suffix(".partial.mp4")
    run("ffmpeg","-y","-v","error","-f","concat","-safe",0,"-i",listing,"-c","copy","-movflags","+faststart",tmp)
    tmp.replace(out)
    return out

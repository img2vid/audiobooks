"""Audiobook Studio: native-notebook processing, no web server."""
from pathlib import Path
from functools import lru_cache
import difflib, hashlib, json, re, subprocess, unicodedata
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
RATE = 24000

def gpu():
    import torch
    return torch.cuda.is_available()

def run(*cmd, **kw):
    return subprocess.run([str(x) for x in cmd], check=True, **kw)

@lru_cache(maxsize=2)
def reader(language):
    import easyocr
    return easyocr.Reader(LANG[language][2], gpu=gpu(), verbose=False)

def read_text_file(path, encoding="auto"):
    import codecs
    from charset_normalizer import from_bytes
    data = Path(path).read_bytes()
    if not data: raise ValueError("The uploaded file is empty.")
    if encoding.lower() != "auto":
        text = data.decode(encoding, errors="strict")
    elif data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        text = data.decode("utf-32")
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
            if "\x00" in text: raise UnicodeError("Possible UTF-16 or binary")
        except UnicodeError:
            if b"\x00" in data:
                sample = data[:8192]
                even = sample[::2].count(0) / max(1,len(sample[::2]))
                odd = sample[1::2].count(0) / max(1,len(sample[1::2]))
                if odd > .25 and even < .05: text = data.decode("utf-16-le")
                elif even > .25 and odd < .05: text = data.decode("utf-16-be")
                else: raise ValueError("Binary data or an unrecognized text encoding. Select a text encoding explicitly if this is a text file.")
            else:
                best = from_bytes(data).best()
                if best is None or best.chaos > .20:
                    raise ValueError("Could not detect the text encoding. Choose it explicitly in Cell 2.")
                text = str(best)
                print("Detected encoding:", best.encoding, flush=True)
    if "\x00" in text or sum(ord(c)<32 and c not in "\n\r\t\f" for c in text) > max(2,len(text)*.01):
        raise ValueError("The file contains binary data, not readable text.")
    return text

def ocr_image(im, language, use_easyocr):
    from PIL import ImageOps
    import pytesseract
    im = ImageOps.autocontrast(ImageOps.exif_transpose(im).convert("L"))
    if use_easyocr:
        try:
            boxes = reader(language).readtext(np.asarray(im), detail=1, paragraph=False, workers=0)
            lines = []
            for box, word, confidence in sorted(boxes, key=lambda b:(min(pt[1] for pt in b[0]),min(pt[0] for pt in b[0]))):
                top = min(pt[1] for pt in box)
                left = min(pt[0] for pt in box)
                height = max(pt[1] for pt in box)-top
                if not word.strip(): continue
                match = next((l for l in reversed(lines[-5:]) if abs(l[0]-top) < .55*max(height,l[1],1)),None)
                if match is None: lines.append([top,height,[(left,word)]])
                else: match[2].append((left,word))
            text = "\n".join(" ".join(w for _,w in sorted(l[2])) for l in lines)
            if text.strip(): return text
        except Exception as exc:
            print("EasyOCR fallback:", exc, flush=True)
    return pytesseract.image_to_string(im,lang=LANG[language][3])

def extract(path, language="en", force_ocr=False, dpi=300, use_easyocr=True, encoding="auto"):
    import csv, io, shutil, tempfile, zipfile
    from pathlib import Path
    from bs4 import BeautifulSoup
    from PIL import Image, ImageSequence, UnidentifiedImageError
    path = Path(path)
    ext = path.suffix.lower()
    with path.open("rb") as fp: magic = fp.read(16)
    # Accept PDFs and common packaged office/ebook files even if renamed.
    if magic.startswith(b"%PDF-"): ext = ".pdf"
    elif zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "word/document.xml" in names: ext = ".docx"
            elif "ppt/presentation.xml" in names: ext = ".pptx"
            elif "xl/workbook.xml" in names: ext = ".xlsx"
            elif "META-INF/container.xml" in names: ext = ".epub"
            elif "content.xml" in names and "mimetype" in names:
                mime = z.read("mimetype")[:200]
                ext = {b"application/vnd.oasis.opendocument.text":".odt",b"application/vnd.oasis.opendocument.spreadsheet":".ods",b"application/vnd.oasis.opendocument.presentation":".odp"}.get(mime,ext)
    if ext == ".pdf":
        import fitz
        pages=[]
        with fitz.open(path) as doc:
            if doc.needs_pass: raise ValueError("Unlock the password-protected PDF before importing it.")
            for i,p in enumerate(doc):
                text = p.get_text(sort=True).strip()
                if force_ocr or len(text)<30:
                    with Image.open(io.BytesIO(p.get_pixmap(dpi=dpi).tobytes("png"))) as im:
                        text=ocr_image(im,language,use_easyocr)
                pages.append(text)
                print(f"Page {i+1}/{len(doc)}",flush=True)
        text="\n\n".join(pages)
    elif ext in {".docx",".docm",".dotx",".dotm"}:
        # Read OOXML without executing macros. Preserve paragraph/table order.
        from defusedxml.ElementTree import fromstring
        ns="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        with zipfile.ZipFile(path) as z:
            doc=fromstring(z.read("word/document.xml"))
        paragraphs=[]
        for p in doc.iter(ns+"p"):
            line="".join(n.text or "" if n.tag==ns+"t" else "\t" if n.tag==ns+"tab" else "\n" if n.tag in (ns+"br",ns+"cr") else "" for n in p.iter())
            if line.strip(): paragraphs.append(line)
        text="\n\n".join(paragraphs)
    elif ext == ".epub":
        from ebooklib import epub
        book=epub.read_epub(str(path),options={"ignore_ncx":True})
        parts=[]
        for idref,_ in book.spine:
            item=book.get_item_with_id(idref)
            if item is None: continue
            soup=BeautifulSoup(item.get_content(),"html.parser")
            for tag in soup(["script","style","head","nav"]): tag.decompose()
            parts.append(soup.get_text("\n",strip=True))
        text="\n\n".join(parts)
    elif ext in {".html",".htm",".xhtml",".mhtml",".mht"}:
        if ext in {".mhtml",".mht"}:
            from email import policy
            from email.parser import BytesParser
            message=BytesParser(policy=policy.default).parsebytes(path.read_bytes())
            body=message.get_body(preferencelist=("html","plain"))
            if body is None: raise ValueError("No readable MHTML body.")
            raw=body.get_content()
        else: raw=path.read_bytes()
        soup=BeautifulSoup(raw,"html.parser")
        for tag in soup(["script","style","head","nav"]): tag.decompose()
        text=soup.get_text("\n",strip=True)
    elif ext == ".rtf" or magic.startswith(b"{\\rtf"):
        from striprtf.striprtf import rtf_to_text
        text=rtf_to_text(path.read_bytes().decode("latin-1"))
    elif ext in {".odt",".ods",".odp",".ott",".ots",".otp",".fodt",".fods",".fodp"}:
        from defusedxml.ElementTree import fromstring
        ns="{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
        if ext.startswith(".fo"): doc=fromstring(path.read_bytes())
        else:
            with zipfile.ZipFile(path) as z: doc=fromstring(z.read("content.xml"))
        text="\n\n".join("".join(p.itertext()) for p in doc.iter() if p.tag in {ns+"p",ns+"h"})
    elif ext in {".pptx",".pptm",".ppsx",".ppsm"}:
        from defusedxml.ElementTree import fromstring
        ns="{http://schemas.openxmlformats.org/drawingml/2006/main}"
        with zipfile.ZipFile(path) as z:
            names=sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml",n)),key=lambda n:int(re.search(r"(\d+)\.xml$",n).group(1)))
            text="\n\n".join("\n".join("".join(t.text or "" for t in p.iter(ns+"t")) for p in fromstring(z.read(n)).iter(ns+"p")) for n in names)
    elif ext in {".xlsx",".xlsm",".xltx",".xltm"}:
        from openpyxl import load_workbook
        # File handle also supports OOXML spreadsheets with nonstandard names.
        with path.open("rb") as fp:
            book=load_workbook(fp,read_only=True,data_only=True)
            try:
                text="\n\n".join(sheet.title+"\n"+"\n".join(" | ".join(str(v) for v in row if v is not None) for row in sheet.iter_rows(values_only=True) if any(v is not None for v in row)) for sheet in book.worksheets)
            finally: book.close()
    elif ext in {".csv",".tsv"}:
        raw=read_text_file(path,encoding)
        text="\n".join(" | ".join(row) for row in csv.reader(io.StringIO(raw),delimiter="\t" if ext==".tsv" else ","))
    elif ext in {".xml",".fb2",".opml",".xlf",".xliff"}:
        from defusedxml.ElementTree import fromstring
        doc=fromstring(path.read_bytes())
        if ext==".fb2":
            parts=[e for e in doc.iter() if e.tag.split("}")[-1]=="body"]
            paragraphs=[e for body in parts for e in body.iter() if e.tag.split("}")[-1] in ("p","subtitle","v")]
            text="\n\n".join("".join(e.itertext()) for e in paragraphs)
        else: text="\n".join(t.strip() for t in doc.itertext() if t.strip())
    elif ext in {".doc",".dot",".xls",".xlsb",".ppt",".pps",".wps",".wpd",".pages",".numbers",".key"}:
        if not shutil.which("libreoffice"):
            raise ValueError("This legacy Office format requires the optional LibreOffice converter. Enable install_extended_converters in Cell 1 and rerun.")
        with tempfile.TemporaryDirectory() as tmp:
            # Convert to PDF so text and scanned pages share the same extraction path.
            result=run("libreoffice","-env:UserInstallation="+(Path(tmp)/"profile").as_uri(),"--headless","--convert-to","pdf","--outdir",tmp,path.resolve(),capture_output=True,text=True,timeout=180)
            converted=Path(tmp)/(path.stem+".pdf")
            if not converted.exists(): raise ValueError("LibreOffice could not convert this file: "+result.stdout[-400:])
            text=extract(converted,language,force_ocr,dpi,use_easyocr,encoding)
    elif ext in {".mobi",".azw",".azw3",".prc",".lit",".pdb",".lrf",".rb",".tcr",".djvu",".djv",".cbz",".cbr",".chm"}:
        if not shutil.which("ebook-convert"):
            raise ValueError("This ebook format requires the optional Calibre converter. Enable install_extended_converters in Cell 1 and rerun.")
        with tempfile.TemporaryDirectory() as tmp:
            converted=Path(tmp)/"book.epub"
            run("ebook-convert",path.resolve(),converted,timeout=300)
            text=extract(converted,language,force_ocr,dpi,use_easyocr,encoding)
    else:
        # Detect images by contents, not filename, including multipage TIFF.
        try: image=Image.open(path)
        except (UnidentifiedImageError,OSError): image=None
        if image is not None:
            with image:
                pages=[]
                for i,frame in enumerate(ImageSequence.Iterator(image),1):
                    pages.append(ocr_image(frame,language,use_easyocr))
                    print("Image page",i,flush=True)
                text="\n\n".join(pages)
        elif ext in {".mp3",".wav",".m4a",".ogg",".opus",".flac",".aac",".wma",".mp4",".mkv",".webm",".mov",".avi",".mpeg",".mpg"}:
            raise ValueError("Audio and video are not text documents. Transcribe them to TXT first.")
        elif zipfile.is_zipfile(path) or magic.startswith((b"Rar!",b"7z\xbc\xaf\x27\x1c",b"\x1f\x8b",b"\x7fELF",b"MZ",b"\xd0\xcf\x11\xe0")):
            raise ValueError("Unsupported binary/container format. Extract the documents or convert the file to PDF or TXT first.")
        else:
            # TXT, Markdown, JSON, source files, logs, subtitles and arbitrary extensions.
            text=read_text_file(path,encoding)
    text=text.replace("\r\n","\n").replace("\r","\n").replace("\u00ad","").replace("\u00a0"," ")
    for a,b in zip("ﬀﬁﬂﬃﬄ",("ff","fi","fl","ffi","ffl")): text=text.replace(a,b)
    if not text.strip(): raise ValueError("No readable text extracted. Check the file, OCR language or encoding.")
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

# Kokoro ONNX avoids the PyTorch Kokoro package's Python-version restrictions.
ONNX_LANG = {"en":"en-us","es":"es","fr":"fr-fr","it":"it","pt":"pt-br","hi":"hi"}
ESPEAK_LANG = {"en":"en-us","hi":"hi","es":"es","fr":"fr-fr","it":"it","pt":"pt","ja":"ja","zh":"cmn","de":"de","ru":"ru","ar":"ar"}

def engine_available(engine, language):
    import importlib, shutil
    if engine=="espeak":
        return shutil.which("espeak-ng") is not None and language in ESPEAK_LANG
    if engine=="kokoro_onnx":
        if language not in ONNX_LANG: return False
        module, attribute = "kokoro_onnx", "Kokoro"
    else: return False
    try:
        getattr(importlib.import_module(module),attribute)
        return True
    except Exception as exc:
        print(f"{engine} unavailable: {type(exc).__name__}: {exc}",flush=True)
        return False

def select_offline_engine(language):
    for engine in ("kokoro_onnx","espeak"):
        if engine_available(engine,language):
            return engine
    raise RuntimeError("No offline speech engine available. Run Cell 1 again.")

@lru_cache(maxsize=1)
def onnx_pipeline():
    import os, urllib.request, shutil
    from kokoro_onnx import Kokoro
    cache=Path(os.environ.get("AUDIOBOOK_MODEL_CACHE",str(Path.home()/".cache"/"audiobook-studio")))/"kokoro-onnx-v1.0"
    cache.mkdir(parents=True,exist_ok=True)
    base="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/"
    for name in ("kokoro-v1.0.onnx","voices-v1.0.bin"):
        dest=cache/name
        if dest.is_file() and dest.stat().st_size>1000000: continue
        print("Downloading offline speech model:",name,flush=True)
        tmp=dest.with_suffix(dest.suffix+".partial")
        try:
            with urllib.request.urlopen(base+name,timeout=120) as response, tmp.open("wb") as out:
                shutil.copyfileobj(response,out,1024*1024)
            if tmp.stat().st_size<1000000: raise RuntimeError("Incomplete speech model download")
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)
    # CPU execution is deliberately reliable on Colab without CUDA ONNX libraries.
    # OCR and Whisper may still use the GPU.
    return Kokoro(str(cache/"kokoro-v1.0.onnx"),str(cache/"voices-v1.0.bin"))

def resample_audio(audio, sample_rate):
    from math import gcd
    from scipy.signal import resample_poly
    audio=np.asarray(audio,dtype=np.float32)
    if sample_rate==RATE: return audio
    g=gcd(int(sample_rate),RATE)
    return resample_poly(audio,RATE//g,int(sample_rate)//g).astype(np.float32)

def espeak_audio(text,voice,speed):
    import io
    data=run("espeak-ng","-v",voice,"-s",round(175*speed),"--stdout","--stdin",
             input=text.encode("utf-8"),capture_output=True).stdout
    audio,rate=sf.read(io.BytesIO(data),dtype="float32")
    return resample_audio(audio,rate)

def local_word_timings(audio,language,model):
    try:
        return recognize(audio,language,model)
    except Exception as exc:
        # No external service receives the text. Video still works with approximate timing.
        print("WARNING: local speech alignment failed; using approximate word timing:",exc,flush=True)
        return []

def voices(engine,language):
    if engine=="kokoro_onnx":
        if language not in ONNX_LANG: return []
        code=LANG[language][1]
        return (VOICES.get(code,"")+" "+(VOICES["b"] if code=="a" else "")).split()
    if engine=="espeak":
        code=ESPEAK_LANG.get(language)
        return [code,code+"+m1",code+"+m3",code+"+f1",code+"+f3"] if code else []
    raise ValueError("Unsupported local speech engine: "+engine)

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

# OpenAI's open-source Whisper runs on the Colab machine. Model files
# are downloaded from its official static model CDN during preparation,
# not from Hugging Face and not through a hosted transcription service.
def prepare_alignment(size):
    if size=="approximate": return False
    try:
        import whisper as local_whisper
        import os
        cache=Path(os.environ.get("AUDIOBOOK_MODEL_CACHE",str(Path.home()/".cache"/"audiobook-studio")))/"whisper"
        cache.mkdir(parents=True,exist_ok=True)
        # Official loader validates the downloaded weights' SHA-256.
        model=local_whisper.load_model(size,device="cpu",download_root=str(cache))
        del model
        return True
    except Exception as exc:
        print("Local alignment model unavailable; approximate timing will be used:",exc,flush=True)
        return False

@lru_cache(maxsize=2)
def whisper(size,device):
    import whisper as local_whisper
    import os
    cache=Path(os.environ.get("AUDIOBOOK_MODEL_CACHE",str(Path.home()/".cache"/"audiobook-studio")))/"whisper"
    path=cache/(size+".pt")
    if not path.is_file():
        raise RuntimeError("Prepare the local alignment model in Cell 5 first.")
    # Named loading retains the alignment-head metadata. A valid cached
    # model is read locally; the checksum is checked at load time.
    import hashlib
    expected=local_whisper._MODELS[size].split("/")[-2]
    with path.open("rb") as stream:
        actual=hashlib.file_digest(stream,"sha256").hexdigest()
    if actual!=expected:
        raise RuntimeError("Cached alignment model checksum mismatch; rerun Cell 5.")
    return local_whisper.load_model(size,device=device,download_root=str(cache))

def recognize(audio,language,size):
    from scipy.signal import resample_poly
    if size=="approximate": return []
    audio=resample_poly(audio,2,3).astype(np.float32)
    device="cuda" if gpu() else "cpu"
    def transcribe(device):
        result=whisper(size,device).transcribe(audio,language=language,word_timestamps=True,condition_on_previous_text=False,fp16=device=="cuda",verbose=None)
        return [(w["word"].strip(),float(w["start"]),float(w["end"])) for seg in result["segments"] for w in seg.get("words",[]) if w["word"].strip()]
    try:
        return transcribe(device)
    except Exception:
        if device=="cpu": raise
        print("CUDA alignment unavailable; retrying on CPU",flush=True)
        return transcribe("cpu")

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
    if engine not in {"kokoro_onnx","espeak"}: raise ValueError("Only local narration engines are permitted.")
    wav=Path(wav); timings=Path(timings); wav.parent.mkdir(parents=True,exist_ok=True)
    tmp=wav.with_suffix(".partial.wav"); all_words=[]; offset=0.0
    if speed<0.5 or speed>2: raise ValueError("Speed must be 0.5–2.0")
    with sf.SoundFile(tmp,"w",samplerate=RATE,channels=1,subtype="PCM_16") as f:
        for i,chunk in enumerate(chunks(text),1):
            if engine=="kokoro_onnx":
                if voice not in voices(engine,language): raise ValueError("Invalid Kokoro ONNX voice for language")
                lang="en-gb" if voice.startswith("b") else ONNX_LANG[language]
                samples,rate=onnx_pipeline().create(chunk,voice=voice,speed=speed,lang=lang)
                audio=resample_audio(samples,rate)
                spoken=local_word_timings(audio,language,model)
            elif engine=="espeak":
                if voice not in voices(engine,language): raise ValueError("Invalid eSpeak voice for language")
                audio=espeak_audio(chunk,voice,speed)
                spoken=local_word_timings(audio,language,model)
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

# Fixed opaque panel in 1280x720 subtitle/video coordinates.
WORD_PANEL = (64, 216, 1152, 288)
WORD_PANEL_PADDING = 40
VIDEO_STYLE_VERSION = "opaque-word-panel-v1"

@lru_cache(maxsize=16)
def _word_measure_font(font,size):
    from PIL import ImageFont
    try:
        path=run("fc-match","-f","%{file}",font+":style=Bold",capture_output=True,text=True).stdout.strip()
        return ImageFont.truetype(path,max(1,round(size)))
    except (OSError,ValueError,subprocess.SubprocessError):
        return None

def _word_panel_tags(word,font,size):
    x,y,width,height=WORD_PANEL
    p=WORD_PANEL_PADDING
    measure=_word_measure_font(font,size)
    # Allow extra room for differences between Pillow and libass font fallback.
    estimated=max(1,len(word)*size)
    if measure is not None:
        try: estimated=max(1,measure.getlength(word))
        except (ValueError,OSError): pass
    scale=min(100,max(1,int(100*(width-2*p)/(estimated*1.15))))
    return r"{\fscx"+str(scale)+r"\clip("+f"{x+p},{y+p},{x+width-p},{y+height-p}"+")}"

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
Style: Word,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,104,104,40,1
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
        events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Word,,0,0,0,,{_word_panel_tags(word,font,size)}{mark}")
    Path(out).write_text(header+"\n".join(events)+"\n",encoding="utf8")

def render(cover,wav,timing,title,out,cover_seconds=3,font="DejaVu Sans",size=92,accent="FFD500",preset="veryfast",box_color="101010"):
    if not re.fullmatch(r"[0-9A-Fa-f]{6}",box_color): raise ValueError("Box color must be a six-digit hex color")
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
    x,y,width,height=WORD_PANEL
    # Draw the panel only during narration; the opening cover is unchanged.
    panel=f"drawbox=x={x}:y={y}:w={width}:h={height}:color=0x{box_color}:t=fill:enable='gte(t,{cover_seconds:.3f})'"
    video_filter=panel+",subtitles=words.ass,format=yuv420p"
    run("ffmpeg","-y","-v","error","-loop",1,"-framerate",24,"-i","cover.png","-i",wav.resolve(),"-vf",video_filter,"-af",f"adelay={round(cover_seconds*1000)}:all=1","-t",f"{data['duration']+cover_seconds:.3f}","-c:v","libx264","-preset",preset,"-crf",21,"-pix_fmt","yuv420p","-c:a","aac","-b:a","160k","-ar",48000,"-movflags","+faststart",tmp,cwd=work)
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

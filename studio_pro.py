"""Local video production, export and diagnostics for Audiobook Studio."""
from pathlib import Path
import csv
import hashlib
import json
import math
import re
import shutil
import subprocess
import textwrap
import zipfile

import studio_core as core

VERSION = "production-v2.1"
RESOLUTIONS = {
    "720p landscape": (1280,720), "1080p landscape": (1920,1080),
    "480p landscape": (854,480), "1080p portrait": (1080,1920),
    "720p portrait": (720,1280), "1080p square": (1080,1080),
}

def color(value):
    if not re.fullmatch(r"[0-9a-fA-F]{6}",value):
        raise ValueError("Colors must be six hex digits, without #.")
    return value.upper()

def ass_color(value):
    value=color(value)
    return "&H00"+value[4:6]+value[2:4]+value[0:2]

def fingerprint(paths, settings):
    h=hashlib.sha256()
    for p in paths:
        with Path(p).open("rb") as f:
            for block in iter(lambda:f.read(1024*1024),b""):
                h.update(block)
    h.update(json.dumps([VERSION,settings],sort_keys=True,ensure_ascii=False).encode())
    return h.hexdigest()

def probe(path):
    result=core.run("ffprobe","-v","error","-show_format","-show_streams","-of","json",path,capture_output=True,text=True)
    return json.loads(result.stdout)

def duration(path):
    return float(probe(path)["format"]["duration"])

def text_font(name, size):
    from PIL import ImageFont
    path=core.run("fc-match","-f","%{file}",name,capture_output=True,text=True).stdout.strip()
    return ImageFont.truetype(path,max(1,int(size)))

def create_cover(path,title,book="",author="",background="15253B",foreground="FFFFFF",font="DejaVu Sans"):
    from PIL import Image,ImageDraw
    color(background); color(foreground)
    im=Image.new("RGB",(1280,720),"#"+background)
    draw=ImageDraw.Draw(im)
    draw.rectangle((56,56,1224,664),outline="#"+foreground,width=3)
    def fitted(text, maximum, limit, lines_allowed):
        for sz in range(maximum,15,-2):
            f=text_font(font,sz)
            lines=[]
            line=""
            for word in str(text).split():
                candidate=(line+" "+word).strip()
                if line and f.getlength(candidate)>limit:
                    lines.append(line); line=word
                else: line=candidate
            if line: lines.append(line)
            if len(lines)<=lines_allowed and all(f.getlength(l)<=limit for l in lines):
                return "\n".join(lines),f
        return textwrap.shorten(str(text),width=80,placeholder="…"),text_font(font,16)
    for label,y,max_size,limit,n in [(book,140,38,1040,2),(title,360,80,1040,4),(author,590,32,1040,2)]:
        if label:
            txt,f=fitted(label,max_size,limit,n)
            draw.multiline_text((640,y),txt,font=f,fill="#"+foreground,anchor="mm",align="center",spacing=12)
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);im.save(path)

def prepare_background(cover,path,width,height,mode,background,blur,dim):
    from PIL import Image,ImageOps,ImageFilter,ImageEnhance
    color(background)
    with Image.open(cover) as source:
        im=ImageOps.exif_transpose(source).convert("RGB")
        if mode=="fill":
            bg=ImageOps.fit(im,(width,height))
        elif mode=="solid":
            bg=Image.new("RGB",(width,height),"#"+background)
        else:
            bg=ImageOps.fit(im,(width,height)).filter(ImageFilter.GaussianBlur(blur)) if mode=="blurred fit" else Image.new("RGB",(width,height),"#"+background)
            fg=ImageOps.contain(im,(width,height))
            bg.paste(fg,((width-fg.width)//2,(height-fg.height)//2))
        if dim: bg=ImageEnhance.Brightness(bg).enhance(1-dim/100)
        bg.save(path)

def groups(words, n=8):
    """Group existing timed tokens; never change source word order."""
    group=[]
    for w in words:
        if group and (len(group)>=n or float(w["start"])-float(group[-1]["end"])>0.8):
            yield group;group=[]
        group.append(w)
        if re.search(r"[.!?。！？][\"'”’)]*$",str(w["w"])):
            yield group;group=[]
    if group: yield group

def panel_geometry(width,height,position,panel_width,panel_height,padding):
    w=round(width*panel_width/100); h=round(height*panel_height/100)
    x=(width-w)//2
    y={"center":(height-h)//2,"top":round(height*.05),"bottom":round(height*.95)-h}[position]
    p=min(round(min(width,height)*padding/100),w//4,h//4)
    return x,y,w,h,p

def subtitles(words,title,path,options,width,height,seconds):
    """ASS captions with fixed positions, bounded font size and optional progress."""
    x,y,w,h,p=panel_geometry(width,height,options["panel_position"],options["panel_width"],options["panel_height"],options["padding"])
    font=options["font"]
    if any(c in font for c in ",\n\r"): raise ValueError("Invalid font name")
    base=max(12,round(options["font_size"]*min(width,height)/720))
    normal=ass_color(options["text_color"])
    accent=ass_color(options["accent"])
    cover=options["cover_seconds"]
    mode=options["reading_mode"]
    header=f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Word,{font},{base},{normal},{normal},&H00000000,&H00000000,{(-1 if options["bold"] else 0)},0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: Label,{font},{max(16,round(min(width,height)*.037))},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,2,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events=[]
    def event(start,end,style,body,layer=0):
        if end-start>=.02:
            events.append(f"Dialogue: {layer},{core.ass_time(start)},{core.ass_time(end)},{style},,0,0,0,,{body}")
    def pos(px,py): return r"{\an5\pos("+f"{px},{py}"+")}"
    if options["show_title"] and cover:
        event(0,cover,"Label",pos(width//2,round(height*.08))+core.esc(title))
    if options["chapter_label"]:
        event(cover,seconds,"Label",pos(width//2,round(height*.025 if options["panel_position"]!="top" else height*.94))+core.esc(title))
    if options["watermark"]:
        event(0,seconds,"Label",pos(width//2,round(height*.96))+core.esc(options["watermark"]))
    if mode!="cover only":
        font_size=min(base,max(12,int((h-2*p)*.62)))
        measure=text_font(font,font_size)
        def fit(text):
            length=max(1,measure.getlength(text))
            scale=min(100,max(1,int(100*(w-2*p)/(length*1.18))))
            return pos(x+w//2,y+h//2)+r"{\fs"+str(font_size)+r"\fscx"+str(scale)+r"\clip("+f"{x+p},{y+p},{x+w-p},{y+h-p}"+")}"
        def tint(text): return r"{\c&H"+accent[4:]+"&}"+core.esc(text)+r"{\c&H"+normal[4:]+"&}"
        if mode in ("single word","plain word"):
            for item in words:
                word=str(item["w"])
                if not word: continue
                k=min(len(word)-1,len(word)//3)
                body=core.esc(word) if mode=="plain word" else core.esc(word[:k])+tint(word[k])+core.esc(word[k+1:])
                event(cover+float(item["start"]),cover+float(item["end"]),"Word",fit(word)+body)
        else:
            for group in groups(words,options["words_per_line"]):
                texts=[str(item["w"]) for item in group]
                plain=" ".join(texts)
                tag=fit(plain)
                if mode=="phrase":
                    event(cover+float(group[0]["start"]),cover+float(group[-1]["end"]),"Word",tag+core.esc(plain))
                else:
                    for i,item in enumerate(group):
                        body=" ".join(tint(t) if i==j else core.esc(t) for j,t in enumerate(texts))
                        event(cover+float(item["start"]),cover+float(item["end"]),"Word",tag+body)
    if options["progress_bar"] and seconds>cover:
        # One stable bar per second (or less often for very long chapters).
        steps=max(1,min(600,math.ceil(seconds-cover)))
        for i in range(steps):
            start=cover+(seconds-cover)*i/steps; end=cover+(seconds-cover)*(i+1)/steps
            right=round(width*(i+1)/steps)
            event(start,end,"Label",r"{\an7\pos(0,0)\bord0\shad0\c&H"+accent[4:]+r"&\p1}"+f"m 0 {height-8} l {right} {height-8} {right} {height} 0 {height}"+r"{\p0}",1)
    Path(path).write_text(header+"\n".join(events)+"\n",encoding="utf8")
    return x,y,w,h

def render(cover,wav,timing,title,out,options,music=None,preview_seconds=0):
    o=options
    width,height=RESOLUTIONS[o["resolution"]]
    for k in ("box_color","text_color","accent","background_color"): color(o[k])
    if o["fps"] not in (24,25,30,60) or not 0<=o["crf"]<=40: raise ValueError("Invalid frame rate or quality")
    if not 20<=o["panel_width"]<=96 or not 15<=o["panel_height"]<=80: raise ValueError("Invalid panel size")
    if not 0<=o["cover_seconds"]<=60 or not 0<=o["outro_seconds"]<=60: raise ValueError("Invalid intro/outro duration")
    out=Path(out).resolve();out.parent.mkdir(parents=True,exist_ok=True)
    work=out.parent/(out.stem+"_work");work.mkdir(exist_ok=True)
    d=json.loads(Path(timing).read_text(encoding="utf8"))
    total=float(d["duration"])+o["cover_seconds"]+o["outro_seconds"]
    if not math.isfinite(total) or total<=0: raise ValueError("Invalid narration duration")
    seconds=min(total,preview_seconds) if preview_seconds>0 else total
    prepare_background(cover,work/"cover.png",width,height,"blurred fit" if o["background_mode"]=="solid" else o["background_mode"],o["background_color"],o["blur"],0)
    x,y,w,h=subtitles(d["words"],title,work/"words.ass",o,width,height,total)
    filters=[]
    start=o["cover_seconds"];end=total-o["outro_seconds"]
    active=f"between(t,{start:.3f},{end:.3f})"
    if o["background_mode"]=="solid":
        filters.append(f"drawbox=x=0:y=0:w=iw:h=ih:color=0x{o['background_color']}:t=fill:enable='{active}'")
    if o["dim"]:
        filters.append(f"drawbox=x=0:y=0:w=iw:h=ih:color=black@{o['dim']/100:.3f}:t=fill:enable='{active}'")
    if o["reading_mode"]!="cover only":
        filters.append(f"drawbox=x={x}:y={y}:w={w}:h={h}:color=0x{o['box_color']}:t=fill:enable='{active}'")
    filters+=["subtitles=words.ass","format=yuv420p"]
    cmd=["ffmpeg","-y","-v","error","-loop","1","-framerate",str(o["fps"]),"-i","cover.png","-i",str(Path(wav).resolve())]
    af=[]
    if o["highpass"]: af.append("highpass=f=70")
    if o["normalize"]: af.append("dynaudnorm=f=500:g=15")
    af += [f"volume={o['narration_gain']}dB","alimiter=limit=0.95:latency=1",f"adelay={round(start*1000)}:all=1","apad",f"atrim=duration={total:.6f}","aformat=sample_rates=48000:channel_layouts=stereo"]
    if music:
        cmd+=["-stream_loop","-1","-i",str(Path(music).resolve())]
        music_filters=f"atrim=duration={total:.6f},asetpts=PTS-STARTPTS,volume={o['music_volume']/100:.4f},aformat=sample_rates=48000:channel_layouts=stereo"
        fade=min(float(o["music_fade"]),total/2)
        if fade>0: music_filters+=f",afade=t=in:d={fade:.6f},afade=t=out:st={total-fade:.6f}:d={fade:.6f}"
        graph="[1:a]"+",".join(af)+"[voice];[2:a]"+music_filters+"[music];[voice][music]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:latency=1[a]"
        cmd+=["-filter_complex",graph,"-map","0:v:0","-map","[a]"]
    else:
        cmd+=["-map","0:v:0","-map","1:a:0","-af",",".join(af)]
    tmp=out.with_suffix(".partial.mp4")
    cmd+=["-vf",",".join(filters),"-t",f"{seconds:.6f}","-c:v","libx264","-preset",o["preset"],"-crf",str(o["crf"]),"-pix_fmt","yuv420p","-c:a","aac","-b:a",str(o["audio_bitrate"])+"k","-ar","48000","-ac","2","-movflags","+faststart",str(tmp)]
    core.run(*cmd,cwd=work)
    tmp.replace(out)
    return out

def timestamp(value,separator=","):
    ms=max(0,round(value*1000));h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000)
    return f"{h:02}:{m:02}:{s:02}{separator}{ms:03}"

def write_captions(words,path,offset=0,vtt=False,group_size=8):
    lines=["WEBVTT",""] if vtt else []
    for i,g in enumerate(groups(words,group_size),1):
        if not vtt: lines.append(str(i))
        start=float(g[0]["start"])+offset;end=max(start+.001,float(g[-1]["end"])+offset)
        sep="." if vtt else ","
        lines += [timestamp(start,sep)+" --> "+timestamp(end,sep)," ".join(str(w["w"]).replace("\n"," ") for w in g),""]
    Path(path).write_text("\n".join(lines)+"\n",encoding="utf8")

def audit(wav,timing,source,language):
    import numpy as np
    import soundfile as sf
    d=json.loads(Path(timing).read_text(encoding="utf8"))
    words=d["words"]
    total=0;peak=0.;energy=0.;count=0;clipped=0;longest=0.;quiet=0.
    with sf.SoundFile(wav) as audio:
        rate=audio.samplerate
        block=max(1,rate//10)
        for a in audio.blocks(blocksize=block,dtype="float32",always_2d=True):
            count+=a.size; total+=len(a)
            peak=max(peak,float(np.max(np.abs(a))))
            energy+=float(np.sum(a.astype("float64")**2))
            clipped+=int(np.count_nonzero(np.abs(a)>=.999))
            if float(np.sqrt(np.mean(a*a)))<.00316:
                quiet+=len(a)/rate;longest=max(longest,quiet)
            else: quiet=0.
    expected=core.source_words(source,language)
    actual=[str(w["w"]) for w in words]
    invalid=0;last=0.
    for w in words:
        start=float(w["start"]);end=float(w["end"])
        if not math.isfinite(start) or not math.isfinite(end) or start<last-.001 or end<=start or end>total/rate+.1: invalid+=1
        last=end
    return {"duration_seconds":round(total/rate,3),"expected_tokens":len(expected),"timing_tokens":len(actual),
            "timing_text_matches_source":expected==actual,"invalid_intervals":invalid,"peak_dbfs":round(20*math.log10(max(peak,1e-10)),2),
            "rms_dbfs":round(10*math.log10(max(energy/max(count,1),1e-20)),2),"clipped_samples":clipped,
            "longest_quiet_seconds_approx":round(longest,2),"note":"Timing and signal checks only; not spoken-word or pronunciation verification."}

def export_audio(video,out,bitrate=160):
    out=Path(out);tmp=out.with_name(out.stem+".partial"+out.suffix)
    codec={"mp3":"libmp3lame","m4a":"aac"}[out.suffix.lower().lstrip(".")]
    core.run("ffmpeg","-y","-v","error","-i",video,"-vn","-c:a",codec,"-b:a",f"{bitrate}k",tmp)
    tmp.replace(out)

def exports(root,chapters,targets,video_paths,wav_paths,timing_paths,options,language,book,author,final_video=None,mp3=False,m4a=False,archive=False):
    root=Path(root);folder=root/"exports";folder.mkdir(exist_ok=True)
    assets=[];records=[];all_words=[];elapsed=0.
    chapter_lines=[];audit_rows=[]
    for i,video,wav,timing in zip(targets,video_paths,wav_paths,timing_paths):
        ch=chapters[i-1]; stem=f"chapter_{i:04d}"
        data=json.loads(Path(timing).read_text(encoding="utf8"))
        offset=options["cover_seconds"]
        for ext in ("srt","vtt"):
            p=folder/(stem+"."+ext);write_captions(data["words"],p,offset,ext=="vtt");assets.append(p)
        p=folder/(stem+".txt");p.write_text(ch["text"],encoding="utf8");assets.append(p)
        for w in data["words"]:
            all_words.append({"w":w["w"],"start":float(w["start"])+elapsed+offset,"end":float(w["end"])+elapsed+offset})
        length=duration(video)
        records.append({"chapter":i,"title":ch["title"],"start_seconds":round(elapsed,3),"video_seconds":round(length,3),"video":Path(video).name})
        chapter_lines.append(timestamp(math.floor(elapsed),".").split(".")[0]+" "+ch["title"].replace("\n"," "))
        audit_rows.append({"chapter":i,**audit(wav,timing,ch["text"],language)})
        elapsed+=length
    for ext in ("srt","vtt"):
        p=folder/("selection."+ext);write_captions(all_words,p,0,ext=="vtt");assets.append(p)
    p=folder/"youtube_chapters.txt";p.write_text("\n".join(chapter_lines)+"\n",encoding="utf8");assets.append(p)
    p=folder/"youtube_description.txt";p.write_text(f"{book}\n{author}\n\nChapters\n"+"\n".join(chapter_lines)+"\n",encoding="utf8");assets.append(p)
    p=folder/"manifest.json";p.write_text(json.dumps({"book":book,"author":author,"render_settings":options,"chapters":records,"duration_seconds":round(elapsed,3)},ensure_ascii=False,indent=2),encoding="utf8");assets.append(p)
    p=folder/"quality_report.csv"
    with p.open("w",encoding="utf8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(audit_rows[0]));writer.writeheader();writer.writerows(audit_rows)
    assets.append(p)
    if final_video:
        for ext,enabled in (("mp3",mp3),("m4a",m4a)):
            if enabled:
                p=folder/("audiobook."+ext);export_audio(final_video,p,options["audio_bitrate"]);assets.append(p)
    if archive:
        p=folder/"production_assets.zip"
        with zipfile.ZipFile(p,"w",compression=zipfile.ZIP_DEFLATED,allowZip64=True) as z:
            for item in assets: z.write(item,item.name)
        assets.append(p)
    return assets

def status(root,chapters):
    root=Path(root)
    rows=[]
    for i,ch in enumerate(chapters,1):
        stem=f"chapter_{i:04d}"
        rows.append({"chapter":i,"title":ch["title"],"words":len(ch["text"].split()),
            "audio":(root/"audio"/(stem+".wav")).is_file(),
            "timing":(root/"timings"/(stem+".json")).is_file(),
            "cover":(root/"covers"/(stem+".png")).is_file(),
            "video":(root/"video"/(stem+".mp4")).is_file()})
    return rows

"""Regression and synthetic media tests: python -m unittest test_studio_pro."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import studio_pro as pro

class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.words=[{"w":"Hello","start":0.0,"end":0.5},{"w":"world.","start":0.5,"end":1.0}]
        self.options={"resolution":"480p landscape","fps":24,"reading_mode":"single word","words_per_line":5,
                      "cover_seconds":1,"outro_seconds":1,"font_size":92,"font":"DejaVu Sans","bold":True,
                      "text_color":"FFFFFF","accent":"FFD500","box_color":"101010","panel_position":"center",
                      "panel_width":90,"panel_height":40,"padding":6,"background_mode":"blurred fit",
                      "background_color":"15253B","blur":24,"dim":0,"show_title":True,"chapter_label":False,
                      "watermark":"","progress_bar":True,"normalize":False,"highpass":False,"narration_gain":0,
                      "music_volume":8,"music_fade":0.25,"audio_bitrate":160,"preset":"ultrafast","crf":24}
    def test_panel(self):
        for w,h in pro.RESOLUTIONS.values():
            for pos in ("center","top","bottom"):
                x,y,pw,ph,pad=pro.panel_geometry(w,h,pos,90,40,6)
                self.assertGreaterEqual(min(x,y,pad),0)
                self.assertLessEqual(x+pw,w)
                self.assertLessEqual(y+ph,h)
                self.assertLess(pad*2,min(pw,ph))
    def test_groups_and_timestamps(self):
        self.assertEqual(list(pro.groups(self.words)),[self.words])
        self.assertEqual(pro.timestamp(3661.123),"01:01:01,123")
        self.assertEqual(pro.ass_color("FFD500"),"&H0000D5FF")
        with self.assertRaises(ValueError): pro.color("bad")
    def test_exports_and_fingerprint(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.srt"
            pro.write_captions(self.words,p,1)
            self.assertIn("00:00:01,000 --> 00:00:02,000",p.read_text())
            before=pro.fingerprint([p],{"x":1})
            self.assertNotEqual(before,pro.fingerprint([p],{"x":2}))
            p.write_text("changed")
            self.assertNotEqual(before,pro.fingerprint([p],{"x":1}))
    @unittest.skipUnless(all(shutil.which(x) for x in ("ffmpeg","ffprobe","fc-match")),"requires FFmpeg and fontconfig")
    def test_synthetic_render(self):
        import numpy as np
        import soundfile as sf
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            cover=p/"cover.png"
            pro.create_cover(cover,"Chapter One","Example","Author")
            wav=p/"audio.wav"
            sf.write(wav,0.1*np.sin(2*np.pi*440*np.arange(24000)/24000),24000)
            timing=p/"timing.json"
            timing.write_text(json.dumps({"words":self.words,"duration":1.0}))
            self.assertTrue(pro.audit(wav,timing,"Hello world.","en")["timing_text_matches_source"])
            for mode in ("single word","plain word","phrase","karaoke phrase","cover only"):
                options=dict(self.options,reading_mode=mode)
                ass=p/(mode+".ass")
                pro.subtitles(self.words,"Chapter One",ass,options,854,480,3)
                self.assertIn("[Events]",ass.read_text())
            options=dict(self.options,reading_mode="karaoke phrase",normalize=True,highpass=True,background_mode="solid")
            out=p/"sample.mp4"
            pro.render(cover,wav,timing,"Chapter One",out,options,music=wav)
            self.assertAlmostEqual(pro.duration(out),3.0,delta=0.15)
            streams=pro.probe(out)["streams"]
            self.assertTrue(any(s["codec_type"]=="video" and s["width"]==854 and s["height"]==480 for s in streams))
            self.assertTrue(any(s["codec_type"]=="audio" for s in streams))
            mp3=p/"sample.mp3";pro.export_audio(out,mp3);self.assertTrue(mp3.is_file())

if __name__=="__main__":
    unittest.main()

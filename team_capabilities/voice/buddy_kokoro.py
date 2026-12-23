"""Offline Kokoro in-process or as a standalone WAV encoder."""
from team_capabilities.paths import PROJECT_ROOT
import os, io, wave, base64, json, sys, re
from functools import lru_cache
from pathlib import Path
D=PROJECT_ROOT/'kokoro-multi-lang-v1_1'
@lru_cache(maxsize=1)
def engine():
    import sherpa_onnx as s
    def f(filename):return str(D/filename)
    model=s.OfflineTtsKokoroModelConfig(model=f("model.onnx"), voices=f("voices.bin"), tokens=f("tokens.txt"),lexicon=f("lexicon-us-en.txt")+","+f("lexicon-zh.txt"))
    c=s.OfflineTtsConfig(model=s.OfflineTtsModelConfig(kokoro=model,num_threads=3,provider="cpu"),rule_fsts=",".join(f(t+"-zh.fst") for t in ("phone","date","number")))
    if not c.validate(): raise RuntimeError('local model unavailable')
    return s.OfflineTts(c)
def synth(text,c):
    import numpy as np
    sid=int(c['voice'].split('-')[-1])
    tts=engine()
    if not 0<=sid<tts.num_speakers:raise ValueError('bad speaker')
    speech=tts.generate(text[:240],sid=sid,speed=max(0.6,min(1.6,float(c["speed"]))))
    samples=np.asarray(speech.samples,dtype=np.float32)
    if len(samples)<1000 or not np.isfinite(samples).all() or np.abs(samples).max()<0.001: raise ValueError('no audio')
    pcm=(np.clip(samples*max(0,min(1,float(c['volume']))),-1,1)*32767).astype('<i2')
    buf=io.BytesIO()
    with wave.open(buf,'wb') as w:
        w.setparams((1,2,speech.sample_rate,0,'NONE','not compressed'))
        w.writeframes(pcm.tobytes())
    return buf.getvalue()
if __name__=="__main__":
    c=json.loads(base64.b64decode(os.environ['DST_KOKORO_LINE']))
    sys.stdout.buffer.write(synth(c['text'],c))

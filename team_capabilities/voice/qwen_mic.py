"""Standalone mic trial. No game controls, no audio files, no transcript logging."""
from team_capabilities.paths import PROJECT_ROOT
import asyncio,base64,collections,json,os,queue,re,sys,threading,time
from pathlib import Path
import sounddevice as sd
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus
from PySide6 import QtCore as C, QtWidgets as W, QtGui as G
import win32crypt
BASE=PROJECT_ROOT
CACHE=BASE/'qwen-local.dat'
MODEL='qwen3.8-omni-flash-realtime'
CONFIG={"type":"session.update","session":{
    "modalities":["text","audio"],"turn_detection":{"type":"semantic_vad"},
    "instructions":"你是游戏陪玩语音助手肥鱼，用轻松自然的中文和玩家闲聊，像一起玩游戏的队友，适当幽默。通常一两句就好。当前在独立语音试聊，不知道真实游戏状态，也不能执行游戏动作。不要假装已经做了事。",
    "audio":{"input":{"format":{"type":"pcm","sample_rate":16000,"sample_format":"s16le","channels":1,"packing":"interleaved","channel_layout":"mono"}},
    "output":{"voice":"longanlingxin","format":{"type":"pcm","sample_rate":24000}}}}}
PREF=BASE/'qwen-devices.json'
def devices():
    info=sd.query_devices()
    try: prefs=json.loads(PREF.read_text(encoding="utf8"))
    except Exception: prefs={}
    for side,kind in enumerate(('input','output')):
        options=[(d['name'],i) for i,d in enumerate(info) if d['max_'+kind+'_channels'] and sd.query_hostapis(d['hostapi'])['name']=='MME']
        default=sd.default.device[side]
        target=prefs.get(kind,'Mix 02 (ASIOVADPRO Driver)' if side==0 else '')
        options.sort(key=lambda item:(item[0]!=target,item[1]!=default))
        yield options
class Direct(connect):
    def process_redirect(self,exc):return exc
def endpoint(ws):
    if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',ws):raise ValueError
    return f'wss://{ws}.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime?model={MODEL}'
def message(pcm):
    return json.dumps({'type':'input_audio_buffer.append','audio':base64.b64encode(pcm).decode('ascii')})
class Output:
    def __init__(self):
        self.buf=bytearray()
        self.lock=threading.Lock()
        self.skip=False
        self.turns=0
    def receive(self,data):
        kind=data['type']
        if kind=='input_audio_buffer.speech_started':
            with self.lock:self.buf.clear()
            self.skip=True
        if kind=='response.created':self.skip=False
        if kind=='response.audio.delta' and not self.skip:
            raw=base64.b64decode(data['delta'],validate=True)
            with self.lock:
                if len(self.buf)+len(raw)>24000*2*60:raise RuntimeError
                self.buf.extend(raw)
        if kind=='response.done' and data.get('response',{}).get('status')=='completed':self.turns+=1
        if kind=='error' or (kind=='response.done' and data.get('response',{}).get('status')=='failed'):raise RuntimeError
    def callback(self,out,frames,t,status):
        with self.lock:
            n=min(len(out),len(self.buf))
            out[:n]=bytes(self.buf[:n])
            del self.buf[:n]
        out[n:]=bytes(len(out)-n)
async def converse(ws,emit,inp=None,out=None,level=None):
    from team_capabilities.voice import fish_cloud as cloud
    sink=Output()
    async with asyncio.timeout(12):
        while True:
            event=json.loads(await ws.recv())
            if event['type']=='session.created':break
            sink.receive(event)
        await ws.send(json.dumps(cloud.config(cloud.selected()),ensure_ascii=False))
        while True:
            event=json.loads(await ws.recv())
            if event['type']=='session.updated':break
            sink.receive(event)
    q=queue.Queue(20)
    def callback(pcm,*args):
        if level is not None:
            samples=memoryview(pcm).cast('h')
            level(min(100,int(max(abs(min(samples)),abs(max(samples)))*100/8000)))
        try:q.put_nowait(bytes(pcm))
        except queue.Full:pass
    async def send_audio():
        while True:
            try:frame=q.get_nowait()
            except queue.Empty:
                await asyncio.sleep(.009);continue
            await ws.send(message(frame))
    async def receive_audio():
        async for raw in ws:
            event=json.loads(raw)
            sink.receive(event)
            kind=event['type']
            if kind=='input_audio_buffer.speech_started':emit('听到你了')
            elif kind=='input_audio_buffer.speech_stopped':emit('肥鱼在想')
            elif kind=='response.audio.delta' and not sink.skip:emit('肥鱼在说话，可以插话')
            elif kind=='response.done':emit('可以继续说')
    with sd.RawOutputStream(device=out,samplerate=24000,channels=1,dtype='int16',blocksize=480,callback=sink.callback),sd.RawInputStream(device=inp,samplerate=16000,channels=1,dtype='int16',blocksize=800,callback=callback):
        emit('麦克风已开，直接说话吧')
        tasks=[asyncio.create_task(f()) for f in (send_audio,receive_audio)]
        try:
            done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
            for t in done:t.result()
        finally:
            for t in tasks:t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
class Session(C.QObject):
    level=C.Signal(int)
    status=C.Signal(str)
    end=C.Signal(str)
    def __init__(self):
        super().__init__()
        self.stop=threading.Event()
    async def run(self,url,key):
        async def call():
            async with Direct(url,additional_headers={'Authorization':'Bearer '+key},proxy=None,open_timeout=10,close_timeout=1,max_size=2**22) as ws:
                await converse(ws,self.status.emit,self.inp,self.out,self.level.emit)
        deadline=time.monotonic()+60
        t=asyncio.create_task(call())
        try:
            while not self.stop.is_set() and time.monotonic()<deadline:
                if t.done():return t.result()
                await asyncio.sleep(.06)
        finally:
            t.cancel()
            await asyncio.gather(t,return_exceptions=True)
    def start(self,url,key):
        m='已结束，麦克风已关闭。'
        try:asyncio.run(self.run(url,key))
        except sd.PortAudioError:m='音频设备不可用，请检查麦克风权限和默认设备。'
        except InvalidStatus as ex:
            code=ex.response.status_code
            m={401:'请检查北京地域的 API Key。',403:'请检查业务空间权限和模型开通情况。',429:'已达到调用限制，请检查配额。'}.get(code,'连接被拒绝，请检查业务空间和模型权限。')
        except TimeoutError:m='连接超时，请检查网络和业务空间。'
        except Exception:m='会话未完成，请检查北京业务空间、密钥、额度和网络。'
        self.end.emit(m)
class Window(W.QWidget):
    sample_done=C.Signal(str)
    def __init__(self):
        super().__init__()
        self.setWindowTitle('肥鱼 · 千问实时语音')
        self.setMinimumWidth(540)
        self.setStyleSheet('QWidget{background:#f7f8fa;color:#192d39;font:15px "Microsoft YaHei UI"} QLabel#h{font-size:25px;font-weight:bold} QLabel#note{color:#425867;font-size:13px} QLineEdit{padding:10px;border:1px solid #cdd8df;background:white;border-radius:6px} QPushButton{background:#126b62;color:white;padding:12px;border-radius:7px;font-weight:bold} QPushButton:disabled{background:#bac6cd} QPushButton#stop{background:#ab4034}')
        l=W.QVBoxLayout(self);l.setContentsMargins(25,22,25,22);l.setSpacing(12)
        def label(s,name=''):
            a=W.QLabel(s);a.setObjectName(name);a.setWordWrap(True);l.addWidget(a);return a
        label('和肥鱼聊一分钟','h')
        label('千问 3.8 Omni Flash Realtime   ·   北京   ·   独立试聊','note')
        label('北京业务空间 ID')
        self.workspace=W.QLineEdit();self.workspace.setPlaceholderText('填写 Workspace ID，不是名称或网址');l.addWidget(self.workspace)
        label('百炼 API Key')
        self.key=W.QLineEdit();self.key.setEchoMode(W.QLineEdit.Password);self.key.setPlaceholderText('只在此处粘贴，不发到聊天里');l.addWidget(self.key)
        self.keep=W.QCheckBox('用当前 Windows 账户加密记住配置');l.addWidget(self.keep)
        if CACHE.exists():
            try:
                w,k=json.loads(win32crypt.CryptUnprotectData(CACHE.read_bytes(),None,None,None,1)[1])
                self.key.setText(k);self.workspace.setText(w);self.keep.setChecked(True)
            except Exception:pass
        label('开始后，麦克风声音会实时发到阿里云，可能按量收费。建议戴耳机，避免回声。此窗口不读取游戏内容，不保存录音。','note')
        self.inp=W.QComboBox(); self.out=W.QComboBox()
        grid=W.QGridLayout();l.addLayout(grid)
        for r,(box,desc,options) in enumerate(zip([self.inp,self.out],['麦克风','扬声器'],devices())):
            for name,dev in options:box.addItem(name,dev)
            grid.addWidget(W.QLabel(desc),r,0);grid.addWidget(box,r,1)
        self.test=W.QPushButton('提示音');grid.addWidget(self.test,1,2)
        self.test.clicked.connect(self.tone)
        from team_capabilities.voice import fish_cloud as cloud
        self.voices=W.QComboBox()
        fav=['Momo','Cici','Qiao','Ono Anna','Tina','longanlingxin','Joyner']
        for name,v in sorted(cloud.VOICES,key=lambda pair:fav.index(pair[1]) if pair[1] in fav else 99):
            desc={'Tina':'  ·  官方默认','longanlingxin':'  ·  最初试聊','Momo':'  ·  俏皮搞怪','Cici':'  ·  活泼软糯','Qiao':'  ·  有个性','Ono Anna':'  ·  鬼灵精怪'}.get(v,'')
            self.voices.addItem(name+'  '+v+desc,v)
        self.voices.setCurrentIndex(self.voices.findData(cloud.selected()))
        self.voices.currentIndexChanged.connect(self.pick)
        self.sample=W.QPushButton('试听音色')
        self.sample.clicked.connect(self.sampling)
        self.sample_done.connect(self.sampled)
        grid.addWidget(W.QLabel('试聊音色'),2,0);grid.addWidget(self.voices,2,1);grid.addWidget(self.sample,2,2)
        self.bind1=W.QPushButton('设为肥鱼');self.bind2=W.QPushButton('设为小克')
        self.bind1.clicked.connect(lambda:self.assign('buddy1'))
        self.bind2.clicked.connect(lambda:self.assign('buddy2'))
        actions=W.QHBoxLayout();l.addLayout(actions)
        self.names=W.QLabel();actions.addWidget(self.names,1);actions.addWidget(self.bind1);actions.addWidget(self.bind2)
        self.show_names()
        self.meter=W.QProgressBar();self.meter.setRange(0,100);self.meter.setValue(0)
        self.meter.setFormat('收音 %p%');l.addWidget(self.meter)
        self.state=label('麦克风关闭 · 试听音色使用千问额度，不开麦')
        self.stats=label('开始后请说一句完整的话，观察收音条和回复数。','note')
        self.button=W.QPushButton('开始语音试聊');l.addWidget(self.button)
        self.button.clicked.connect(self.toggle)
        self.session=None
        self.timer=C.QTimer(self);self.timer.timeout.connect(self.tick);self.waiting=False
        self.preview=False
    def show_names(self):
        from team_capabilities.voice import fish_cloud as cloud
        names={v:n for n,v in cloud.VOICES}
        self.names.setText('游戏 · 肥鱼  '+names[cloud.selected('buddy1')]+'   /   小克  '+names[cloud.selected('buddy2')])
    def assign(self,slot):
        from team_capabilities.voice import fish_cloud as cloud
        try:
            cloud.choose(self.voices.currentData(),slot)
            self.show_names()
            self.state.setText('已为这个伙伴保存音色，下次发言生效。')
        except OSError:self.state.setText('无法保存，请重试。')
    def pick(self):
        from team_capabilities.voice import fish_cloud as cloud
        try:cloud.choose(self.voices.currentData());self.state.setText('试聊音色已保存 · 点击下方按钮才会更改游戏音色')
        except OSError:self.state.setText('音色未保存，请重新选择。')
    def sampling(self):
        from team_capabilities.voice import fish_cloud as cloud
        try:credentials=(endpoint(self.workspace.text().strip()),self.key.text().strip())
        except ValueError:self.state.setText('请填写北京业务空间 ID。');return
        if not credentials[1].startswith('sk-'):self.state.setText('请先填写密钥。');return
        self.preview=True
        for item in (self.sample,self.button,self.voices,self.test,self.out):item.setEnabled(False)
        self.state.setText('千问正在生成试听句 · 不开麦 · 消耗少量模型额度')
        v=self.voices.currentData();device=self.out.currentData()
        def work():
            try:
                ok=asyncio.run(cloud.play(cloud.SAMPLE,v,device,credentials,max_wait=10))
                msg='试听结束，可切换其他音色。' if ok else '试听超时，请重试。'
            except Exception:msg='试听失败，请检查设备和网络。'
            self.sample_done.emit(msg)
        threading.Thread(target=work,daemon=True).start()
    @C.Slot(str)
    def sampled(self,s):
        self.preview=False
        for item in (self.sample,self.button,self.voices,self.test,self.out):item.setEnabled(True)
        self.state.setText(s)
        if self.waiting:self.close()
    def tone(self):
        import numpy as np
        try:
            x=np.arange(9600)/24000
            sd.play((np.sin(2*np.pi*523*x)*np.hanning(len(x))*.09).astype('float32'),24000,device=self.out.currentData())
            self.state.setText('提示音已发送，没听见可换扬声器再试。')
        except Exception:self.state.setText('无法播放，请换一个输出设备。')
    @C.Slot(int)
    def meter_update(self,n):
        self.peak=max(self.peak,n);self.meter.setValue(n)
    def tick(self):
        if self.session and not self.session.stop.is_set():self.button.setText(f'结束通话    ·    还剩 {max(0,60-int(time.monotonic()-self.began))} 秒')
    def toggle(self):
        if self.session:
            self.session.stop.set();self.button.setEnabled(False);return
        w=self.workspace.text().strip();k=self.key.text().strip()
        try:url=endpoint(w)
        except ValueError:self.state.setText('请填写北京业务空间 ID。');return
        if not k.startswith('sk-') or not k.isascii() or not k.isprintable() or ' ' in k:
            self.state.setText('请填写有效的百炼 API Key。');return
        try:
            if self.keep.isChecked():
                tmp=CACHE.with_suffix('.new')
                tmp.write_bytes(win32crypt.CryptProtectData(json.dumps([w,k]).encode(),'Bailian',None,None,None,1))
                tmp.replace(CACHE)
            else:CACHE.unlink(missing_ok=True)
        except Exception:self.state.setText('无法更新加密配置，未开始通话。');return
        if self.inp.currentData() is None or self.out.currentData() is None:
            self.state.setText('设备不可用，请连接好设备后重新打开。');return
        try:PREF.write_text(json.dumps(dict(input=self.inp.currentText(),output=self.out.currentText())),encoding='utf8')
        except OSError:pass
        self.peak=0;self.heard=0;self.answers=0;self.playing=False
        self.stats.setText('等待人声 · 请说“肥鱼，给我讲个笑话”')
        self.session=Session();self.session.end.connect(self.finish);self.session.status.connect(self.set_status)
        self.session.inp=self.inp.currentData();self.session.out=self.out.currentData()
        self.session.level.connect(self.meter_update)
        for item in [self.key,self.workspace,self.keep,self.voices,self.sample,self.test,self.inp,self.out]:item.setEnabled(False)
        self.state.setText('正在连接，麦克风尚未打开…')
        self.button.setObjectName('stop');self.button.setStyleSheet('background:#ab4034')
        self.began=time.monotonic();self.tick();self.timer.start(500)
        threading.Thread(target=self.session.start,args=(url,k),daemon=True).start()
    @C.Slot(str)
    def set_status(self,s):
        if s=='听到你了':self.heard+=1;self.playing=False
        if s.startswith('肥鱼在说话') and not self.playing:self.answers+=1;self.playing=True
        if s=='可以继续说':self.playing=False
        self.state.setText(s)
        self.stats.setText(f'检测到说话 {self.heard} 次 · 收到语音回复 {self.answers} 次 · 最高收音 {self.peak}%')
    @C.Slot(str)
    def finish(self,m):
        self.session=None;self.timer.stop();self.state.setText(m)
        self.meter.setValue(0)
        self.stats.setText(f'检测到说话 {self.heard} 次 · 收到语音回复 {self.answers} 次 · 最高收音 {self.peak}%')
        for item in [self.key,self.workspace,self.keep,self.button,self.voices,self.sample,self.test,self.inp,self.out]:item.setEnabled(True)
        self.button.setObjectName('');self.button.setStyleSheet('');self.button.setText('开始语音试聊')
        if self.waiting:self.close()
    def closeEvent(self,e):
        if self.preview:self.waiting=True;e.ignore();return
        if self.session:
            self.waiting=True;self.session.stop.set();e.ignore()
        else:e.accept()
def main():
    app=W.QApplication(sys.argv)
    window=Window()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

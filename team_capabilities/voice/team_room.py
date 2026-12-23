"""Read-only local view of the three-person team channel."""
import json,sys,threading,html,time
from PySide6 import QtCore as C, QtWidgets as W, QtGui as G
class Feed(C.QObject):
    row=C.Signal(dict)
    done=C.Signal()
    def watch(self):
        try:
            for line in sys.stdin.buffer:
                try:self.row.emit(json.loads(line.decode('utf8')))
                except ValueError:continue
        finally:self.done.emit()
class Room(W.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("饥荒 · 小队聊天")
        self.setAttribute(C.Qt.WA_ShowWithoutActivating)
        self.resize(425,510)
        self.setMinimumSize(344,290)
        self.setStyleSheet('QWidget{background:#152323;color:#F7F3E8;font:10pt "Microsoft YaHei UI"}QTextEdit{border:0;background:#1C3030;padding:9px;border-radius:10px} QPushButton{border:1px solid #557772;border-radius:6px;padding:5px 10px} QPushButton:hover{background:#2b4848}')
        stack=W.QVBoxLayout(self);stack.setContentsMargins(18,16,18,16);stack.setSpacing(12)
        bar=W.QHBoxLayout();stack.addLayout(bar)
        head=W.QLabel('小队聊天');head.setStyleSheet('font-size:19px;font-weight:bold')
        bar.addWidget(head);bar.addStretch()
        clear=W.QPushButton('清屏');bar.addWidget(clear)
        self.state=W.QLabel('正在连接游戏…');self.state.setStyleSheet('color:#96DBBF')
        stack.addWidget(self.state)
        self.log=W.QTextEdit();self.log.setReadOnly(True);self.log.document().setMaximumBlockCount(150)
        stack.addWidget(self.log,1);clear.clicked.connect(self.log.clear)
        help=W.QLabel('游戏内按 F8，提示音后说话。说「大家」可同时派活。\n仅小队可见，未点名时默认交给肥鱼。')
        help.setWordWrap(True);help.setStyleSheet('font-size:12px;color:#BFD0CA');stack.addWidget(help)
    @C.Slot(dict)
    def render(self,d):
        if d.get('kind')=='clear':self.log.clear();return
        if d.get('kind')=='state':self.state.setText(d['text']);return
        color={'肥鱼':'#8ED7F4','小克':'#FFD18A','我':'#94E6B2'}.get(d['who'],'#D3DBD5')
        stamp=html.escape(d['at'])
        who=html.escape(d['who']);msg=html.escape(d['text'])
        self.log.append(f'<p style="margin-top:7px"><b style="color:{color}">{who}</b> &nbsp;<span style="color:#9CB7B0;font-size:11px">{stamp}</span><br/>{msg}</p>')
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
def main():
    app=W.QApplication([]);room=Room();feed=Feed()
    feed.row.connect(room.render);feed.done.connect(app.quit)
    room.show()
    threading.Thread(target=feed.watch,daemon=True).start()
    app.exec()


if __name__ == "__main__":
    main()

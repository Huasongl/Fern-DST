"""Read-only local view of the three-person team channel."""
import json,sys,threading,html,time
import argparse, sqlite3
from team_capabilities.voice.party import Channel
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
    def __init__(self,channel=None):
        super().__init__()
        self.setWindowTitle("饥荒 · 小队聊天")
        self.setAttribute(C.Qt.WA_ShowWithoutActivating)
        self.resize(420,520)
        self.setMinimumSize(320,260)
        self.setStyleSheet("""
          QWidget {background:#151515;color:#efefef;font:14px "Microsoft YaHei UI"}
          QLabel#title {font-size:17px;font-weight:600}
          QLabel#status {font-size:12px;color:#acacac}
          QTextEdit {border:0;background:#151515;selection-background-color:#3c4f69}
          QPushButton {font-size:12px;color:#cbcbcb;background:#232323;
            border:1px solid #383838;border-radius:12px;padding:4px 12px}
          QPushButton:hover {background:#343434;color:white}
          QPushButton:pressed {background:#414141}
          QFrame#rule {background:#303030;max-height:1px;min-height:1px}
          QScrollBar:vertical {border:none;background:transparent;width:7px}
          QScrollBar::handle:vertical {background:#494949;border-radius:3px;min-height:26px}
          QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
          QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
        """)
        stack=W.QVBoxLayout(self)
        stack.setContentsMargins(18,16,14,14)
        stack.setSpacing(10)
        bar=W.QHBoxLayout()
        stack.addLayout(bar)
        head=W.QLabel("小队聊天")
        head.setObjectName("title")
        bar.addWidget(head)
        bar.addStretch()
        clear=W.QPushButton("清屏")
        clear.setToolTip("清空当前显示，保留本机最近 150 条记录")
        bar.addWidget(clear)
        self.state=W.QLabel("本机文字频道")
        self.state.setObjectName("status")
        stack.addWidget(self.state)
        rule=W.QFrame()
        rule.setObjectName("rule")
        stack.addWidget(rule)
        self.log=W.QTextEdit()
        self.log.setReadOnly(True)
        self.log.document().setMaximumBlockCount(150)
        stack.addWidget(self.log,1)
        clear.clicked.connect(self.log.clear)
        self.channel=channel
        self.cursor_id=0
        if channel:
            self.poll()
            self.timer=C.QTimer(self)
            self.timer.timeout.connect(self.poll)
            self.timer.start(350)
        self.placeholder="队伍消息会显示在这里。暂停时也可以聊天。"
        self.log.setPlaceholderText(self.placeholder)

    def poll(self):
        try:
            rows=self.channel.recent(self.cursor_id)
        except sqlite3.Error:
            return
        for row in rows:
            self.render(dict(row,kind='text',at=time.strftime('%H:%M:%S',time.localtime(row['stamp']))))
            self.cursor_id=row['id']

    @C.Slot(dict)
    def render(self,d):
        if d.get('kind')=='clear':self.log.clear();return
        if d.get('kind')=='state':self.state.setText(d["text"]);return
        color={'肥鱼':'#abc6f5','小克':'#dfc0f4','我':'#acd9c5'}.get(d['who'],'#e4e4e4')
        stamp=html.escape(d['at'])
        who=html.escape(d['who']);msg=html.escape(d['text'])
        scroll=self.log.verticalScrollBar()
        follow=scroll.value()>=scroll.maximum()-8
        self.log.append(f'<p style="margin-top:14px;margin-bottom:6px;line-height:145%"><b style="color:{color};font-size:13px">{who}</b> &nbsp;<span style="color:#969696;font-size:11px">{stamp}</span><br/>{msg}</p>')
        if follow:
            scroll.setValue(scroll.maximum())

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--folder')
    parser.add_argument('--local',action='store_true')
    args=parser.parse_args()
    app=W.QApplication([])
    room=Room(Channel(args.folder) if args.local or args.folder else None)
    room.show()
    if not args.local:
        feed=Feed()
        feed.row.connect(room.render)
        feed.done.connect(app.quit)
        threading.Thread(target=feed.watch,daemon=True).start()
    app.exec()


if __name__ == "__main__":
    main()

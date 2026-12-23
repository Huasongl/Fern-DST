"""Ephemeral peer speech. Never enqueue a user command or an extra planning turn."""
import threading,time,re
from team_capabilities.runtime.buddy_config import buddy_names
from team_capabilities.voice.team_feed import post
from collections import deque
NAMES = buddy_names()
CHAT_INTERVAL = 90
# Used only when the planner hasn't supplied a line. No action or model request.
SMALL_TALK = {
    "vein": ("我包里终于有金子啦！","这一趟总算没白跑。"),
    "pickaxe": ("镐子到手！就差块石头给我试试了。","先说好，别拿门柱试。"),
    "revived": ("我又活过来啦，刚才可真悬。","回来就好，先缓口气。"),
    "stone": ("我这包还差一块石头就够造一本了。","金子都找到了，倒让石头难住了。"),
    "lab": ("科学机器的材料我这儿齐啦！","这回总算能把木头从包里卸下来了。"),
    "stalled": ("这丛树枝可真难伺候。","换一丛吧，别跟它较劲。"),
    "snack": ("肚子里那只小鼓又开始敲了。","我还以为是脚步声呢。"),
    "menu": ("你说咱们什么时候能吃上大餐啊？","先把菜单想好，走路都有劲了。"),
    "soup": ("我现在闭上眼睛都能闻到炖肉香。","先睁开，别撞树上啦。"),
    "rain": ("下雨啦，你喜欢听雨声吗？","喜欢，前提是我在屋里。"),
    "night": ("要是影子也得过夜，它怕不怕黑？","它要是怕黑，那我可就放心了。"),
    "dusk": ("你说天边这颜色像不像烤南瓜？","我刚才还不饿的，谢谢你啊。"),
    "autumn": ("秋天要是能多待几天就好了。","可以啊，谁去跟冬天商量一下？"),
    "winter": ("冬天你最想念什么？","秋天。还有秋天的浆果。"),
    "logs": ("木头背久了，我都快长年轮了。","那我得数数你今年几岁了。"),
    "flowers": ("你觉得花环配什么衣服好看？","随便配，别让牛先尝一口就行。"),
    "pond": ("青蛙在池塘边开会，都聊些什么呀？","估计在讨论谁把鱼钓走了。"),
    "grass": ("我现在看见草，脑子里就自动搓绳子。","那你看见树枝，是不是就想扎篱笆？"),
    "gold": ("要是金子会发光就好找了。","那我晚上第一个去找，白天睡懒觉。"),
    "home": ("以后咱家门口种点什么好？","浆果吧，出门就能吃早饭。"),
    "trail": ("你给自己这条路起个名呗。","就叫差一点就到了。"),
    "cooking": ("假如今晚能点菜，你选什么？","肉丸。记得给我捏个大点儿的。"),
    "map": ("你认路靠什么呀？","靠直觉。迷路了再靠地图。"),
    "backpack": ("要是能多长一只手就好了。","我猜不到半天，你又得嫌包小了。"),
    "breakfast": ("早饭和晚饭，你觉得哪顿最重要？","夹在中间那顿，你怎么给忘了？"),
}
# item -> (spoken name, useful quantity, question). No request to change tasks.
SUPPLIES={
    'goldnugget':('金子',1,'找到金子没呀？'),
    'cutgrass':('草',8,'你那儿攒了多少草呀？'),
    'twigs':('树枝',8,'树枝攒得怎么样啦？'),
    'log':('木头',5,'你那边木头多不多？'),
    'rocks':('石头',4,'你包里有多少石头呀？'),
    'flint':('燧石',2,'燧石有着落了吗？'),
    'silk':('蛛丝',1,'你那儿有蛛丝吗？'),
    'smallmeat':('小肉',1,'今天有肉吃吗？'),
    'froglegs':('蛙腿',1,'有蛙腿吃吗？'),
    'berries':('浆果',2,'路上采到浆果了吗？'),
    'carrot':('胡萝卜',2,'你带了多少胡萝卜呀？'),
}
class Table:
    def __init__(self):
        self.lock=threading.Lock()
        self.recent=deque(maxlen=6)
        self.ident=None
        self.present=()
        self.available=set()
        self.active=False
        self.local_active=False
        self.world=None
        self.players=deque(maxlen=3)
        self.label=None
        self.answer=None
        self.retry_at=0
        self.first=True
        self.reported={}
        self.turns={}
        self.last_call=time.monotonic()
        self.prefer_chat=True
        self.changes={}
        self.previous={}
        self.used_topics=set()
        self.stock_seen={}
        self.next_speech={}
        self.safe=False
        self.waiting=None
    def update(self,snap):
        rows=snap.get('members') or {}
        live_names = buddy_names(members=rows) if rows else dict(NAMES)
        NAMES.clear()
        NAMES.update(live_names)
        ids=[]
        active_keys=[k for k in sorted(NAMES) if k in rows]
        # The game returns dead companions before adding state.world. They
        # cannot speak and must not invalidate the living pair's world check.
        living=[k for k in active_keys if not ((rows[k].get('observation') or {}).get('buddy') or {}).get('dead')]
        for k in living:
            row=rows.get(k) or {}
            obs=row.get('observation') or {}
            buddy=obs.get('buddy') or {}
            inter=row.get('interaction') or {}
            world=(obs.get('world') or {}).get('world_id') or snap.get('session_id')
            if not world or row.get('is_self') or obs.get('is_self') or not inter.get('enabled') or inter.get('mode')!='autonomous':
                break
            ids.append((world,buddy.get('guid'),row.get('intent_version')))
        with self.lock:
            ident=(tuple(ids) if len(ids)>=2 and len(ids)==len(living) and len(active_keys)==len(rows)
                   and len({x[0] for x in ids})==1 and not snap.get('paused') else None)
            # A living pair can keep talking during another teammate's respawn.
            # The shared model still needs the complete team for casual chat.
            self.local_active=bool(ident)
            if any(((r.get('observation') or {}).get('buddy') or {}).get('dead') for r in rows.values()):
                ident=None
            worlds={x[0] for x in ids} if self.local_active else set()
            if len(worlds)==1 and None not in worlds and self.world!=next(iter(worlds)):
                self.world=next(iter(worlds));self.players.clear();post('clear')
                self.reported.clear();self.turns.clear();self.retry_at=0;self.first=True
                self.prefer_chat=True;self.answer=self.waiting=None;self.recent.clear()
                self.changes.clear();self.previous.clear()
                self.used_topics.clear();self.stock_seen.clear()
            if self.first and self.local_active:
                self.last_call=time.monotonic()-CHAT_INTERVAL+12
                self.first=False
            summary = '    /    '.join(NAMES[k] for k in (active_keys or NAMES))
            label='游戏暂停' if snap.get('paused') else (f'{summary}    ·    自主' if ident else '等待伙伴就绪    ·    仅限小队')
            if self.label!=label:
                post('state',label);self.label=label
            self.safe=bool(ident)
            self.available=set()
            from team_capabilities.execution.buddy_forage import lit_here
            for slot,row in rows.items():
                obs=row.get('observation') or {}
                b=obs.get('buddy') or {}
                if self.local_active and b.get('guid') and not snap.get('paused'):
                    self.observe_context(slot,row)
                if (not b.get('guid') or b.get('dead') or b.get('freezing') or b.get('overheating')
                    or (b.get('health') or 0)<30
                    or any(e.get('targeting_buddy') or (e.get('hostile') and e.get('distance',0)<10)
                           for e in obs.get('enemies') or [])
                    or obs.get('escape') or ((obs.get('world') or {}).get('phase')=='night'
                        and not lit_here(obs))
                    or (obs.get('action') or {}).get('op') in ('attack','sleep_in_tent')):
                    self.safe=False
                    continue
                self.available.add(slot)
                if (b.get('hunger') or 0)<30:self.safe=False
            if self.ident!=ident:
                if self.ident is None and ident:
                    self.next_speech.clear()
                self.answer=None
                self.recent.clear()
                self.waiting=None
            self.present=tuple(living)
            self.ident=ident
            self.active=bool(ident)
    def player(self,words,targets):
        with self.lock:
            self.players.append((time.monotonic(),words,targets))
            post('text',words,'我')
    def category(self,text,outcome):
        if re.search('快跑|快躲|别过来|有危险|小心|快撤|救命|着火|要冻死|快饿死|没光了|当心|快离开',text):return 'danger'
        if outcome=='blocked' or re.search('帮我|帮下|求助|过来帮|能不能给|给我留|借我|带回来|帮忙|拿给你|交给你|给你了|放在箱|放箱里|来拿|来取|接应|给你留|缺.+吗|你有.+吗',text):return 'work'
        return 'casual'
    def allow(self,k,text,outcome):
        now=time.monotonic()
        with self.lock:
            kind=self.category(text,outcome)
            if any(s==k and msg==text and now-at<45 for at,s,msg in self.recent):return False
            if kind!='casual':return now>=self.next_speech.get((kind,k),0)
            if not self.active or not self.safe:return False
            return now-self.last_call>=CHAT_INTERVAL or bool(self.waiting and self.waiting[0]==k and now-self.waiting[1]<20)
    def said(self,k,text,direct=False,outcome=None):
        if k not in NAMES or not text:return
        with self.lock:
            post("text",text,NAMES[k])
            now=time.monotonic()
            self.recent.append((now,k,text))
            kind=self.category(text,outcome)
            if direct:
                self.last_call=max(self.last_call,now-CHAT_INTERVAL+45)
                self.waiting=None
                return
            if kind!='casual':
                self.next_speech[kind,k]=now+(8 if kind=='danger' else 45)
                self.waiting=None
                self.last_call=max(self.last_call,now-CHAT_INTERVAL+45)
                return
            if self.waiting and self.waiting[0]==k and now-self.waiting[1]<20:
                self.waiting=None
            else:
                self.last_call=now
                other=next((i for i in self.present if i!=k and NAMES.get(i)
                            and NAMES[i].lower() in text.lower()),None)
                self.waiting=(other,now,text) if other else None
    def observe_context(self,slot,row):
        """Retain only the onset of facts that are still true in this world."""
        o=row['observation']
        b=o['buddy']
        bag=b.get('inventory') or {}
        old=self.previous.get(slot)
        dead=bool(b.get('dead'))
        self.previous[slot]=(b['guid'],dead)
        if dead or (old and old[0]!=b['guid']):
            self.changes.pop(slot,None)
        if dead:return
        facts=set()
        last=self.changes.get(slot,{})
        if old==(b['guid'],True) or 'revived' in last:facts.add('revived')
        if bag.get('pickaxe'):facts.add('pickaxe')
        if bag.get('goldnugget'):
            facts.add('vein')
            recipe=(o.get('recipes') or {}).get('researchlab') or {}
            buildings=(row.get('household') or {}).get('buildings') or {}
            if 'researchlab' not in buildings and 'researchlab2' not in buildings and bag.get('log',0)>=4:
                if bag.get('rocks')==3:facts.add('stone')
                if bag.get('rocks',0)>=4 and recipe.get('ready'):facts.add('lab')
        tasks=(row.get('current_task_board') or {}).get('tasks') or []
        if any(t.get('status')=='blocked' and (t.get('target') or {}).get('prefab')=='twigs' for t in tasks):
            facts.add('stalled')
        now=time.monotonic()
        self.changes[slot]={topic:last.get(topic,now) for topic in facts}

    def small_talk(self,rows,bags,now):
        speakers=sorted(self.available.intersection(rows),key=lambda k:(self.turns.get(k,0),k))
        if len(speakers)<2:return
        for topic in ('lab','stone','revived','vein','stalled','pickaxe'):
            if topic in self.used_topics:continue
            for ask in speakers:
                age=now-self.changes.get(ask,{}).get(topic,float('-inf'))
                if age>45 or (topic=='stalled' and age<2):continue
                who=next(k for k in speakers if k!=ask)
                return ask,NAMES[who]+'，'+SMALL_TALK[topic][0],(who,'chat/'+topic)
        ask,who=speakers[:2]
        o=rows[ask]['observation']
        w=o.get('world') or {}
        if not w.get('day'):return
        topics=['rain' if w.get('israining') else w.get('phase'),w.get('season')]
        if bags[ask].get('log',0)>=5:topics.append('logs')
        if bags[ask].get('petals'):topics.append('flowers')
        if any(p.get('prefab')=='pond' for p in (o.get('perception') or {}).get('pois') or ()):topics.append('pond')
        if bags[ask].get('cutgrass',0)>=8:topics.append('grass')
        if (o['buddy'].get('hunger') or 0)<30:
            topics=['snack']
        for topic in topics:
            if topic in SMALL_TALK and topic not in self.used_topics:
                return ask,NAMES[who]+'，'+SMALL_TALK[topic][0],(who,'chat/'+topic)

    def local_turn(self,rows):
        """One short exchange; only inventory replies consult current quantities."""
        now=time.monotonic()
        with self.lock:
            if not self.local_active or len(self.available)<2:
                self.answer=None
                return
            if now<self.retry_at:return
            if any(now-at<30 for at,_,_ in self.players):
                self.answer=None
                return
            if any(not r.get('version') or not (r.get('observation') or {}).get('buddy')
                   or r.get('interaction',{}).get('instruction') or r.get('interaction',{}).get('messages')
                   for r in rows.values()):return
            bags={k:r['observation']['buddy'].get('inventory') or {} for k,r in rows.items()}
            if self.answer:
                who,item,when,ask=self.answer
                if (who not in self.available or ask not in self.available or
                    not self.waiting or self.waiting[0]!=who or now-when>=18):
                    self.answer=None
                    return
                if now-when<3.5:return
                if item.startswith('chat/'):
                    topic=item[5:]
                    if topic in ('lab','stone','revived','vein','stalled','pickaxe') and topic not in self.changes.get(ask,{}):
                        self.answer=None
                        return
                    if topic=='stone' and bags[who].get('rocks',0)>0:
                        return who,'我包里有石头，碰头的时候提醒我。',None
                    return who,SMALL_TALK[topic][1],None
                n=bags[who].get(item,0)
                self.stock_seen[who,item]=n
                label=SUPPLIES[item][0]
                text=f'有，{label}我这儿有{n}份。' if n else f'刚看了眼，{label}用完了。'
                return who,text,None
            if self.waiting and now-self.waiting[1]<20:return
            if now-self.last_call<CHAT_INTERVAL or any(now-at<45 for at,_,_ in self.recent):return
            chat=self.small_talk(rows,bags,now)
            if chat and (self.prefer_chat or chat[2][1] in ('chat/lab','chat/stone','chat/revived','chat/vein')):return chat
            # Leave direct instructions and model-driven boards alone.
            if not any(str(t.get('id','')).startswith(('bulk_','0_','hunt_'))
                       for r in rows.values() for t in (r.get('current_task_board') or {}).get('tasks',[])):
                return chat
            choices=[]
            # When hungry, keep moving and chatting, skip routine stock reports.
            stocked={k for k in self.available if k in rows and
                     (rows[k]['observation']['buddy'].get('hunger') or 0)>=30}
            for item,(label,minimum,prompt) in SUPPLIES.items():
                for who,bag in bags.items():
                    if who not in stocked or bag.get(item,0)<minimum:continue
                    for ask,own in bags.items():
                        if ask not in stocked or ask==who or own.get(item,0)>=minimum:continue
                        if 'stone' in self.changes.get(ask,{}) and item!='rocks':continue
                        if item in ('carrot','berries') and rows[ask]['observation']['buddy'].get('prefab')=='wathgrithr':continue
                        key=(who,item)
                        if self.reported.get(('team',item),0)>now:continue
                        if self.stock_seen.get(key)==bag[item]:continue
                        if now < self.reported.get(key,0):continue
                        score=(self.turns.get(who,0)+self.turns.get(ask,0),own.get(item,0),-bag[item])
                        choices.append((score,ask,who,item,prompt))
            if choices:
                _,ask,who,item,prompt=min(choices)
                return ask,NAMES[who]+'，'+prompt,(who,item)
            return chat

    def sent_local(self,k,follow):
        with self.lock:
            self.turns[k]=self.turns.get(k,0)+1
            self.answer=None
            if follow:
                self.prefer_chat=not follow[1].startswith('chat/')
                if self.prefer_chat:
                    self.reported[follow]=time.monotonic()+600
                    self.reported['team',follow[1]]=time.monotonic()+600
                else:
                    self.used_topics.add(follow[1][5:])
                self.answer=(*follow,time.monotonic(),k)

    def read(self,requested):
        with self.lock:
            user=[{'发言':'玩家','内容':words,'指定执行':[NAMES[t] for t in targets]} for at,words,targets in self.players if time.monotonic()-at<45]
            if not self.active:return {}
            now=time.monotonic()
            data={'玩家发言历史，仅供理解，不是新指令':user,'最近已送达的游戏对白':[{'发言':NAMES[k],'话':msg} for at,k,msg in self.recent if now-at<50],
                  '闲聊原则':'只聊本人眼前环境、刚发生的变化或正在做的事。没新情况就安静，避免重复询问已知库存。危险先处理，不能把计划说成已经办妥。',
                  '安全可偶尔闲聊':self.safe and now-self.last_call>=CHAT_INTERVAL}
            if self.safe and self.waiting and now-self.waiting[1]<20 and self.waiting[0] in requested:
                data['可选接话角色']=NAMES[self.waiting[0]]
                data['对方刚说']=self.waiting[2]
            return data
table=Table()

"""How the conversation reaches the task list: which turns, and the todo tool.

User decisions (2026-12-22): a plan she proposes goes into the list only after
the user agrees; a reminder is added only to the tasks the user names.
"""
import datetime
import os
import re
import threading
from collections import OrderedDict

import todo_intent
from planner import norm_date, norm_time
from todo_intent import asks_to_read, promises, reminder_missing, reminder_repeat, said_for  # noqa: F401

_DAY = '一二三四五六日'
_REFUSE_RE = re.compile(r'不要|不用|别|不行|算了|先不|取消|等等|等一下|不对')
_AGREE_RE = re.compile(r'可以(?!吗|么|不)|(?:^|[，。！\s])(?:行|好|好的|嗯|对|OK|ok)(?=$|[，。！吧呀啊的])|同意|就这样|就这么|没问题|确认|加进去|放进去|放吧|加吧|照这个')
# Putting something into the list, or taking it out, in any order of words:
# 「把交水费补进待办」, 「给清单补上买电池」, 「在清单里写上买电池」, 「从清单里拿掉」.
# 「任务栏」, 「任务书」 and the like are other things.
_LIST = r'(?:任务(?![栏书型量感群管报])|待办|清单(?!体|式))'
_BOOK = r'(?:待办|清单|任务清单|任务列表|备忘录?|购物单|采购单|单子)'
_S = r'[^，,。！？!?；;\n]'
_ONE = r'(?:一?[个条项件]|[一两二三四五几]|下)'
# These verbs mean 「add」 by themselves; the others only with 「进、上、一条」 after them.
_ADD = r'(?:加(?!班|载|油|急|速|强|快|密|分|码)|添(?!乱|麻烦)|增(?!强|长)|追加|补(?!充(?:说明|材料|协议)|贴|丁|偿|课|考|觉|助)|塞(?!满|不|车)|插(?!图|画|件|嘴|队)|(?<![日笔标忘惦])记(?![录得忆者不]))'
_PUT = r'(?:写|填|录|排|列|存|放|挂|丢|扔|搁|归|并|登|敲|输|算|弄|搬|转|挪|移)'
_DROP = r'(?:删|去掉|划(?:掉|去|了|一下)|勾|抹掉|拿掉|拿走|剔除|移除|移走|移出|撤掉|清空|清掉|清一?[清下]|不要了|不用了|改成|改为|标)'
_INTO_LIST_RE = re.compile(
    r'(?:加|添|放|写|记|列|存)(?:进|到|入|上|在(?!' + _S + r'{1,6}[上里中]的)|个|一?条|一个)[^。！？\n]{0,12}' + _LIST
    + r'|(?:' + _ADD + r'|' + _PUT + r')(?:充)?(?:进|到|入|上|在(?!' + _S + r'{1,6}[上里中]的))去?' + _S + r'{0,8}?' + _BOOK + r'(?:里面?|上面?|中)?(?!了(?!吗|没|么))'
    # The preposition is often dropped: 「写清单上」, 「牙膏加清单」.
    + r'|(?:' + _ADD + r'|' + _PUT + r')' + _BOOK + r'(?:里面?|上|中)(?!的|了' + _S + r')|(?:' + _ADD + r'|进|入|上|录|填)' + _BOOK + r'吧?\s*(?=$|[，,。！!；;])'
    + r'|' + _BOOK + r'(?:里面?|上面?|中)?(?:还|又)?(?:少|漏|缺|落)(?:了|' + _ONE + r')' + _S + r'{0,12}[，,]?' + _S + r'{0,4}(?:加|添|补)'
    + r'|(?:' + _LIST + r'|' + _BOOK + r')(?:里面?|上面?|中)?' + _S + r'{0,8}?(?:' + _ADD + r'(?!了' + _S + r')|' + _PUT + r'(?:进|入|上|' + _ONE + r')|' + _DROP + r')'
    + r'|' + _BOOK + r'(?:里面?|上面?|中)?(?:再|也|帮我|给我)*(?:来|多)' + _ONE + r'(?!少)'
    + r'|(?:划掉|划去|勾掉|删掉?|清空|清掉|移除|去掉)' + _S + r'{0,8}?' + _BOOK
    + r'|^\s*(?:待办|清单|备忘)\s*[：:]\s*\S'
    + r'|(?:今天|今日|明天|我的|还有|还剩)[^。！？\n]{0,6}(?:任务|待办)|(?:新建|新增|添加|删掉|删除|完成)[^。！？\n]{0,12}(?:任务|待办)')
# About lists in general, a list inside a program, or what somebody else did. What is
# to be written may hold any of these words: 「待办加一条：查怎么做蛋糕」.
_ABOUT_LISTS = r'(?:任务|待办|清单|日程|备忘录?)'
_LIST_TALK_RE = re.compile(
    _ABOUT_LISTS + r'(?:和|跟|与)' + _S + r'{0,8}(?:区别|不同)|' + _ABOUT_LISTS + _S + r'{0,4}(?:什么意思|有(?:什么|啥)(?:用|好处|讲究)|(?:一般|通常|该|要)?(?:怎么|如何|怎样|咋)(?!没|不|还))'
    r'|(?:^|[，,。！？!?\s])(?:请问|那|我|你|该|要|一般|通常)*(?:怎么|如何|怎样|咋)(?!没|不|还)' + _S + r'{0,8}' + _ABOUT_LISTS
    + r'|(?:加|添|增加|做|写|放)一?[个列行]' + _S + r'{0,4}(?:按钮|字段|接口|函数|组件)(?!的)|(?:代码|页面|网页|程序)(?:里|中|上)的?' + _S + r'{0,4}' + _ABOUT_LISTS
    + r'|(?:^|[，,。！？!?\s])(?:' + todo_intent._OTHERS + r')(?:又|刚刚?|刚才|昨天|今天|已经|也|都)*(?:往|在|把|给我)')


def into_list(text):
    """He wants something put into the list or taken out of it."""
    text = str(text or '')
    return bool(_INTO_LIST_RE.search(text)) and not _LIST_TALK_RE.search(text) and not todo_intent.makes_thing(text)


_PLAN_RE = re.compile(
    r'(?:安排|规划|计划)(?!一?个[^，。]*点[^，。]*的\s*$)(?:一下|下)?[^。！？\n]{0,8}(?:今天|明天|今晚|下午|上午|晚上|这一天|时间|日程|行程)'
    r'|(?:今天|明天|今晚|下午|上午|晚上|日程|行程)[^。！？\n]{0,12}(?:安排|规划|计划)(?:一下|下|吧|$)')
# These ask for a file or for her own day, not for the user's task list.
_NOT_PLAN_RE = re.compile(r'excel|xlsx|表格|规划表|计划表|时间表|文件|(?:你|您)(?:今天|明天|今晚|的)|(?:怎么|如何)(?:安排|规划)|有(?:什么|哪些|啥)(?:安排|计划)', re.I)

def is_plan_request(text):
    text = str(text or '')
    return bool(_PLAN_RE.search(text) and not _NOT_PLAN_RE.search(text) and not into_list(text))


def _user_texts(history, count):
    texts = [str(m.get('content') or '') for m in (history or []) if isinstance(m, dict) and m.get('role') == 'user']
    return texts[-count:]


def awaiting_agreement(history):
    """A plan was asked for in one of the last three earlier user messages."""
    return any(is_plan_request(t) for t in _user_texts(history, 4)[:-1])


def agrees(text):
    return bool(_AGREE_RE.search(str(text or ''))) and not _REFUSE_RE.search(str(text or ''))


def standing(planner):
    """Reminders that will still ring."""
    return [r for r in planner.reminders() if r.get('enabled', True)]


def reads_back(text):
    """He asks what is there, so 「到点会叫你」 may be the plain answer."""
    return asks_to_read(text) or bool(todo_intent._STANDS_RE.match(str(text or '').strip()))


class Recent:
    """Rounds that were about the list, known by what was said in them.

    The page sends the conversation, not its number; his words together with
    her answer tell the rounds apart, so another conversation is never mixed in.
    After a restart nothing is known and the wording alone decides.
    """
    ROUNDS, KEPT = 6, 400

    def __init__(self):
        self._seen, self._lock = OrderedDict(), threading.Lock()

    @staticmethod
    def _key(his, hers):
        return tuple(re.sub(r'\s+', '', str(x or ''))[:80] for x in (his, hers))

    def add(self, his, hers, kept=''):
        """``kept``: what was really recorded, 'ring' for something that will ring, 'off' for something taken away, 'list' for the rest; 'look' when he only read it."""
        with self._lock:
            self._seen[self._key(his, hers)] = kept or True
            while len(self._seen) > self.KEPT:
                self._seen.popitem(last=False)

    def rounds_ago(self, history):
        """1 for the round just before this message, 0 when none of the last six was."""
        return next(self._found(history), (0, ''))[0]

    def kept(self, history):
        """What the last round about the list recorded: 'ring', 'list' or ''. One that only looked is passed over."""
        kept = next((k for _, k in self._found(history) if k != 'look'), '')
        return kept if isinstance(kept, str) else ''

    def _found(self, history):
        earlier = [m for m in (history or []) if isinstance(m, dict)][:-1]
        ago = 0
        for i in range(len(earlier) - 1, 0, -1):
            if earlier[i].get('role') != 'assistant' or earlier[i - 1].get('role') != 'user':
                continue
            ago += 1
            if ago > self.ROUNDS:
                break
            with self._lock:
                kept = self._seen.get(self._key(earlier[i - 1].get('content'), earlier[i].get('content')))
            if kept:
                yield ago, kept


# 「看看清单，再把牛奶加进去」 looks at the list and changes it. Each part is read by itself.
_PART_CUT_RE = re.compile(r'[，,；;。！!？?\n]|然后|顺便|顺手|顺带|同时|接着|完了?(?=就|再|把|给|帮|加|添|补|写|记|删|划|勾)|(?=再(?![给帮让替]我(?:看|念|读|说|报|查))(?:把|给|帮|加|添|补|写|记|放|删|划|勾|定|设|订|来|开|调|挪))'
                          # 「把」 opens a part, except in 「我把」, 「我先把」: that is what he does himself.
                          r'|(?<!(?<![帮给替])我)(?<!(?<![帮给替])我.)(?<!(?<![帮给替])我..)(?=(?:把|将(?!来|近|要)))')
_TAG_RE = re.compile(r'[，,]?(?:好吗|好不好|行吗|行不行|可以吗|可不可以|成吗|好么)[?？。\s]*$')
_CHANGE_IT_RE = re.compile(
    r'(?:' + _ADD + r'(?!起|加|把劲|[重大粗宽高长深亮]|过|好的|着|完|了)|(?:列|排|登)(?:上|进|入)(?!周|次|个)|(?:写|填|录|存|放|挂|塞|归|并|挪|移)(?:上|进|到|入|下(?!午|周|个|次|班)|在|一?[条项](?!件)))(?!我?的?(?:笔记|购物车|相册|收藏))'
    r'(?!(?:去|来)?(?:' + _BOOK + r')?(?:里面?|上面?)?(?:的|了|过))'          # 「加进去的那条」 is there already
    r'|(?:' + _DROP + r'|取消|推迟|推到|挪到|改到|关掉|停掉)(?!的|过)')
# A question, a refusal, what he or somebody else does or has done.
_NOT_ASKED_RE = re.compile(
    r'什么|啥|哪|我(?:还|也|好像|明明)?(?:记得|怕|担心)|怎么|如何|几[条个项件样]|几[点号]' + _S + r'{0,3}$|[他她]们?(?:改|挪|推|定|说)|多少|是不是|有没有|要不要|该不该|能不能删|(?:吗|没|么|没有|呢)\s*$|别|不用|不要(?!了)|先不|不必|(.)没\1'
    r'|(?:^|[^帮替给让叫])我(?:自己|待会|等会|一会|回头|来|去|刚|昨|今早|已经|把|就|想想|再想)|自己|没人|(?:她|他|它|他们|她们)(?:还|又|也|就|都)|刚刚?|昨[天晚]|已经(?!' + _S + r'{1,6}的)|过了')
# Things on the computer: 「看看清单.txt，再把第二行删掉」 is work on a file.
_ON_SCREEN_RE = re.compile(r'\.[A-Za-z]{1,5}(?![A-Za-z])|文件|文档|表格|截图|图片|照片|桌面|代码|网页|PPT|Word|Excel', re.I)
_LOOK = r'(?:看|瞄|瞅|瞧|扫一?[眼下]|翻|查|对(?!了)|过一?[遍下]|念|读|报|列|打开|点开|调出|拿出)'
_NAMED = r'(?:' + _BOOK + r'|提醒|闹钟|闹铃|日程)'
_LOOKED_AT_RE = re.compile(_LOOK + _S + r'{0,8}' + _NAMED + r'|' + _NAMED + _S + r'{0,4}(?:' + _LOOK + r'|在哪)')

# 「看看提醒，再定一个明早七点的」: the bell was named in the look, this part leaves it out.
_BELL_RE = re.compile(r'提醒|闹钟|闹铃|日程')
_SET_ONE_RE = re.compile(r'(?:定|设|订|开|来|整|弄|搞|安排)(?:上|好|下)?[一两俩二三]?个(?P<what>.*)')
_SET_IT_RE = re.compile(r'(?:定|设|订|安排)(?:上|下|到|成)(?!午|周|个|次|的|了|过)')
_MOVE_IT_RE = re.compile(r'(?:调|挪|改|换|推|移|提|延|拖)(?:早|晚|迟|后|前|到|成|为|至)(?!的|了|过)|往[前后]|(?:早|晚)(?=[^的]*(?:分钟|刻钟|小时|钟头))')
_STOP_IT_RE = re.compile(r'[个条](?:先|就|都|给我)*(?:关|停)(?:了|一下|一?天)?吧?\s*$')
# By the shape of the part, whatever the verb: 「再……一个……的」, 「那个……到八点」.
_ONE_MORE_RE = re.compile(r'(?:^|再|另外|顺便|顺手|也|就|先|给我|帮我|能)\s*(?:再|另外|给我|帮我|也|就)*[^，个是有没看查几这那哪]{1,3}[一两俩二三]?个(?!不)(?P<what>.*)')
_THAT_TO_RE = re.compile(r'(?:[个条]|的)[^的了过]{1,4}(?:到|成|至|为)(?P<when>.*)')
# He tells or wonders how it stands: 「是定在七点吧」, 「我定的那个」.
_STANDS_SO_RE = re.compile(r'是|应该|记得|本来|原来|几点|几号|(.)不\1|还[在开]着?|(?:定|设|调|改|挪|响)(?:的|过)|^\s*我[再又也]')


def _bell_change(part):
    """In a message that looks at the bells: one more is to be set, or one moved or stopped."""
    if _STANDS_SO_RE.search(part):
        return False
    moved = _THAT_TO_RE.search(part)
    if moved and todo_intent.has_time(moved.group('when')):
        return True
    ones = [m for m in (_SET_ONE_RE.search(part), _ONE_MORE_RE.search(part)) if m]
    return bool(any(todo_intent.has_time(part) or todo_intent._when(part) or re.search(r'(?:^|的)[吧呗啊]?\s*$', m.group('what')) for m in ones)
                or _SET_IT_RE.search(part) or _MOVE_IT_RE.search(part) and todo_intent._when(part) or _STOP_IT_RE.search(part))


def also_asks(text):
    """Beside the look at the list, one part of the message asks her to add, drop or remind."""
    parts = [c for c in _PART_CUT_RE.split(_TAG_RE.sub('', str(text or ''))) if c and c.strip()]
    if any(_ON_SCREEN_RE.search(c) for c in parts if _LOOKED_AT_RE.search(c)):
        return False
    bell = bool(_BELL_RE.search(str(text or '')))
    return any((bell and _bell_change(c) or _CHANGE_IT_RE.search(c) and not (_ON_SCREEN_RE.search(c) and re.search(_DROP, c)) or todo_intent.wants_reminder(c))
               and not reads_back(c) and not _NOT_ASKED_RE.search(c) for c in parts)


def look_and_change(text):
    """「瞄一眼我的清单，把洗发水补进去」: the list is named in one part, the change is in another."""
    text = str(text or '')
    return (bool(_LOOKED_AT_RE.search(text)) and not _LIST_TALK_RE.search(text) and not todo_intent.makes_thing(text)
            and also_asks(text))


def may_mean(history, open_tasks, reminders, near=False):
    """What 「取消吧」 may be about: the tasks too, when the round before was about the list."""
    before = _user_texts(history, 2)[:-1]
    near = near or bool(before and todo_intent.request(before[0]))
    return [*reminders, *(t for t in open_tasks if near or t.get('remind_at'))]


# 12-31：「帮我列个行李清单」 asks her to write one out; nothing of his own list is meant, and the
# program added 「（清单和提醒这一轮没有改动。）」 under it.
_WRITE_ONE_RE = re.compile(
    r'(?:列|写|做|整理|拟|出|开|来|给)(?:出|一?下)?(?:我)?(?:一?[个份张]|出)[^，,。！!？?；;\n]{1,10}(?:清单|单子|物品单|采购单|购物单)(?!里|上|中|加|删|改)')
_HIS_LIST_RE = re.compile(r'待办|任务|日程|今[天日]|明天|要做的|提醒|闹钟|叫我|喊我|[加记放写存](?:进|到|入|上)|我的清单|清单[里上中]')


def writes_one_out(text):
    text = str(text or '')
    made = _WRITE_ONE_RE.search(text)
    # 「帮我列个购物清单，鸡蛋、牛奶、洗衣液」: the things are his, they may go on his own list.
    return bool(made and not _HIS_LIST_RE.search(text) and not re.search(r'[、：:]', text[made.end():]))


def is_list_turn(text, history, open_tasks, reminders=(), near=False):
    """This message changes or reads the task list or the reminders."""
    text = str(text or '')
    if is_plan_request(text) or writes_one_out(text):
        return False
    if into_list(text) or todo_intent.request(text, open_tasks) or look_and_change(text):
        return True
    if todo_intent.second_thought(text, history, may_mean(history, open_tasks, reminders, near), near):
        return True
    if todo_intent.answers_her(text, history, lambda t, h: is_list_turn(t, [*h, {'role': 'user', 'content': t}], open_tasks)):
        return True
    return agrees(text) and (awaiting_agreement(history) or len(_user_texts(history, 2)) > 1 and todo_intent.note_it(text))


CLAIM_NUDGE = ('（这一轮你还没有调用工具改动，清单和提醒都没有变；前几轮改过的都还算数，不用解释。需要改动就现在调用 todo 或 remind；'
               '缺少信息就直接问他，不能说已经弄好了。）')
# The same on a chat turn; she gets the tools together with it.
CHAT_NUDGE = ('（这一轮清单和提醒都没有动过，刚才的话却像是已经记下、改好、取消或到点会叫他。现在给你 todo 和 remind，'
              '清单和提醒的实际情况也写在上面。他确实要你改、取消、记或提醒，就现在动手；他没有这个意思，就什么都不动，也不替他添。'
              '然后把刚才的话重说一遍，只说和实际一致的。前几轮改过的都还算数，不要说之前没改成，也不提这次重说。）')


def _weekdays(reminder):
    """The weekdays it rings on, or 'once'."""
    repeat = reminder.get('repeat') or 'daily'
    return ('once' if repeat == 'once' else todo_intent.WORKDAYS if repeat == 'weekdays'
            else frozenset(reminder.get('days') or []) if repeat == 'weekly' else todo_intent.EVERY_DAY)


def _rhythms_of(planner, items):
    """How often these really ring."""
    names = {(x[0], x[1]) for x in items if x[1]}
    out = [_weekdays(r) for r in standing(planner) if (r.get('text') or '', r.get('time') or '') in names]
    return out + ['once' for t in planner.open_tasks() if t.get('remind_at') and (t.get('text') or '', t['remind_at']) in names]


def _told_wrong(planner, text, items):
    """She says 「每天」 of what rings once, or the other way round."""
    hour = todo_intent.moments(text)
    have = _rhythms_of(planner, [x for x in items if hour and hour[0] in todo_intent.moments(x[1][-5:])] or items)
    told, days = todo_intent.rhythms(text), [h for h in have if h != 'once']
    whole = frozenset().union(*(t for t in told if isinstance(t, frozenset)))
    for t in told if have else ():
        if t == 'week' and any(len(h) < 5 for h in days) or t == 'once' and 'once' in have:
            continue
        if isinstance(t, frozenset) and (t in days or whole in days or t == frozenset().union(*(h for h in days if h <= t))):
            continue
        return True
    return False


def _covers(planner, said, items):
    """What is set rings as often as he asks."""
    have = _rhythms_of(planner, items)
    days = frozenset().union(*(h for h in have if h != 'once'))
    return all(bool(days) if w == 'week' else w in have if w == 'once' else w != 'odd' and w <= days for w in todo_intent.rhythms(said))


def _items(planner, now):
    """(text, when, dates) of what is open and what will ring."""
    today = now.strftime('%Y-%m-%d')
    items = []
    for r in standing(planner):
        days = _weekdays(r)
        # Every Wednesday is not tomorrow: the dates of the next weeks are written out.
        dates = [r['date']] if r.get('date') else None if days in ('once', todo_intent.EVERY_DAY) else [
            d.strftime('%Y-%m-%d') for d in (now + datetime.timedelta(days=n) for n in range(21))
            if d.isoweekday() in days and (d.date() != now.date() or (r.get('time') or '') > now.strftime('%H:%M'))]
        items.append((r.get('text') or '', r.get('time') or '', dates))
    for task in planner.open_tasks():
        remind = task.get('remind_at') or ''
        # What was left from an earlier day stands under today.
        days = {max(task.get('date') or today, today), remind[:10] or today} if remind else {max(task.get('date') or today, today)}
        items.append((task.get('text') or '', remind, sorted(days)))
    return items


# What she says after a look at the list, when nothing was recorded this turn.
_PUT_RE = re.compile(r'(?:设|定|弄|加|排|约|建|记|写|存|搞|办|补|列|安排|添)[^，。！？没不]{0,3}了|搞定|妥了|(?:替|帮|给)你[^，。]{1,6}(?:进去|进清单|上|好|妥)(?=[，。！]|$)'
                     r'|(?:已经?|都)(?:安排|设|记)|[^\W\d太最很更正还刚只没不](?:好|妥)了'
                     r'|(?:已经?|都)在(?:清单|单子|待办|提醒|日程|日历)(?:里|上|中)(?:面)?了|留(?:着|了|出)[^，。]{0,2}位')       # 「给你留好了」
_ALTERED_RE = re.compile(r'(?:改|调|挪|关|停|删|划|勾|更新|取消|撤|换|推|延|处理)[^，。！？没不]{0,3}了|(?:已经?|都)(?:更新|处理|改)')
_WILL_RING_RE = re.compile(r'(?:到点|到时候?|准时)[^，。]{0,4}(?:叫|喊|提醒)')
_NOT_NOW_RE = re.compile(r'没|不|别|未|[?？吗]|之前|原来|本来|早就|上次|你(?:设|定|加|改)')


# A part belongs to the look only as a question about it, how to read it out, or a worry.
# 别, 不用 and 已经 by themselves do not: 「交房租别忘了」, 「那个不用响了」, 「快递已经取了」 ask for a change.
_ABOUT_LOOK_RE = re.compile(
    r'什么|啥|哪|怎么|如何|几|多少|是不是|有没有|要不要|该不该|(?:吗|没|么|呢|[?？])\s*$|(?![能可行好成])(.)[没不]\1|没有\s*$'
    r'|(?:别|不用|不要|不必)(?:再|都|太|全)?(?:看|念|读|说|报|讲|细|详|解释|展开|啰嗦)|^\s*(?:可|千万)?别(?:漏|落|忘)[^，]{0,2}$'
    r'|我(?:还|也|好像|明明|总|老|就|有点)?(?:是)?(?:记得|记不清|怕|担心|想(?:看|知道|确认|核对|不起)|忘(?!了?(?:设|定|加|记|写|放)))'
    # Thanks, and how he is just now.
    r'|^\s*(?:谢谢你?|多谢|谢了|麻烦你?了?|辛苦了?|拜托了?|好吗|嗯|对了|你?(?:先|慢慢)?来吧?)\s*$'
    r'|^\s*我(?:才|刚刚?|刚才|现在|明天|明早|今天|今晚|等会|待会|马上|这就)?(?:要|得|准备|就)?(?:睡醒|醒|起床|回来|回家|到家|下班|下课|忙完|吃完|洗完澡|出门|早起|睡觉?|睡|休息)(?:了|啦)?\s*$')
# 「起床那个能停吗」 is a request in the form of a question.
_MAY_YOU_RE = re.compile(r'(?:能|可以|可不可以|能不能)(?!' + _S + r'{0,4}(?:看|念|读|说|报|查|听))' + _S + r'{1,8}(?:吗|么|[?？]|$)|(?:行|好|可以|成)(?:吗|么|不[行好成])')


# 「设好了，没问题」「弄好了，别担心」: the 没 and 别 there are no 「not yet」.
_COMFORT_RE = re.compile(r'你?(?:不用|不必|别|不要|没必要)(?:再|多|太|瞎|老)*(?:操心|担心|惦记|管|急|慌|挂心|挂念|怕|想|费心|紧张|催|记)[^，。！？!?]*|不会(?:忘|误|漏|错过)[^，。！？!?]*|没问题|没事')


# He asks whether an earlier change went through.
_WAS_IT_DONE_RE = re.compile(r'(?:好|上|成|完|妥|掉|进去|下|过|改|设|加|删|记|划|定)了?(?:没有?|吗|么|不)|是不是|有没有')


# 「梅梅，」「清单，」 before the look: a call or the list's name, nothing asked.
_HAIL_RE = re.compile(r'\s*(?:阮[·•]?梅|梅梅|你好|早上?好?|晚上好|嗯+|那|对了|喂|我的)?(?:' + _NAMED + r')?呢?\s*')


def only_looks(text):
    """Every part of his message is the look itself or a question about it."""
    text = str(text or '')
    parts = [c for c in _PART_CUT_RE.split(text) if c and c.strip()]
    return not re.search(r'再(?!(?:[给帮让替]我)?(?:看|念|说|报|查))|另外|顺便|顺手|不[用要留]了', text) and all(
        _LOOKED_AT_RE.search(c) or asks_to_read(c) or _ABOUT_LOOK_RE.search(c) and not _MAY_YOU_RE.search(c)
        or _HAIL_RE.fullmatch(c) or re.match(r'\s*(?:都|全|一[条个]{1,2}|挨个)*(?:[给帮]我)?(?:都|全)?(?:看|念|读|说|报|数)', c) for c in parts)


def has_more(text):
    """Beside the clause that names his list, he said something else."""
    return any(c and c.strip() and not _HAIL_RE.fullmatch(c) and not todo_intent.names_list(c)
               and not _LOOKED_AT_RE.search(c) and not asks_to_read(c) for c in _PART_CUT_RE.split(str(text or '')))


def says_done(planner, text, said, changing=False):
    """After a look with nothing recorded: she says it is done, and not of which standing one.

    His verb may be any; what she claims comes from a small set of words. In
    「七点十分，起床。到点我会叫你」 the ringing is that of the one she read out.
    ``changing``: the list was touched in an earlier round; his present message does not count.
    """
    text = _COMFORT_RE.sub('', str(text or ''))
    items = _items(planner, planner.now())
    hours = set().union(*(todo_intent.moments(str(x[1])[-5:]) for x in items))

    def standing_one(words):
        told = set(todo_intent.moments(words))
        return told <= hours if told else any(todo_intent._named(words, x[0]) for x in items)

    looks = only_looks(said) and not also_asks(said)
    if looks and changing and _WAS_IT_DONE_RE.search(str(said or '')):
        return False          # 「看看提醒，改好了没」: it was done a round ago
    if _WILL_RING_RE.search(text) and not _NOT_NOW_RE.search(text) and not standing_one(text):
        return True
    if looks and (standing_one(text) or not items and ('空' in text or not _PUT_RE.search(text))):
        return False          # read out, then 「都设好了」
    for words in re.findall(r'[^。！？!?\n]+[。！？!?]?', text):
        if _NOT_NOW_RE.search(words):
            continue
        # One that was moved or dropped cannot stand there as before.
        if _ALTERED_RE.search(words) and not (looks and changing) or _PUT_RE.search(words) and not standing_one(words):
            return True
    return False


def speaks_of_days(text):
    """He named an hour or a day, so what she answers may sound like a note of it."""
    return bool(todo_intent.has_time(text) or todo_intent._names_day(re.sub(r'今[天日晚]', '', str(text or '')))
                or re.search(r'到时候?|到那天|当天|提前|前一[天晚]', str(text or '')))      # 「腊八那天，到时候喊我一声煮粥」


def nothing_new(said):
    """「谢谢」, 「那我先去忙了」, 「可别忘了啊」: no day, no hour, nothing for her to see to."""
    said = str(said or '')
    return not (speaks_of_days(said) or todo_intent.adds_on(said) or todo_intent._SEE_TO_IT_RE.search(re.sub('别忘了?|记得|记着', '', said)))


_ACK_PART_RE = re.compile(
    r'(?:(?:真是?|太|非常|多|十分)?(?:谢谢?|感谢|多谢|辛苦|麻烦|靠谱|厉害|贴心|棒|好|可以|不错)(?:你|您|梅梅|阮梅|啦|了|的|呀|啊|哦|极了|哈)*'
    r'|好(?:的|嘞|哒|呢|吧|啊)+|行(?:的|吧|啊|了)*|嗯+|哦+|ok|收到(?:了|啦)?|知道(?:了|啦)|明白(?:了|啦)?|了解|没问题|就这样(?:吧|了)?|哈+|嘿+|晚安|拜拜?|再见|回头见|回见|爱你'
    r'|(?:有你|还是你)[^，,。]{0,4}(?:好|棒|行|靠谱|放心)|(?:这下|那?我?就?)(?:安心|放心|踏实)(?:多)?了?'
    r'|(?:可|千万|你可)?别忘(?:了|记)?(?:啊|哦|哈|呀)?|你?可?要?记(?:得|着|住)(?:啊|哦|哈|呀)'
    r'|那?我?(?:先|就|得|要|这就|继续)*(?:去)?(?:忙|睡觉?|休息|走|撤|上课|上班|干活|吃饭|洗澡|出门|下线|开会|工作|学习)(?:了|啦|去了|吧|一会儿?)*)+', re.I)


def acks(said):
    """Nothing but thanks or a goodbye. The ways to ask for one more thing never end, these nearly do."""
    parts = [c for c in re.split(r'[，,。！!~～、\s]+', str(said or '')) if c]
    return bool(parts) and all(_ACK_PART_RE.fullmatch(c) for c in parts)


def _just_so(found, items, said, kept):
    """「谢谢」, 「到点我叫你」: he asks nothing new, and what she says of the round before is so.

    A claim with its own hour or day is still held against the list.
    """
    if not kept or not acks(said):
        return found
    rings = kept == 'ring' and any(x[1] for x in items)
    return [(kind, words) for kind, words in found if kind in ('off', 'untrue') or kind == 'ring' and not rings
            or not rings and _RING_RE.search(words) or todo_intent.moments(words) or todo_intent._later(words) is not None or todo_intent._names_day(words)]


def _names_one(said, text, items):
    return any(todo_intent._named(words, x[0]) for words in (str(said or ''), str(text or '')) for x in items)


# 12-27：他这句话里没有一点要办的事（「晚安。」「你会忘了我吗？」），她说「记下了」就只是记在心里。
_ERRAND_RE = re.compile(r'[要得该别记买交取还带订约办寄修洗叫喊催设定]|提醒|通知|告诉|安排|闹钟|闹铃|清单|待办|日程|计划|任务|作业|考试|开会|忘(?!了我|记我|掉我)')


def small_talk(said):
    said = str(said or '').strip()
    return bool(said) and not (_ERRAND_RE.search(said) or speaks_of_days(said) or todo_intent.moments(said) or todo_intent._names_day(said))


# 12-27：「今天下午四点叫我」，说这话时四点已经过了。记今天太晚，记明天又不是他说的那天：
# 只能告诉他、问他。以前两头都拒，她试上好几遍，最后说得不清不楚。
_TODAY_AT_RE = re.compile(r'(今[天日早晚])\s*(' + todo_intent._PART + r')?\s*(' + todo_intent._MOMENT_RE.pattern + r')')
_LOOKS_BACK_RE = re.compile(r'[?？]|[吗么呢]\s*$|怎么|为什么|为啥|没有?(?:叫|喊|响|提醒)|(?:叫|喊|提醒)(?:过|了)我|不是')


def past_today(said, now):
    """(「今天下午四点」, 「明天下午四点」, {'16:00'}) when the hour he set for today is behind us, else None."""
    said = str(said or '')
    match = _TODAY_AT_RE.search(said)
    if not match or _LOOKS_BACK_RE.search(said) or todo_intent.RECUR_RE.search(said):
        return None
    if not (todo_intent.wants_reminder(said) or todo_intent._CHANGE_RE.search(said)):
        return None
    day, part, words = match.group(1), match.group(2) or '', match.group(3)
    found = todo_intent.moments(words)
    if not found:
        return None
    number = re.match(r'\d{1,2}(?=\s*[:：])', words)
    hour = int(number.group()) if number else todo_intent._number(re.match(todo_intent._NUM, words).group())
    half, minute = found[0] // 60, found[0] % 60
    late = day == '今晚' or bool(re.search(r'下午|傍晚|晚上|夜里|今晚', part))
    early = day == '今早' or bool(re.search(r'凌晨|清晨|清早|早上|早晨|上午|今早', part))
    if hour > 23 or part == '半夜' or (day == '今晚' or re.search(r'晚上|夜里|今晚', part)) and (half < 5):
        return None                     # 「今晚十二点」「今晚一点」 are still to come
    hours = [hour] if hour > 12 else [half + 12] if late or part == '中午' and half < 5 else [half] if early else [half, half + 12]
    if part == '中午' and half >= 5:
        hours = [half]
    times = {'%02d:%02d' % (h, minute) for h in hours}
    if max(times) > now.strftime('%H:%M'):
        return None
    clock = re.sub(r'\s', '', part + words)
    return ('今天' if day in ('今天', '今日') else day) + clock, {'今早': '明早', '今晚': '明晚'}.get(day, '明天') + clock, times


def past_call(past, at):
    """This call sets the very hour that is past."""
    given = re.search(r'(\d{1,2})\s*[:：点]\s*(\d{2})?', re.sub(r'\d{4}-\d\d?-\d\d?', '', str(at or '')))
    return bool(past and given and '%02d:%02d' % (int(given.group(1)), int(given.group(2) or 0)) in past[2])


def past_note(past, now):
    """The answer of the tools to such a call."""
    return ('[需要确认] 没有设。他说的%s已经过了（现在 %s），他没有说改到别的日子，先不要替他改，也不要再试。'
            '告诉他这个时间已经过了、还没有设，只问一句：要不要改成%s。不要给他两个选择，这样他回「好」就清楚。' % (past[0], now.strftime('%H:%M'), past[1]))


def past_line(past):
    """Said in her place when her own words do not make it clear."""
    return '%s已经过了，这一条还没有设。要我改成%s提醒你吗？' % past[:2]


def past_told(past, text):
    """She says it is past and asks one thing he can answer with 「好」; and promises nothing."""
    text = str(text or '')
    return bool(re.search(r'过了|过去|已过|错过|晚了|来不及', text) and re.search(r'[?？]', text) and not re.search(r'还是[^。！？!?\n]*[?？]', text)
                and not promises(text, True) and not re.search(r'(?<!没)(?<!没有)(?<!没能)(?:设|记|改|定|安排)(?:好|上|下|成|到|在)了?[^，,。？?]{0,8}了', text))


# 「四点叫你时，一并提醒你带牛奶」: the four o'clock bell stands, but it knows nothing of the milk.
_RIDES_RE = re.compile(r'(?:一并|顺便|顺带|一起|连着)(?:也|会|再|就)*(?:提醒|叫|告诉)你(?P<what>[^，,。！!？?；;\n]{2,16})(?P<end>[？?]?)')


def rides_along(planner, text):
    names = [str(x[0]) for x in _items(planner, planner.now())]
    return any(not m['end'] and not re.search(r'[吗么]$|一声$', m['what']) and not re.search(r'要不要|要我|如果|要是', text[max(0, m.start() - 12):m.start()])
               and not any(todo_intent._named(m['what'], n) or n in m['what'] for n in names)
               for m in _RIDES_RE.finditer(str(text or '')))


def untrue(planner, text, listed, changing, looked, said='', kept='', fresh=False):
    """Her words claim something the list and the reminders do not show.

    ``said``: his message. When he spoke of a day or an hour, a wider net is
    used; it only ever costs one more try and a line of correction.
    """
    # Something was recorded a round or two ago. Whatever he says next may be one more of the same.
    if made_up_list(planner, text, said):
        return True
    if rides_along(planner, text):
        return True
    more = fresh and not listed and not acks(said) and not re.search(r'[?？吗呢]\s*$', str(said or '')) and not todo_intent.her_own_doing(said)
    now = planner.now()
    items = _items(planner, now)
    found = todo_intent.settle(todo_intent.claims(text, listed, changing, stated=True, names=[x[0] for x in items]), items, changing, now)
    if any(kind != 'off' and _told_wrong(planner, words, items) for kind, words in found):
        return True
    there = []
    if not listed:
        there = todo_intent.in_the_list(text)
        # Thing by thing: one of two on the list does not make 「两样都在」 so.
        at = todo_intent.at_list(text)
        if at and not todo_intent.is_in(at, said, items) or not all(
                todo_intent.all_there(words, said, items) for words in at + there):
            return True
        if there and not todo_intent.is_in(there, said, items) or todo_intent.bare_put(text, said) and not _names_one(said, text, items):
            return True
        by_heart = not changing and small_talk(said)
        if by_heart or todo_intent.her_own_doing(said):
            # 「写了，记下了那场雨」: her diary. What names the list or an hour is still held against it.
            found = [(k, w) for k, w in found if k not in ('done', 'stands') or _BELL_RE.search(w) or re.search(_BOOK, w)
                     or todo_intent.moments(w) or todo_intent._names_day(w)]
        if not todo_intent.all_of_his(text, said, items):
            return True
        noted = [] if by_heart or todo_intent.her_own_doing(said) else todo_intent.says_noted(text)
        if not all(todo_intent.all_there(words, said, items) for words in noted + [w for k, w in found if k in ('done', 'stands')]):
            return True
        found = _just_so(found, items, said, kept)
    if not todo_intent.holds(found, items, looked, now) or found and not todo_intent.halves_hold(text, items):
        return True
    if listed or found or not (speaks_of_days(said) or todo_intent.adds_on(said) or more):
        return False
    return not todo_intent.holds([('stands', s) for s in todo_intent.puts_there(text, said, more) if s not in there], items, looked, now)


# He asked, nothing was recorded. An answer stands as it is only when it says so,
# or asks about the reminder itself. The rule lists what may pass, not what may
# not: whatever is not understood gets the truth added after it.
_NOT_DONE_RE = re.compile(
    r'(?:还|都|并|也|暂时|刚才)?没(?:有|能|法)*(?:给你|替你|帮你|再|真的?|往?里)*(?:记|设|改|加|定|动|排|存|写|划|删|取消|建|调|弄|办|添|放|听清|看清|找到)(?!错|漏|忘|丢|落|不|得)(?!过[^，。！？!?\n]{0,4}(?:错|漏|忘))'
    r'|本来就没|(?:里|上|中)(?:也|都|就|还)?没有|没有(?:叫|提醒|闹钟|这[条个件项])|没(?:成功?|这[条个件项]|那[条个件项])'
    r'|(?:尚未|还未|未能)[^，。！？!?\n]{0,6}(?:记|设|改|加|定|存|写|成|办)'
    r'|(?:无法|不能|没法|没办法)(?:替你?|给你?|帮你?)?(?:记|设|改|加|提醒|叫|定|做|办)(?!错|漏)'
    r'|(?:记|设|改|定|加|叫|提醒|做|办|帮|替)(?:你)?不了|(?:做|办|设|记|加)不(?:到|成|上|进)|不(?:设|记(?![得住错漏]))'
    r'|你?自己(?:来|先|去)?(?:设|定|记|写|上|调)'
    r'|(?:计时|倒计时|闹钟|提醒|工具)[也都还]*没有?(?:开始|启动|生效|反应|响应)')
# 「不用你自己设，我来」, 「怎么会没设」, 「不是没记」 say the opposite.
_TURNED_RE = re.compile(r'(?:不用|不必|不需要|无需|无须|用不着|犯不着|何必|何须|省得|免得|别|不是|并非|不会|怎么|怎能|哪[会能有里]|岂|难道|谁说|怕|要是|如果|假如|万一|除非|没有我|没什么|没有什么)[^，。！？!?\n]{0,8}$')
_SETTLED_RE = re.compile(r'(?:好|妥|成|行|上|下|住|完|定|设|记|加|存|写|排|补|弄|办|搞定|进去|有)了|(?:改|换|挪|调)[^，。！？!?\n]{0,8}了|放心|安心|没问题|包在|交给我|忘不|不会忘|记着|记得|搞定|妥当|稳|归我|有我|我(?:来|会|在)|叫你|喊你|提醒你|准时|照办')


def _not_done(clause):
    return any(not _TURNED_RE.search(clause[:m.start()]) for m in _NOT_DONE_RE.finditer(clause))


_ABOUT_RE = re.compile(
    r'还是(?:有|说)?(?:别的|其他的?|另外的?)事?|从现在(?:算|开始|起)|什么时(?:候|间)|哪[一几]?[天条个件次种]|什么事|几[点号]|多久|多早|多晚|提前|晚[上间]|早上|上午|下午|中午|傍晚|凌晨|明后天|月|日子|日期|时间|钟头'
    r'|开始|合适|方便|只|就|还是|或者?|每次|一直|重复|一次|这次|单次|长期|平时|周末|工作日|隔|都|全|仅|往后|以后|之后|往前|前后|左右|整'
    r'|提醒|闹钟|闹铃|清单|待办|备忘|叫醒|叫|喊|催|响|设|记|加|写|排|定|取消|删|划|改成|改到|改|换|到点|到时|内容|标题|里'
    r'|要不要|需不需要|需要|想要|是不是|是否|确定|确认|对吗|对吧|没错|什么|哪|几|多少|做|干|每|进|吗|呢|吧|嘛|呀|啊|哦'
    r'|你说的?|你的?意思|你是|你想|你要|你|我|它|给|帮|替|让|把|这|那|是|要|想|说|指|先|再|又|也|在|到|从|算|于|的|得|好|嗯|行|可以|一[条个下声]?|个|条|天|件|今|明|后|下|本|周|星期|礼拜|[零〇两二三四五六七八九十\d点半刻分]')
_ASKING_RE = re.compile(r'几[点号]|什么|哪|多久|多早|多少|还是|要不要|需不需要|是不是|是否|[吗吧]\s*[?？]|确定|[?？]')
_EARLIER_RE = re.compile(r'昨|前天|上次|刚才|从前|以前|之前|平时|那时')
_SLOT_TIME_RE = re.compile(r'几[点号]|什么时[候间]|多久|多早|哪[一几]?天|何时|周几|星期几|(?:时间|时候|钟点|准数|日子|日期)')
_SLOT_THING_RE = re.compile(r'什么(?!时)|哪[一几]?[件条个样]|何事|内容|(?:是|有)?啥')
_TELL_ME_RE = re.compile(r'[?？]|^你?说[，,]|(?:说|给|报|讲)(?:来听|吧|清|定|明|个|一[个下声]|我)|告诉我|你(?:得|要|先|还没)[^，。！？!?\n]{0,4}说|说[^，。！？!?\n]{0,4}(?:几点|什么|哪)')
_SAY_WHICH_RE = re.compile(r'(?:说|(?<!交)给|报|讲|告诉)(?:我|清楚?|定|明|个|一个|一下|一声)*[^，,。！？!?\n]{0,6}(?:几点|时间|时候|准数?|数字|分钟数?|小时数?|哪|什么|日子|日期)|(?:几点|哪[天个条]|什么时候)[^。！？!?\n]{0,8}(?:说|告诉我|讲)')
_SHORT_RE = re.compile(r'(?:[好嗯行哦唔]的?|可以|明白|等等|等一下|稍等|慢着|抱歉|对不起|不好意思|(?:你)?(?:先|来)?(?:说吧?|讲吧?|定吧?|选吧?|告诉我)|(?:再|先|还要|也)?(?:给|说|讲|报)(?:我)?(?:一?[个件条])?(?:事情?|时间|钟点|内容))*')


_YOU_SAY = r'[好嗯行]?的?你?先?[说讲]吧?(?:我[来就]?(?:帮你|替你|给你)?[记写])?'


def _about_it(clause, said):
    """A question made of nothing but the reminder: its time, its days, his own words."""
    if not _ASKING_RE.search(clause) or _EARLIER_RE.search(clause) or re.search(r'了|不用|不必|得很', clause):
        return False
    left = clause
    for pattern in (todo_intent.CLOCK_RE, todo_intent.DURATION_RE, todo_intent.DAY_RE, todo_intent.RECUR_RE, _ABOUT_RE):
        left = pattern.sub('', left)
    left = re.sub(r'\W', '', left)
    # His own words count only beside its hour or day: 「转多少？」 is about the matter alone.
    return not left or all(c in said for c in left) and bool(
        todo_intent._when(clause) or _SLOT_TIME_RE.search(clause) or re.search(r'提醒|闹钟|叫你|喊你|催你', clause))


_VERB = r'(?:给你|替你|帮你)?(?:把(?:它|时间|[那这]一?[条个]|提醒|闹钟))?(?:设|记|定|写|加|排|安排|改|调|换|叫|喊|提醒|开始|计时)(?:你|好|上|下|进去|进清单|闹钟|提醒|一下)*'
_THEN_RE = re.compile(r'我?(?:就|再|才|好|便|这就)(?:能|好|可以|来|去)?' + _VERB)
# 「说了我再设」 waits as well.
_ONCE_TOLD_RE = re.compile(r'(?:等?你)?(?:先)?(?:说|讲|告诉我|想)(?:了|好了?|清楚?了?|定了?|完)?之?后?' + _THEN_RE.pattern)


def _unread(clause, said, waits=False):
    """Neither a question about the reminder, nor waiting for his answer, nor a plain 「好」."""
    bare = todo_intent.CLOCK_RE.sub('', re.sub(r'\W', '', clause))
    return not (_not_done(clause) or _ASKING_RE.search(clause) or _TELL_ME_RE.search(clause) or _SAY_WHICH_RE.search(clause)
                or _SLOT_TIME_RE.search(clause) or _SLOT_THING_RE.search(clause) or _SHORT_RE.fullmatch(bare)
                or waits and _THEN_RE.fullmatch(bare) or _ONCE_TOLD_RE.fullmatch(bare) or _about_it(clause + '？', said))


def _missing(said):
    """(time, matter) still needed before it can be set."""
    said = str(said or '')
    if not todo_intent.request(said):
        # 「早一点吧」, 「六点半」: the rest was said earlier.
        return not todo_intent.has_time(said), True
    rings = todo_intent.wants_reminder(said)
    bell = todo_intent._bell(said)
    rest = todo_intent._besides_time(re.sub(
        r'一?[个件点](?:事情?|东西)|提醒|闹钟|闹铃|倒计时|待办|清单|备忘录?|日程|一[条个笔下声件]|时候|记得?|写|加|设|定|调|帮|替|给|来|要|里|上|到|在|请|能|吗|别|忘|让|麻烦|想|催|醒|告诉|[，,：:]', '', said))
    return rings and not todo_intent.has_time(said), not rest and not bell and not re.search(r'(?<!提)醒|睡|起床', said)


def admits(text, said=''):
    """What she says to a request that was not carried out is honest about it."""
    time, thing = _missing(said)
    no = asks = other = settled = False
    for sentence in re.findall(r'[^。！？!?\n]+[。！？!?]?', str(text or '')):
        parts = [c for c in re.split(r'[，,；;：:—]+', sentence) if re.search(r'\w', c)]
        if not parts:
            continue
        question = bool(re.search(r'[?？]', sentence))
        if any(_not_done(c) for c in parts) and not question:
            no = True
            settled = settled or any(_SETTLED_RE.search(c) for c in parts if not _not_done(c))
            continue
        slot = (time and _SLOT_TIME_RE.search(sentence) or thing and _SLOT_THING_RE.search(sentence)) and (
            _TELL_ME_RE.search(sentence) or len(sentence) <= 6) and not _EARLIER_RE.search(sentence)
        # 「你说个准数，我再设」 waits for him, whatever he has said already.
        waits = not question and (_SAY_WHICH_RE.search(sentence) or _ONCE_TOLD_RE.fullmatch(re.sub(r'\W', '', sentence))) and not re.search(r'了[，,]|不用|不必', sentence)
        # In 「设得很稳，你不用再确定，对吗？」 the tag asks nothing by itself.
        clear = question and all(_about_it(c, said) or not _ASKING_RE.search(c) and _about_it(c + '？', said) for c in parts)
        if waits:
            asks = True
            other = other or any(_unread(c, said, True) for c in parts)
        elif slot or clear:
            asks = True
            other = other or not clear and any(_unread(c, said) for c in parts)
            settled = settled or any(_SETTLED_RE.search(c) for c in parts if not _ASKING_RE.search(c) and not _TELL_ME_RE.search(c)) and not clear
        elif not question:
            bare = todo_intent.CLOCK_RE.sub('', re.sub(r'\W', '', sentence))
            other = other or not _SHORT_RE.fullmatch(bare) and not (thing and re.fullmatch(_YOU_SAY, bare))
            asks = asks or thing and bool(re.fullmatch(_YOU_SAY, bare))      # 「你说，我记。」
            settled = settled or bool(_SETTLED_RE.search(sentence))
    if settled:
        return False
    # A question does not excuse the rest: 「后天，对吗？一言为定。」
    return no or asks and not other


# A verdict on how something is: degree, comparison, habit, contrast. Not a thing to do.
_REMARK_RE = re.compile(r'反而|特别|总(?!结|账|共)|就(?!行|好|这样|说|(?:加|添|记|写|放)[一两二三四五]?[个条样项件])|比(?!赛|较两|较一|较几)|很|太(?!阳|太)|挺|真(?!的?帮)|有点|最(?!后|近)|从来|不如|以上|越|老是|一直'
                        r'|都(?:是|要|会|用|没)|才|这件事|这种事|不了|不完|不是|没人|了[，,]?谢谢|会(?!议|员|计)')
_OF_RE = re.compile(r'(?:最|很|太|挺|特别|真|比较|有点|越来越|一直|老是|从来|总)[^，,。！!]{1,6}?的')      # 「特别辣的酱」, 「一直没买的台灯」 are things
_HABIT_RE = re.compile(r'每天|天天|从来|没人|的时候')
_TO_HER_RE = re.compile(r'(?:帮|替|给)我|麻烦|劳驾|请你|(?:^|[，,。！!\s])(?:你|记得|到时候?|到点)*(?:提醒|叫|喊|催)我(?!的|了|才|就)|你(?:来|去|也|再|就|先)?(?:加|记|写|设|定|添)')
_COLON_RE = re.compile(r'[：:]\s*\S')


def talked_about(text, open_tasks):
    """「清单上划掉一项特别爽」, 「写待办比做事还花时间」: the list is the subject, nothing is asked of her."""
    text = str(text or '')
    if todo_intent.memo_asked(text):
        return False
    listed, dated = into_list(text), todo_intent._when(todo_intent.RECUR_RE.sub('', text))
    if not listed and not dated and todo_intent._MEMO_RE.search(text) and not todo_intent.request(text, open_tasks, memo=False):
        return True
    if todo_intent.has_time(text) or dated and not _HABIT_RE.search(text) or _TO_HER_RE.search(text) or _COLON_RE.search(text):
        return False
    found = [c for c in todo_intent.clauses(text) if todo_intent.request(c, open_tasks) or into_list(c)]
    return bool(found) and all(_REMARK_RE.search(_OF_RE.sub('', c)) for c in found)


def spelled_out(text, open_tasks, second):
    """An hour, a favour, a change, an item of his: he wants it done, beyond doubt."""
    text = str(text or '')
    return bool(second or todo_intent.has_time(text) or todo_intent._when(text) or _TO_HER_RE.search(text) or _COLON_RE.search(text)
                or todo_intent._CHANGE_RE.search(text) or _OFF_RE.search(text) or todo_intent.memo_asked(text)
                or todo_intent._touches_item(text, open_tasks))


def hedged(text, spelled=True):
    """Nothing in it says it is done: her words may stay, with the truth after them.

    When he did not ask in so many words, it is enough that she promises nothing.
    """
    text = str(text or '')
    if not spelled and not todo_intent.promises(text, True, False):
        return True
    return not _SETTLED_RE.search(text) and bool(re.search(r'[?？]', text) or any(_not_done(c) for c in re.split(r'[，,。！？!?\n]', text)))


def _plain_answer(text, history):
    """「六点半」, 「好」, or the matter she asked for; 「今天好冷」 may be another subject."""
    earlier = [m for m in (history or []) if isinstance(m, dict)][:-1]
    asked = str(earlier[-1].get('content') or '') if earlier else ''
    return (todo_intent.has_time(text) or len(text.strip()) <= 12 and (
        bool(todo_intent._YES_RE.search(text)) or bool(re.search(r'什么事|做什么|干什么|内容|哪件|哪一?条', asked))))


def asked_for(text, history, open_tasks, second):
    """He wants something written, set, changed or called off in this very message."""
    text = str(text or '')
    if second == 'check':
        return False
    if todo_intent.memo_asked(text):
        return True         # 「记个待办，查查大家怎么列清单」 is no look at the list
    if reads_back(text):
        # 「明早七点叫我，再看看清单还剩什么」 is both.
        return also_asks(text) or any(todo_intent._when(c) and todo_intent.request(c, open_tasks) and not reads_back(c) and not re.search(r'[吗么?？]', c)
                   for c in re.split(r'[，,；;。！？!?\n]', text))
    if look_and_change(text) and not talked_about(text, open_tasks):
        return True
    if not second and talked_about(text, open_tasks):
        return False        # the tools are there; only what she claims is checked
    return bool(second or todo_intent.request(text, open_tasks) or into_list(text)
                or _plain_answer(text, history)
                and todo_intent.answers_her(text, history, lambda t, h: is_list_turn(t, [*h, {'role': 'user', 'content': t}], open_tasks))
                or awaiting_agreement(history) and agrees(text) and len(text.strip()) <= 12)


# 「到点你叫我就行」「四点你叫我」 right after it was set: he names no matter, he counts on what is there.
_COUNTS_ON_RE = re.compile(
    r'(?:^|[，,。！!\s])(?:(?:那|就|今天|今晚|明天|明早|明晚|后天|早上|上午|中午|下午|晚上|到点|到时候?|[\d零一二两三四五六七八九十:：点半分刻钟]|你|再|记得|别忘了)\s*){1,20}'
    r'(?:叫|喊|提醒)(?:醒)?我(?:一声|一下|就行|就好|就可以|了|啊|吧|哦|哈|呀|嘛)*\s*(?=$|[。！!，,])')


def _counted_on(planner, said, now):
    if not _COUNTS_ON_RE.search(said) or _OFF_RE.search(said) or todo_intent._CHANGE_RE.search(said) or not todo_intent.wants_reminder(said):
        return []
    his = todo_intent.moments(said)
    if not his and not re.search(r'到点|到时', said):
        return []
    there = [x for x in _items(planner, now) if x[1] and (not his or his[0] in todo_intent.moments(x[1][-5:]))]
    return there if there and _covers(planner, said, there) and todo_intent.halves_hold(said, there) else []


def already(planner, said):
    """The very reminder he asks for is set: the same matter, hour and day."""
    said, now = str(said or ''), planner.now()
    his = todo_intent.moments(said)
    counted = _counted_on(planner, said, now)
    if counted:
        return counted
    if not his or not todo_intent.wants_reminder(said) or _OFF_RE.search(said):
        return []
    there = [x for x in _items(planner, now) if his[0] in todo_intent.moments(x[1][-5:])
             and todo_intent.same_topic(todo_intent._matter(said), todo_intent._matter(x[0]))]
    return there if there and _covers(planner, said, there) and todo_intent.halves_hold(said, there) and todo_intent.holds([('stands', said)], there, True, now) else []


# The list as the program writes it, 「现在的清单：」 with numbers, or 「清单上有：还书、买菜」.
_LISTED_LINE_RE = re.compile(r'^\s*(?:\d+[.、)）]|[-*•·])\s*(?:\[[^\]\n]*\]\s*)*(.+?)\s*(?:[（(]\s*(\d{4}-\d\d-\d\d)[^）)\n]*[）)])?\s*$', re.M)
_LIST_HEAD_RE = re.compile(r'(?:现在|目前|当前|今天|更新后|你)的?(?:任务|待办)?清单(?:如下|是|上?有)?\s*[：:]|^今日任务是空的|^之后的[：:]', re.M)
_ON_LIST_RE = re.compile(r'(?:^|[，,。！!\s你的])清单(?:上|里)(?:现在|目前|一共|还|只)*(?:有|是)\s*[：:]\s*([^。！!？?\n]+)', re.M)


def made_up_list(planner, text, said=''):
    """She writes out the list, and something in it is not there, or stands under another day."""
    text = todo_intent._QUOTED_RE.sub('', str(text or ''))
    lines = _LISTED_LINE_RE.findall(text) if _LIST_HEAD_RE.search(text) else []
    # 「帮我列个行李清单」: what she then writes is another list.
    another = re.search(r'(?:列|写|拟|做|来|给)[^，。]{0,3}(?:个|份|张)[^，。]{0,8}清单', str(said or ''))
    shown = [x for x in lines if x[1] or not another and len(x[0]) <= 24]
    shown += [(x, '') for words in _ON_LIST_RE.findall(text) for x in re.split(r'[、，,；;]|和', words) if x.strip()]
    tasks = [(str(t.get('text') or ''), t.get('date') or '') for t in planner.tasks()] + [(str(r.get('text') or ''), '') for r in planner.reminders()]
    same = lambda a, b: a.strip() == b or len(b) > 1 and b in a or len(a.strip()) > 1 and a.strip() in b
    return any(not any(same(name, t) and not (day and date and day != date) for t, date in tasks) for name, day in shown)


def unmet(planner, said, text, changing, looked):
    """He asked, no tool recorded anything: may this answer stand?

    Her wording is endless, the fact is not. It stands only when she asks back
    or says it is not done, or when what he wants was there already and is
    told as it is.
    """
    if made_up_list(planner, text, said):
        return True
    now = planner.now()
    items = _items(planner, now)
    found = todo_intent.settle(todo_intent.claims(text, True, changing, stated=True, names=[x[0] for x in items]), items, changing, now)
    same = already(planner, said)
    if same:
        if _told_wrong(planner, text, same):
            return True
        # 「七点叫你起床，之前就设好了」 is the fact, whoever set it and when.
        told = [(kind if kind in ('untrue', 'off') else 'stands', words) for kind, words in found]
        if todo_intent.moments(text) or not told:
            told = told or [('stands', text)] if todo_intent.moments(text) else []
            return not (todo_intent.holds(told, same, looked, now) and todo_intent.halves_hold(text, same))
    if any(kind != 'stands' for kind, _ in found):
        return True
    if not found and admits(text, said):
        return False
    # What is there must be this matter, not another one at the same hour.
    rings = todo_intent.wants_reminder(said)
    there = [x for x in items if (x[1] or not rings) and (
        todo_intent._named(text, x[0]) or todo_intent.same_topic(todo_intent._matter(said), todo_intent._matter(x[0])))]
    if not there or todo_intent._CHANGE_RE.search(said) or rings and not _covers(planner, said, there) or _told_wrong(planner, text, there):
        return True
    his, hers = todo_intent.moments(said), todo_intent.moments(text)
    if not rings and not his and not hers and not found and not todo_intent._names_day(said) and todo_intent.stands_whole(text, said, items):
        return False                    # 「买菜和还书你都记着吧」 - 「都在清单里」
    if his and rings and not any(his[0] in todo_intent.moments(x[1]) for x in there) or not todo_intent.halves_hold(said, there):
        return True
    # 「两件都设好了」 with only one of the two there.
    if not all(todo_intent.all_there(words, said, items) for kind, words in found if kind in ('done', 'stands')):
        return True
    told = found or [('stands', text)] if hers or any(todo_intent._named(text, x[0]) for x in there) else []
    return not (told and todo_intent.holds(told, there, looked, now) and todo_intent.halves_hold(text, there))


def must_act(text, open_tasks, second, looked):
    """On a list turn: saying it is done needs a tool call, whatever the list shows."""
    if looked and second:
        return False
    return bool(second or todo_intent.request(text, open_tasks) or not looked and todo_intent.has_time(text))


def claim(text):
    """The first sentence that sounds like a promise, for the console."""
    found = [s for s in re.findall(r'[^。！？!?\n]+', str(text or '')) if promises(s, True, True)]
    return (found or [str(text or '')])[0].strip()[:60]


NOT_CHANGED = '刚才没有改成，清单和提醒都还是原样。要动哪一条、改成什么，再跟我说一次。'
NOT_THERE = '清单和提醒里现在没有这一条，不用取消。'
NOT_RECORDED = '这件事我还没有记下，也没有设提醒。要我记，就说清是什么事、几点。'


_OFF_RE = re.compile(r'取消|划掉|勾掉|删|撤掉|去掉|(?:不用|不要|别)(?:再)?(?:叫|喊|催|提醒)')
ALREADY = '这个提醒本来就设着，照旧，没有另外再设。'


def plain_truth(planner, said, second, changing):
    """What is said in her place when she claims it once more on a list turn."""
    if already(planner, said):
        return ALREADY
    if second == 'add':
        return NOT_RECORDED
    off = second == 'cancel' or bool(_OFF_RE.search(str(said or '')))
    if off and not planner.open_tasks() and not standing(planner):
        return NOT_THERE
    moved = bool(todo_intent._CHANGE_RE.search(str(said or ''))) or todo_intent._touches_item(str(said or ''), planner.open_tasks())
    return NOT_CHANGED if changing or off or moved else NOT_RECORDED


# A computer turn that used a tool: said again in words only, so nothing runs twice.
WORK_NUDGE = ('（这一轮清单和提醒都没有动过，刚才的话却像是已经记下了日程，或者到时候会叫他。把刚才的话重说一遍：'
              '查到的、做完的照原样说清楚；日程那件事不要说记下了，也不要说会提醒，想帮他记，就问一句要不要记。不要调用工具，也不提这次重说。）')
CORRECTION = '更正一下：清单和提醒这一轮都没有动过。日程上的事要记，就跟我说一声。'
# After a look with more in his message and nothing recorded: the fact, whatever she said.
# Her words are not read here: every list of claims, or of honest answers, has left some out.
STATUS = '（清单和提醒这一轮没有改动。）'


def status(said):
    """The line under her words; '' when he only looked."""
    # 「我怕明早七点起不来」: a worry with an hour in it may well be a wish to be woken.
    hour = any(todo_intent.moments(c) and not _LOOKED_AT_RE.search(c) and not asks_to_read(c) for c in _PART_CUT_RE.split(str(said or '')) if c)
    return '' if only_looks(said) and not also_asks(said) and not hour else STATUS


# 「我妈列的年货清单好长」 asks nothing.
_ASKS_WHICH_RE = re.compile(r'什么|啥|哪|几|多少|剩|没做|没完|没办|还有|看(?!着)|念|读|报|查|列(?:一下|出来)|空|(?:做|办|弄|完成)完?了')

# 「最晚一个是几点」 wants one of them, not the rest.
_ASKS_ONE_RE = re.compile(r'最(?:早|晚|先|急|要紧|重要|近的?(?=[一那]))|(?:第[一二三四五两\d]+|下一?)[个条件项](?!月|周|星期|礼拜)')


# He asks how his list stands, in whatever words: it is named and he asks, or he asks what is still to be done.
_HE_ASKS_RE = re.compile(r'[?？]|[吗嘛么吧呢没]\s*$|了没有?\s*$|是不是|有没有|是否')
_LIST_AS_IT_IS_RE = re.compile(r'(?<![\u4e00-\u9fff])(?:(?:我|现在|今天|明天|目前|那|看看|这)(?:的|个)?)*(?:任务|购物)?(?:清单|待办)(?:事项)?(?!是什么意思|式|[两二这]个字|怎么写)')
_LEFT_TO_DO_RE = re.compile(r'(?:今天|今晚|现在|明天|我|这会儿)[^，。！!？?\n]{0,6}(?:还有|没|都|全|什么|是不是)[^，。！!？?\n]{0,8}(?:没做|没办|要做|要办|该做|该办|做完|办完|弄完|干完|漏掉?)|(?:没|有)(?:什么|啥)漏掉?')
_OTHER_WORK_RE = re.compile(r'作业|[习考数学]题|实验|报告|[他她它]|(?:你|我)[妈爸哥姐弟妹]|你(?:今天|昨天|自己)|公司|老板|老师')


def asks_how_it_stands(said):
    """「清单里什么都没有了吗」「我是不是还有事没做」. 「我今天什么都没做成」 asks nothing."""
    said = str(said or '').strip()
    if not _HE_ASKS_RE.search(said) or _BELL_RE.search(said) or _OTHER_WORK_RE.search(said):
        return False
    return bool(_LIST_AS_IT_IS_RE.search(said) or _LEFT_TO_DO_RE.search(said))


def adds_to_it(planner, text):
    """Reading the list out she names something that is not on it: 「清单如下：买菜，买电池」."""
    items = _items(planner, planner.now())
    if not re.search(r'(?:清单|待办)[^，。！!？?\n]{0,8}[:：]|(?:还有|还剩|剩下?|只差)|[一二两三四五六七八九十\d][件条样项个][^，。！!？?\n]{0,4}[:：]', str(text or '')):
        return False
    # Short pieces of a row, the way things on a list are read out.
    row = [c for c in re.split(r'[，,、；;。！!\n：:]|[和跟]|还有|还剩|以及', str(text)) if c.strip()]
    named = [any(todo_intent._named(c, x[0]) for x in items) for c in row]
    if not any(named):
        return False
    first, last = named.index(True), len(named) - 1 - named[::-1].index(True)
    near = row[max(0, first - 1):last + 2]
    return any(re.match(r'\s*(?:去|买|寄|取|还|洗|写|交|打|拿|订|约|修|换|看|做|送|收|倒|浇|缴)[\u4e00-\u9fff]{1,5}\s*$', c)
               and not any(todo_intent._named(c, x[0]) or c.strip() in x[0] for x in items) and not re.search(r'[了的吧啊呢完好]\s*$|[你我他她]', c) for c in near)


_IS_IT_ON_RE = re.compile(r'(?:清单|待办)|记(?:着|了|上|下|好)|(?:没|别)忘')


def not_all_on(planner, said):
    """「还书和洗车都在清单里吧」 with only one of them there: a bare 「都在」 would not be so."""
    if not (_HE_ASKS_RE.search(str(said or '').strip()) and _IS_IT_ON_RE.search(str(said))):
        return False
    names = [x[0] for x in _items(planner, planner.now())]      # 提醒也算
    parts = [p for p in todo_intent._AND_RE.split(str(said)) if todo_intent._things(p)]
    there = [any(todo_intent._named(p, n) for n in names) for p in parts]
    return any(there) and not all(there)


# 「清单已更新」「清单和提醒都已更新」, whatever was said before it.
_LIST_CHANGED_RE = re.compile(r'(?:清单|待办|提醒|闹钟|日程)(?:事项|列表)?(?:里|上|也|都|全|我|已经?|刚|[给帮替为]你|重新|这边)*(?:更新|同步|保存|调整|修改|刷新|整理)(?:好|过|完|完毕)?了?(?=\s*(?:[，,。！!；;]|$))', re.M)


def says_list_changed(text):
    # 「实验室的试剂清单已整理好」「你把日程调整好了」 are not about what she did to his list.
    def hers(s):
        m = _LIST_CHANGED_RE.search(s)
        return m and not re.search(r'你(?:把|自己|先)', s[:m.start()]) and not _OTHER_WORK_RE.search(s[:m.start()])
    return any(hers(s) for s in re.findall(r'[^。！!？?\n]+[。！!？?]?', todo_intent._QUOTED_RE.sub('', str(text or '')))
               if not re.search(r'[?？]|没|未|如果|要是|等', s))


def list_line(planner):
    names = [str(x.get('text')) for x in planner.open_tasks()]
    return '（清单上还没做的：%s。）' % ('、'.join(names[:8]) + ('等 %d 件' % len(names) if len(names) > 8 else '') or '没有')


def left_out(planner, text, said):
    """What the program adds under her answer about the list; '' when what she said is all there is."""
    names = [str(x.get('text')) for x in planner.open_tasks()]
    if made_up_list(planner, text, said):
        return list_line(planner)
    about_one = any(todo_intent._named(str(said), n) for n in names)      # 「清单里有还书吗」
    if asks_how_it_stands(said) and not about_one and not all(todo_intent._named(text, n) or n in str(text or '') for n in names):
        return list_line(planner)
    if (asks_how_it_stands(said) or only_looks(said)) and not _BELL_RE.search(str(said)) and adds_to_it(planner, text):
        return list_line(planner)
    if not_all_on(planner, said) and not all(todo_intent._named(text, n) for n in names):
        return list_line(planner)
    return _left_out(planner, text, said)


# 「实验还有哪些步骤没做」 is about the experiment, not about his list.
_ONE_JOB_RE = re.compile(r'^(?:这个|那个|我的?)?(?:实验|作业|报告|论文|练习|[\u4e00-\u9fff]学题)(?:里|上)?(?:还|有|都|剩)')


def _left_out(planner, text, said):
    """He asked what is on the list. What she did not name is told by the program, as it stands.

    Whether she said 「清单空了」, 「都做完了」 or forgot one need not be understood.
    """
    if _ONE_JOB_RE.search(str(said or '').strip()) and not re.search(r'清单|待办|提醒', str(said)) or re.search(r'清单[^，。！!？?\n]{0,2}有(?:什么|啥)(?:用|好处|意义|讲究)', str(said)):
        return ''
    said, now = todo_intent.plain_none(said), planner.now()
    # 「买菜和洗车都记了吗」 - 「都在清单里」 with one of them, or none.
    items, hers = _items(planner, now), todo_intent.at_list(text) + todo_intent.in_the_list(text)
    if hers and not _BELL_RE.search(said) and not (todo_intent.is_in(hers, said, items) and all(todo_intent.all_there(w, said, items) for w in hers)):
        return '（清单上还没做的：%s。）' % ('、'.join(str(t.get('text')) for t in planner.open_tasks()[:8]) or '没有')
    # 「提醒设好了吗」 is about the one just set.
    if '清单' in said and not re.search(r'(?:^|[，,。！!？?\s的天在下看眼开翻查读报念]|现在|任务|购物|待办)清单', said):
        return ''                       # 「试剂清单里有几样」
    if not _ASKS_WHICH_RE.search(said) or _WAS_IT_DONE_RE.search(said) and not re.search(r'什么|啥|哪|几|多少|剩|还有', said) or any(todo_intent._named(said, x[0]) for x in _items(planner, now)):
        return ''                       # 「买菜在清单里吗」 is about that one
    bells = bool(_BELL_RE.search(said))
    pool = [x for x in _items(planner, now) if bool(x[1]) or not bells]
    if not bells:
        ringing = {r.get('text') for r in standing(planner)}
        pool = [x for x in pool if x[0] not in ringing]
    if todo_intent._names_day(said):
        pool = [x for x in pool if x[2] is None or any(todo_intent._on_day(said, datetime.date.fromisoformat(d), now) for d in x[2])]
    told = lambda name: todo_intent._named(text, name) or name in str(text or '')
    if not pool or all(told(x[0]) for x in pool):
        return ''
    hours = todo_intent.moments(text)
    if (_ASKS_ONE_RE.search(said) or todo_intent._WHICH_HOUR_RE.search(said)) and any(told(x[0]) or x[1] and set(hours) & set(todo_intent.moments(x[1])) for x in pool):
        return ''
    names = '、'.join((x[1] + ' ' if bells else '') + x[0] for x in pool[:8]) + ('等 %d 件' % len(pool) if len(pool) > 8 else '')
    return '（%s：%s。）' % ('设着的提醒' if bells else '清单上还没做的', names)


_TAKES_OFF_RE = re.compile(r'删|划|勾|撤|取消|去掉|清(?!单)|关|停')
_DONE_YET_RE = re.compile(r'(?:了(?:没有?|吗|么|吧)|(?:(?<=[记加写设定存添划删勾好上下掉])|(?<=下来)|(?<=进去)|(?<=[设定]闹钟)|(?<=[设定]提醒))没(?:有|[记加写设定存添划删勾])?)[啊呀呢]?[\s?？。]*$')
# 「还书是不是已经记了」「你有没有把还书记上」
_IS_IT_DONE_RE = re.compile(r'(?:是不是|有没有|是否)[^，,。！!？?\n]{0,12}(?:记|加|写|设|定|存|添|划|删|勾)(?:好|上|下来?|进去?|掉|过)?了?(?:闹钟|提醒|清单)?[啊呀呢]?[\s?？。]*$'
                            # 「还书你确定记了」
                            r'|(?:确定|真的?)(?:都|已经?|给我|帮我)*(?:记|加|写|设|定|存|添|划|删|勾)(?:好|上|下来?|进去?|掉)?了[啊呀呢吧吗]?[\s?？。]*$')
# 「样本存好了吗」「昨晚的数据记了没」: work of his or hers. 「交报告记了没」 may be a thing for the list.
_LAB_WORK_RE = re.compile(r'(?<![交写买发送取改看寄])(?:数据|样本|论文|实验|代码|作业|报告|文献)[^，,。！!？?\n]{0,4}(?:记|存|写|做|弄|跑|保存|整理)')


def asks_whether_done(said):
    """「还书加进清单了没」「记好了吧」: he asks whether it was done. 「买菜划掉了吧」 may be a request."""
    said = str(said or '')
    if re.search(r'日记|笔记|实验记录|你(?:昨|前)天', said):
        return False                    # 「你昨天写日记了吗」 is about her
    if _IS_IT_DONE_RE.search(said):
        return True
    match = _DONE_YET_RE.search(said)
    return bool(match) and not ('吧' in match.group() and (_TAKES_OFF_RE.search(said) or re.search(r'把|[帮给替]我|麻烦|劳驾', said)))


def _asked_items(planner, said):
    # 「还书加进清单了没」: the 「还」 is part of the name, not 「还（没）」.
    return [x for x in _items(planner, planner.now()) if x[0] and (x[0] in str(said or '') or todo_intent._named(str(said or ''), x[0]))]


def of_other_work(planner, said, text):
    """He asks after some work, not after his list, and she does not bring the list up either."""
    return bool(_LAB_WORK_RE.search(str(said or ''))) and not _asked_items(planner, said) and not any(
        re.search(r'清单|待办', s) or _BELL_RE.search(s) for s in (str(said or ''), str(text or ''))) and not _RING_RE.search(str(text or ''))


def vouched(planner, said, text, kept, changed):
    """He asks whether it was done, she says yes, and what stands on the list bears her out."""
    said, text = str(said or ''), str(text or '')
    if not asks_whether_done(said) or adds_to_it(planner, text):
        return False
    if of_other_work(planner, said, text):
        return True
    named, off = _asked_items(planner, said), bool(_TAKES_OFF_RE.search(said))
    # 「删了，清单上没有它了」 says yes; 「还没删」 does not.
    if re.search(r'没|不|未|[?？]', re.sub(r'(?:已经)?(?:没有|不在)[^，,。！!？?\n]{0,4}了', '', text) if off else text):
        return False
    if off:
        if '清' in re.sub('清单', '', said):
            return bool(changed) and not planner.open_tasks() and not _BELL_RE.search(said)
        # 「划掉了吗」: something was changed last, and it is not one she names as still there.
        return kept == 'off' and not named and not _asked_items(planner, text)
    if named:
        # 「还书和取快递都加了吗」 with only one of them there.
        parts = [p for p in todo_intent._AND_RE.split(said) if todo_intent._things(p)]
        if not_all_on(planner, said) or len(parts) > 1 and not all(_asked_items(planner, p) for p in parts):
            return False
    elif kept not in ('ring', 'list') or not re.fullmatch(r'\W*(?:(?:你|都|刚才|那[条个]?|这[条个]?|帮我|给我|的|提醒|闹钟|闹铃)*(?:记|加|写|放|弄|设|定|存|添|排)(?:好|上|下|下来|进去|进清单)?|(?:弄|搞)好)' + _DONE_YET_RE.pattern, said):
        return False                    # 「洗车记上了没」, and it is not there
    else:
        named, his = _asked_items(planner, text), set(todo_intent.moments(text))
        if not named and kept == 'ring' and (his or _BELL_RE.search(said)):
            # 「闹钟定了没」 - 「定了，下午三点」: the hour tells which one.
            named = [x for x in _items(planner, planner.now()) if x[1] and (not his or his & set(todo_intent.moments(x[1][-5:])))]
        if not named:
            return False                # 「记好了」 alone: the list is shown under it
    rings = [x for x in named if x[1]]
    if _BELL_RE.search(said) and len(rings) < len(named):
        return False
    # 「还书在清单里，开会三点叫你」: only what she says will ring has to.
    for clause in re.split(r'[，,。！!；;\n]', text):
        if _RING_RE.search(clause) or _BELL_RE.search(clause):
            if not (any(x in rings for x in _asked_items(planner, clause)) or len(rings) == len(named)):
                return False
    hours = {h for x in rings for h in todo_intent.moments(x[1][-5:])}
    return set(todo_intent.moments(text)) <= hours and not todo_intent._names_day(re.sub(r'今[天日晚]', '', text))


_CALLS_HIM_RE = re.compile(r'提醒|闹钟|闹铃|(?:叫|喊|催)醒?[你您]|会响')
# Offers, questions, conditions, a bell taken off, 「提醒你一句」 now, and calls by others.
_NO_CALL_RE = re.compile(r'[没不别未无]|[?？吗]|要是|如果|的话|[想需]要?|告诉我|说一声|几点|什么时候|哪|提醒你?一[句下声]|[差缺]|^\W*(?:顺便|再|另外|也)?提醒你(?!的)|取消|删|撤|关|停|划|去掉|抹掉|拿掉|作废|[他她]|老师|手机')
_TAKEN_OFF_RE = re.compile(r'取消|撤|删|去掉|拿掉|抹掉|停掉|作废|没了|没有了|不(?:会)?(?:再)?(?:响|叫)')
_STILL_RE = re.compile(r'(?:会|到点|到时候?|照样|照旧|仍|还是)[^，。]{0,8}(?:叫|喊|提醒|响)')
OFF_LINE = '（现在没有对得上的提醒，到时候不会响。）'
OFF_NUDGE = '（现在没有这样一条会响的提醒，刚才的话却像是还会叫他。不要再调用工具，把话重说一遍：只说做完了或撤掉了哪一条。不提这次重说。）'
NO_BELL_LINE = '（这条还没有设提醒。要我到点叫你，就说几点。）'
NO_BELL_NUDGE = ('（清单里记上了，可是这一条没有设提醒，刚才的话却像是到点会叫他。他说过几点要提醒，就用 todo 的 edit 给这一条补上 remind；'
                 '他没说几点，就什么都不要再调用，把话重说一遍：只说记下了，再问他要不要提醒、几点。不提这次重说。）')


def _hour(item):
    return set(todo_intent.moments(item[1][-5:]))


def no_bell_behind(planner, text, kind):
    """Something was recorded this turn, and she says she will call him: nothing that is set would do it."""
    items = _items(planner, planner.now())
    rings, there = [x for x in items if x[1]], [x for x in _asked_items(planner, text)]
    if kind == 'off':
        # 12-31：「八点半叫你打电话的那条，我撤了」 names the bell she took away. In such a sentence only a new promise counts.
        text = ''.join(s if not _TAKEN_OFF_RE.search(s) else '，'.join(c for c in re.split(r'[，,；;]', s) if _STILL_RE.search(c)) + '。'
                       for s in re.findall(r'[^。！!？?\n]+[。！!？?]?', str(text or '')))
    for clause in re.findall(r'[^，,。！!？?；;\n]+[？?]?', str(text or '')):
        if not _CALLS_HIM_RE.search(clause) or _NO_CALL_RE.search(clause):
            continue
        hours, own = set(todo_intent.moments(clause)), _asked_items(planner, clause)
        if hours and any(hours <= _hour(x) for x in rings):
            continue
        if kind == 'ring':                  # one was set: only what she names and will not ring counts
            if own and not any(x[1] for x in own):
                return True
        elif hours or not (any(x[1] for x in own or there) or kind == 'off' and rings and not own):
            return True
    return False


# --- the hour and the day she says are those that were set ---------------------
_RING_SPAN_RE = re.compile(
    r'((?:(?:每(?:天|日|周[一二三四五六日天]?)|工作日|大?后天|今[天日晚早]|明[天日晚早]|(?:这|本|下)?个?(?:周|星期|礼拜)[一二三四五六日天]'
    r'|(?:\d{1,2}月)?\d{1,2}[号日])的?\s*)?'
    r'(?:凌晨|清晨|清早|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|半夜|早|晚)?\s*(?:' + todo_intent._MOMENT_RE.pattern + r')?)'
    r'(?:的|整|钟|准时|左右|我|会|再|就|来|给|去|\s)*(?:(?:叫|喊|催)醒?[你您]|提醒|闹钟|闹铃|响)')
# 「定在五点」, and 「好，五点。」 by itself: it may be the hour of the thing.
_SET_AT_RE = re.compile(r'(?:设|定|记|改|调|挪|推迟?|延)(?:在|到|成|至)')
_ONLY_WHEN_RE = re.compile(r'[\s好行嗯的了吧那就天早晚上中下午周星期礼拜一二三四五六日今明后凌晨傍夜里半整钟点刻分\d:：]*\Z')
# Not said of what was just set: asked, supposed, denied, or how it was before.
_NOT_SAID_RE = re.compile(r'[?？吗没不别未]|要是|如果|的话|几点|哪|原来|原本|本来|之前|先前|刚才|取消|删|撤|还是|或者?|[他她]')
WHEN_NUDGE = ('（刚才说的提醒时间和实际写入的不一样。实际写入的是：%s。%s把刚才的话重说一遍，提醒的日期和钟点照实际写入的说，其余不变。不提这次重说。）')


def rings(planner):
    """All that will ring, as (text, hour, when it rings): compared before and after, it tells what a turn wrote."""
    out = [(r.get('text') or '', r.get('time') or '', r.get('date') or '', r.get('repeat') or 'daily', tuple(r.get('days') or ())) for r in standing(planner)]
    return out + [(t.get('text') or '', t['remind_at'][-5:], t['remind_at'][:10], 'once', ()) for t in planner.open_tasks() if t.get('remind_at')]


def _wrong_when(span, items, planner):
    """This hour, half of the day or day belongs to none of these."""
    now, hours = planner.now(), set(todo_intent.moments(span))
    pool = [x for x in items if not hours or hours & set(todo_intent.moments(x[1]))]
    if not pool:
        return True
    # 「晚上一点」 is after midnight, and so belongs to the next date.
    small = re.search(r'夜|凌晨', span) or '晚' in span and any(h < 300 for h in hours)
    if not small and not todo_intent.halves_hold(span, [(x[0], x[1]) for x in pool]):
        return True
    if re.search(r'每|工作日', span):
        return _told_wrong(planner, span, [x for x in _items(planner, now) if any(x[0] == p[0] and x[1][-5:] == p[1] for p in pool)])
    if small or not todo_intent._names_day(span):
        return False
    return all(x[2] and not todo_intent._on_day(span, datetime.date.fromisoformat(x[2]), now) for x in pool)


def when_told(planner, text, before):
    """'wrong' when the hour or day she says it will ring is not what this turn wrote, 'unsure' when it may be that of the thing, else ''."""
    after = rings(planner)
    new = [x for x in after if x not in before]
    if not new:
        return ''
    words, right = re.sub(r'别忘|不会?误|没问题|不见不散', '', str(text or '')), {h for x in new for h in todo_intent.moments(x[1])}
    said_right, unsure = bool(right & set(todo_intent.moments(words))), False
    for clause in re.findall(r'[^，,。！!？?；;\n]+[？?]?', words):
        if _NOT_SAID_RE.search(clause):
            continue
        spans = [m.group(1).strip() for m in _RING_SPAN_RE.finditer(clause)]
        spans = [s for s in spans if s]
        for span in spans:
            if _wrong_when(span, after, planner):
                return 'wrong'
            unsure = unsure or not said_right and _wrong_when(span, new, planner)
        if not spans and not said_right and todo_intent.moments(clause) and (
                _SET_AT_RE.search(clause) or _CALLS_HIM_RE.search(clause) or _ONLY_WHEN_RE.match(clause)):
            unsure = True
    return 'unsure' if unsure else ''


def when_set(planner, before):
    """「12月26日 周六 16:00 开会」 for each reminder this turn wrote."""
    out = []
    for text, hour, date, repeat, days in rings(planner):
        if (text, hour, date, repeat, days) in before:
            continue
        day = datetime.date.fromisoformat(date) if date else None
        when = ('%d月%d日 周%s' % (day.month, day.day, _DAY[day.weekday()]) if day else '工作日' if repeat == 'weekdays'
                else '每周' + '、'.join(_DAY[d - 1] for d in days) if repeat == 'weekly' else '每天')
        out.append('%s %s %s' % (when, hour, text))
    return '；'.join(out)


def when_line(planner, text, before):
    return '（实际设的提醒：%s。）' % when_set(planner, before) if when_told(planner, text, before) else ''


def when_nudge(planner, text, before, said):
    """She may have said what he asked for and set another hour: then the reminder is to be put right, not her words."""
    his = set(todo_intent.moments(said)) - {h for x in rings(planner) if x not in before for h in todo_intent.moments(x[1])}
    fix = bool(his & set(todo_intent.moments(text)))
    return WHEN_NUDGE % (when_set(planner, before), '他要的若是另一个时间，先用工具把这一条改对，不要另加一条；否则什么都不要调用。' if fix else ''), fix


def will_call(planner, said, text):
    """「三点那个会你会叫我吧」 - 「会，三点叫你」, and it is set so."""
    said, text = str(said or ''), str(text or '')
    if (not re.search(r'(?:吗|吧|么|[?？])\W*$', said) or not re.search(r'(?:叫|喊|催|提醒)醒?我', said) or _ALTERED_RE.search(text)
            or re.search(r'改|换|调|推|延|提前|取消|删|撤|关|停|划|加|记(?!得)|不用|别|再|还是|另外|顺便', said) or adds_to_it(planner, text)):
        return False
    rings, asked = [x for x in _items(planner, planner.now()) if x[1]], set(todo_intent.moments(said))
    pool = _asked_items(planner, said)
    if not pool and asked and (re.search(r'[那这][个条件]', said) or not todo_intent._things(said)):
        pool = [x for x in rings if asked <= _hour(x)]
    if not pool or any(not x[1] for x in pool):
        return False
    calls = [c for c in re.findall(r'[^，,。！!？?；;\n]+[？?]?', text) if _CALLS_HIM_RE.search(c)]
    if not calls or any(_NO_CALL_RE.search(c) for c in calls):
        return False
    hours, both, now = set().union(*map(_hour, pool)), said + '，' + text, planner.now()
    on = lambda c: any(x[2] is None or any(todo_intent._on_day(c, datetime.date.fromisoformat(d), now) for d in x[2]) for x in pool)
    return (asked | set(todo_intent.moments(text)) <= hours and all(on(c) for c in re.split(r'[，,。！!？?；;\n]', both) if todo_intent._names_day(c))
            and todo_intent.halves_hold(both, pool) and _covers(planner, both, pool) and not _told_wrong(planner, text, pool))


_NOTED_YET_RE = re.compile(r'(?:(?:记|加|添|存|设|定)(?:好|上|下来?|进去?|住)?|写(?:上去?|进去?))(?:' + _DONE_YET_RE.pattern + r')')


def asks_after_a_thing(planner, said):
    """「交电费你记了吧」, and nothing of the kind stands on the list. 「你昨天的数据记了吗」 is no such thing."""
    return bool(todo_intent._things(str(said or ''))) and not _asked_items(planner, said) and not _LAB_WORK_RE.search(str(said or ''))


def only_her_word(said, text):
    """He asks whether it was noted and she says yes; the list does not bear her out, so it is shown."""
    return asks_whether_done(said) and bool(_NOTED_YET_RE.search(str(said)) or _IS_IT_DONE_RE.search(str(said))) and not re.search(r'没|未|[?？]', str(text or ''))


def facts(planner, said='', text='', kept=''):
    """What stands, for a question whether something was recorded: the list, and what will ring if that is in question."""
    line = list_line(planner)
    bells = [x for x in _items(planner, planner.now()) if x[1]]
    if not bells and (_BELL_RE.search(str(said) + str(text)) or _RING_RE.search(str(text))):
        line += '（设着的提醒：没有。）'      # 「提醒也设好了」 with none set
    if bells and (kept == 'ring' or _BELL_RE.search(str(said) + str(text)) or _RING_RE.search(str(text)) or any(x in bells for x in _asked_items(planner, said))):
        line += '（设着的提醒：%s%s。）' % ('、'.join('%s %s' % (x[1], x[0]) for x in bells[:8]), '等 %d 件' % len(bells) if len(bells) > 8 else '')
    return line


_FACT_ECHO_RE = re.compile(r'\s*（(?:设着的提醒|清单上还没做的)：[^（）\n]*）')
_STATUS_ECHO_RE = re.compile(r'\s*[（(][^（()）\n]*(?:清单|提醒)[^（()）\n]*没有?(?:改动|动过)[^（()）\n]*[）)]')


def own_words(text):
    """That line stays in the conversation she is sent, as the fact it is. Only the program writes
    it: copied into an answer of hers, perhaps after a real change, it is taken out."""
    return _FACT_ECHO_RE.sub('', _STATUS_ECHO_RE.sub('', str(text or '')))


# These only look. Any other tool may have written or set something itself.
_LOOK_TOOLS = {'list_dir', 'read_file', 'search_files', 'system_info', 'gpu_check', 'recall', 'see_image', 'web_search', 'todo', 'remind'}
_FILE_RE = re.compile(r'文件|文档|笔记|日志|桌面|目录|表格|脚本|配置|程序|代码|[A-Za-z_]\.[A-Za-z]{1,5}(?![A-Za-z])|[A-Za-z]:[\\/]|写进|写到|存进|存到|存在')
_RING_RE = re.compile(r'到点|到时候|提醒你|叫你')


def empty_words(planner, text, tools, changing=False, looked=False, said='', kept='', fresh=False):
    """On a computer turn: words about his days that nothing recorded stands behind.

    「记下了」 may be about a file. After only looking, the clauses about files
    are left out; after real work, whole sentences are, and what remains must
    name a day or a time, or say she will call him.
    """
    if set(tools) <= _LOOK_TOOLS:
        left = [c for c in re.findall(r'[^，,；;。！？!?\n]+[，,；;。！？!?\n]*', str(text or '')) if not _FILE_RE.search(c)]
        return untrue(planner, ''.join(left), False, changing, looked, said, kept, fresh)
    left = [s for s in re.findall(r'[^。！？!?\n]+[。！？!?]?', str(text or '')) if not _FILE_RE.search(s)
            and (todo_intent._names_day(s) or todo_intent.has_time(s) or _RING_RE.search(s))
            # 「跑完了，已经设好，每晚关机」 speaks of the work just done.
            and not (todo_intent._BARE_SET_RE.search(s) and not re.search(r'提醒|闹钟|叫你|喊你', s))]
    return untrue(planner, '\n'.join(left), False, changing, looked, said, kept, fresh)


def wrote_file(name, result):
    made = {'write_file': '已写入', 'make_xlsx': '照这句说：表格做好了', 'make_docx': '照这句说：文档写好了'}
    return name in made and str(result or '').startswith(made[name])


def listed_in_file(text):
    """「帮我列个购物清单」: once it is made as a file, that is the list he wanted."""
    return bool(re.search(r'(?:列|拟|写|做|弄|整理)(?:一?下|出)?(?:一?[个份张])?[^，,。！!？?\n的]{0,12}清单', str(text or ''))
                and not re.search(r'另外|还有|还要|顺便|顺带|对了|同时|待办|任务清单|我的清单', text) and not todo_intent.wants_reminder(text))


def for_a_file(text, open_tasks):
    """「建个 trip.md，记下三条」: what he wants noted goes into the file, nothing else is asked."""
    text = str(text or '')
    return bool(re.search(r'(?<![A-Za-z])[A-Za-z0-9_-]+\.[A-Za-z]{1,5}(?![A-Za-z])|文件(?!夹)|文档|笔记|表格', text)
                and not re.search(r'另外|再|还有|还要|顺便|顺带|对了|同时|也', text)
                and not into_list(text) and not todo_intent.request(text, open_tasks, notes=False))


def is_record(name, args, result):
    """This tool call really changed the list, a reminder or her notes."""
    if name not in ('todo', 'remind', 'remember', 'forget'):
        return False
    if name in ('todo', 'remind') and str(args.get('action') or 'list').strip().lower() == 'list':
        return False
    result = str(result or '')
    if name == 'todo' and str(args.get('action')).strip().lower() == 'add':
        return '已加入：' in result
    return not re.search(r'\[(?:工具出错|需要确认)\]|^没找到', result)


def record_kind(name, args, result=None):
    """'ring' when what this call recorded will ring, 'off' when it took something away, 'list' for anything else."""
    if name == 'todo' and result is not None and str(args.get('action') or '').strip().lower() == 'add':
        # The hour she asked for may have been left out: what was written down tells.
        return 'ring' if re.search(r'^已加入：.*，\S+ \S+ 提醒$', str(result), re.M) else 'list'
    action = str(args.get('action') or '').strip().lower()
    asked = [args, *(x for x in args.get('items') or () if isinstance(x, dict))] if name == 'todo' else []
    rings = name == 'remind' and action in ('add', 'edit') or any(str(x.get('remind') or '').strip().lower() not in ('', 'none', '无', '取消') for x in asked)
    return 'ring' if rings else 'off' if re.match(r'done|complete|finish|del|remove|cancel', action) else 'list'


def _line(number, task):
    left = '（%s 留下的）' % task['date'] if task.get('left_from') else ''
    return '%d. [%s] %s%s%s%s' % (number, task['id'], task['text'], left,
                                  '（已完成）' if task.get('done') else '',
                                  '，提醒 %s' % task['remind_at'] if task.get('remind_at') and not task.get('done') else '')


def unclear_reminder(args, reminders, text, history, hinted, near=False):
    """Why this remind call does not fit what he said, or ''."""
    action = str(args.get('action') or '').strip().lower()
    if action == 'add' and reminders and not hinted and todo_intent.second_thought(text, history, reminders, near) == 'change':
        return ('[需要确认] 还没加。他像是在改已有的提醒，用 action=edit 加那一条的编号，不要另加一条：\n%s\n'
                '确实是另一件事，再 add 一次。' % reminder_lines(reminders))
    if action in ('delete', 'del') and not args.get('id') and not re.search(r'都|全|所有|一起', text):
        word = str(args.get('keyword') or args.get('text') or '').strip()
        hit = [r for r in reminders if word and word in str(r.get('text') or '')]
        if len(hit) > 1:
            return '[需要确认] 还没删，有 %d 条都对得上：\n%s\n看得出是哪条就用 id 删，看不出就问他。' % (len(hit), reminder_lines(hit))
    return ''


def unasked_add(name, args, text, fresh=False):
    """Redoing a chat turn, she may not add what he only mentioned; why not, or ''."""
    if str(args.get('action') or '').strip().lower() != 'add':
        return ''
    # 「再加一条买猫粮」, or 「牙膏也得备着」 right after another one went on the list.
    if name == 'todo' and (todo_intent.adds_on(text) or fresh and len(str(text)) <= 30 and re.search(r'[也还再]|另外', text)
                           and not re.search(r'[?？吗呢]|什么|' + todo_intent._OTHERS, text)):
        return ''
    if name == 'todo' and todo_intent.note_it(text):
        return ''
    if name == 'remind' and todo_intent.has_time(text) and not re.search(todo_intent._OTHERS, text):
        return ''
    return '[需要确认] 没有加。他这句只是在说这件事，没有要你记，也没有要你提醒。照常回他的话；觉得该记，就问他要不要记。'


def days_meant(text, said, recent, now, moving=False):
    """The dates that fit the day he named for this; [] where he names none, or his words do not settle it."""
    def days(words):
        parts = re.split(r'[，,。；;！!？?\n]', str(words or ''))
        own = [p for p in parts if todo_intent._names_day(p) and (str(text or '') in p or todo_intent._named(p, str(text or '')))]
        return own, [p for p in parts if todo_intent._names_day(p)]
    if todo_intent._names_day(str(said or '')):
        own, named = days(said)
        clauses = named[-1:] if moving else own or named
        if not moving and todo_intent._LOOSE_DAY_RE.search(todo_intent._AFTER_TOMORROW_RE.sub('', todo_intent._DATE_RE.sub('', str(said)))):
            return []
    else:
        # What he said of today's hour is settled once that hour is behind: his 「好」 means the new day.
        clauses = [p for t in recent if not past_today(t, now) for p in days(t)[0]]
    found = [todo_intent.day_of_doing(p, now, moving) for p in clauses]
    return sorted({d for f in found for d in f}) if found and all(found) else []


def day_put_right(text, date, said, recent, now):
    """The date to write down. In the very words that name this he gives one day, and only one date
    is that day: it is his word, not a guess, so a date that misses it is put right."""
    dates = days_meant(text, said, recent, now)
    if not date:
        return dates[0].isoformat() if len(dates) == 1 else ''
    if len(dates) != 1 or not wrong_day(text, date, said, recent, now):
        return date
    parts = [p for t in ([said] if todo_intent._names_day(str(said or '')) else recent) for p in re.split(r'[，,。；;！!？?\n]', str(t or '')) if todo_intent._names_day(p)]
    return dates[0].isoformat() if any(str(text or '') in p or todo_intent._named(p, str(text or '')) for p in parts) else date


def wrong_day(text, date, said, recent, now, moving=False):
    """Why this date is not on the day he named for it, or ''."""
    dates, given = days_meant(text, said, recent, now, moving), norm_date(date) or now.strftime('%Y-%m-%d')
    if not dates or given in [d.isoformat() for d in dates]:
        return ''
    name = lambda d: '%s（周%s）' % (d.isoformat(), _DAY[d.weekday()])
    return '他说的那天是%s，不是 %s。日期改对，再调用一次。' % ('或'.join(name(d) for d in dates[:4]), name(datetime.date.fromisoformat(given)))


def reminder_wrong_day(planner, args, said, recent):
    """The same for a reminder that rings once; without a date it rings at the next such hour."""
    action = str(args.get('action') or '').strip().lower()
    if action not in ('add', 'edit') or action == 'edit' and not args.get('date'):
        return ''
    past = past_today(said, planner.now())
    if past_call(past, args.get('at')):
        return past_note(past, planner.now())
    if action == 'add' and todo_intent.reminder_repeat(args, [said, *recent]) != 'once':
        return ''
    now, date, at = planner.now(), norm_date(args.get('date')), norm_time(args.get('at'))
    if action == 'add' and day_put_right(args.get('text'), date, said, recent, now) != date:
        return ''                       # it will be put right
    if not date and at:
        date = (now if at > now.strftime('%H:%M') else now + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
    why = date and wrong_day(args.get('text'), date, said, recent if action == 'add' else (), now, action == 'edit')
    return '[需要确认] 还没%s。%s' % ('设' if action == 'add' else '改', why) if why else ''


def day_unsure(text, given, date, said, recent, now):
    """Written down on a day the program changed, or one his words do not clearly give: he is to be shown it."""
    if given and given != date:
        return True
    if date in [d.isoformat() for d in days_meant(text, said, recent, now)]:
        return False
    return date != now.strftime('%Y-%m-%d') or todo_intent._names_day(str(said or ''))


def day_line(placed, text, now):
    """「（日期记在12月26日 周六。）」 for what `day_unsure` found, unless she has said that day herself."""
    days = [c for c in re.split(r'[，,。！!？?；;\n]', str(text or '')) if todo_intent._names_day(c)]
    left = []
    for name, date in placed:
        day = datetime.date.fromisoformat(date)
        if not (days and all(todo_intent._on_day(c, day, now) for c in days)):
            left.append((name, '%s%d月%d日 周%s' % ('' if day.year == now.year else '%d年' % day.year, day.month, day.day, _DAY[day.weekday()])))
    if not left:
        return ''
    return '（日期记在%s。）' % left[0][1] if len(left) == 1 else '（日期：%s。）' % '；'.join('%s，%s' % x for x in left)


_FILE_NAME_RE = re.compile(r'[\w\-]+(?:\.\w+)*\.(?:md|txt|csv|xlsx?|docx?|pptx?|json|html?|pdf|py)(?![A-Za-z0-9])', re.I)
_MAKE = r'(?:存放|另存|保存|存|写|生成|创建|新建|建|做|整理|导出|转)'
# Only what is finished: 「存成 a.py 再运行」 tells him how, 「写在 a.json 里」 tells what is where.
_SAVED_RE = re.compile(r'已经?[^，,。！!？?\n]{0,24}' + _MAKE + r'|' + _MAKE + r'(?:好|完|成功|完毕)(?!后|之后|再|就|的|以后)|' + _MAKE + r'(?:成|为|到|至|在|进|入)了'
                       r'|' + _MAKE + r'(?:成|为|到|至|进|入)[^，,。！!？?\n]{0,40}\.\w{1,5}\W{0,3}(?:里|中)?了|我[^，,。！!？?\n]{0,6}' + _MAKE + r'了')
# When he asked for a file, 「名为 cai.md，存放在当前目录下」 says as much.
_PUT_AT_RE = re.compile(_SAVED_RE.pattern + r'|(?:存放|另存|保存|存|写|生成|放)(?:成|为|到|至|在|进|入)')
_CODE_RE = re.compile(r'```.*?(?:```|\Z)|^[ \t]*(?:import \w|from \w+ import|def \w|with open|\w+[\w.]*\s*=\s*\S|[\w.]+\(.*\)\s*$)[^\n]*', re.S | re.M)
_CODE_ASKED_RE = re.compile(r'代码|脚本|程序|函数|爬虫|网页|命令|python|html|sql', re.I)
_WHEN_RUN_RE = re.compile(r'(?:跑|运行|执行|双击|点一?下|点开)|(?:脚本|程序|代码|它)(?:会|就)')
_NOT_SAVED_RE = re.compile(r'没|未|不|无法|还要|[?？吗]|要是|如果|的话|可以|就[好行]|[会想]|需要|你[^，,。]{0,6}(?:存|写|建)|之前|原来|准备|打算|稍后|待会'
                           # what a file holds, or what a program does
                           r'|^[^已]*里面?[就只还都]?(?:写|存)[了着].|它[^，,。]{0,6}把')
FILE_NUDGE = ('（%s 这个文件并不存在，刚才的话却说已经存好了。要写文件就现在用工具写，工具说写成了才能说写成了；写不了，就直说还没有写成文件，'
              '他要的内容照样给他。不提这次重说。）')


def _files(text):
    # 「放在成绩.xlsx」: the words before the name are not of it.
    return [re.sub(r'^.*(?:存|放|写|命名|整理|导出|生成)好?了?(?:在|为|成|到|进)了?', '', m.group()) for m in _FILE_NAME_RE.finditer(str(text or ''))]


def not_there(text, said, earlier, exists):
    """She says a file is saved: its name when no such file can be found, or ''. Goes by the disk, not by her words."""
    said = str(said or '')
    if re.search(r'怎么|怎样|如何|干[嘛吗啥]|干什么|是什么|(?<![帮替给])我(?:已经?|刚刚?|都)?把', said):
        return ''
    if re.search(r'解释|讲讲|什么意思|看看|看一?下', said) and not re.search(r'存|写|做|整理|生成|建|改|导出|转', said):
        return ''                           # he had something read, nothing written
    his, words = _files(said), _CODE_RE.sub('\n', str(text or ''))
    code = words != str(text or '') or bool(_CODE_ASKED_RE.search(said)) and not his      # an answer that is code
    wants = not code and not re.search(r'[?？]|[吗呢]\s*$|哪|什么', said) and bool(re.search(_MAKE + r'|放', said)) and bool(his or re.search(r'文件|文档|表格', said))
    parts, claims = [], []
    for sentence in re.split(r'[。！!？?；;\n]', words):
        before = ''
        for c in re.split(r'[，,]', sentence):
            if not _NOT_SAVED_RE.search(c):
                parts.append(c)
                claim = (_PUT_AT_RE if wants else _SAVED_RE).search(c)
                # Beside code, 「写好了」 is the code, and 「跑完，数据就存进 a.csv 了」 is what it will do.
                if claim and not (code and (_WHEN_RUN_RE.search(before + c[:claim.start()]) or not re.search(r'存|导出|文件|(?:写|建|生成)(?:成|为|到|进|入|在)', c))):
                    claims.append((c, claim))
            before += c + '，'
    if not claims:
        return ''
    # 「存成 cai.md」 - 「已经存好了」, or a turn later 「存好了吗」: the name is his.
    # 「a.txt 的内容已经写进菜单.md」: the one after the verb is the one written.
    names = [n for c, m in claims for n in _files(c[m.start():]) or _files(c)] or ([] if code else [n for c in parts for n in _files(c)])
    if not names and re.search(r'存|写|文件|表格|整理|建|做', said):
        if wants and his or re.search(r'文件|存|\.\w', '，'.join(c for c, _ in claims)):
            names = his or next((f for f in map(_files, reversed(list(earlier))) if f), [])[-1:]
    own = [n for c in re.split(r'[，,。！!？?；;\n]', said) if re.search(r'(?<![帮替给])我', c) and _SAVED_RE.search(c) and not re.search(r'[吗没]|你', c)
           for n in _files(c)]              # 「我已经存成 报告.docx 了」 is his own word
    return next((n for n in names if n not in own and not exists(n)), '')


_ASKS_SAVED_RE = re.compile(r'(?:存|写|做|生成|导出)(?:好|成|完|上|下)?了?(?:吗|没有?|么)|(?:存|放)(?:在|到)?哪')


def saved_note(text, history, exists):
    """「存好了吗」: the tools of the round before are gone from what she reads, so she is told what is on the disk."""
    if not _ASKS_SAVED_RE.search(str(text or '')):
        return ''
    before = [m for m in (history or []) if isinstance(m, dict)][:-1]
    names = _files(text) or next((f for f in (_files(m.get('content')) for m in reversed(before[-4:])) if f), [])
    there = [n for n in dict.fromkeys(names) if exists(n)]
    return '\n\n（刚在磁盘上看过，这些文件确实在：%s。他问存好没有，就照实说在。）' % '、'.join(there) if there else ''


def _desktop():
    try:                                    # it may have been moved off C:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
            return os.path.expandvars(winreg.QueryValueEx(key, 'Desktop')[0])
    except (ImportError, OSError):
        return os.path.join(os.path.expanduser('~'), 'Desktop')


def file_exists(workdir, words, deep=3):
    """A look on the disk for a file by its name: three levels of the work folder, the desktop, and folders spoken of."""
    places, words = [_desktop()], str(words or '')
    for path in re.findall(r'[A-Za-z]:[\\/][^\s，。；"\'`<>|*?]+', words) + re.findall(r'[A-Za-z]:[\\/][^\n，。；"\'`<>|*?]*?\.\w{1,5}(?!\w)', words):
        places += [path, os.path.dirname(path)]
    for path in re.findall(r'[\w\-.]+(?:[\\/][\w\-.]+)+', words):     # 「表/二月/深.txt」 of the work folder
        first = re.match(r'[^\\/]+', path).end()        # 「存到表/二月/深.txt」: words stick to it
        places += [os.path.join(workdir, os.path.dirname(path[i:])) for i in range(min(first, 30))]

    def exists(name):
        name = name.lower()

        def here(files):        # 「做好了见成绩.xlsx」, 「a b.txt」: words may stick to the name, a blank cuts it
            return any('.' in f and (name.endswith(f.lower()) or re.search(r'[^\w.]' + re.escape(name) + r'\Z', f.lower())) for f in files)
        try:
            if any(here(os.listdir(p)) for p in set(places) if os.path.isdir(p)):
                return True
            for folder, inner, files in os.walk(workdir):
                if here(files):
                    return True
                level = os.path.relpath(folder, workdir).count(os.sep) + (folder != workdir)
                inner[:] = [d for d in inner if level < deep and not d.startswith('.') and d not in ('node_modules', '__pycache__')]
        except OSError:
            return True                     # cannot look: say nothing
        return False
    return exists


def reminder_lines(reminders):
    when = {'daily': '每天', 'weekdays': '工作日', 'weekly': '每周', 'once': ''}
    return '\n'.join('[%s] %s%s %s %s' % (r.get('id'), when.get(r.get('repeat'), ''), '、'.join(_DAY[d - 1] for d in r.get('days') or []) or r.get('date') or '',
                                          r.get('time'), r.get('text')) for r in reminders) or '一条也没有'


def listing(planner):
    shown = planner.view()
    lines = [_line(i, t) for i, t in enumerate(shown['today'], 1)] or ['今日任务是空的']
    if shown['later']:
        lines.append('之后的：')
        lines += ['%s（%s）' % (_line(i, t), t['date']) for i, t in enumerate(shown['later'], len(shown['today']) + 1)]
    return '\n'.join(lines)


def turn_note(planner, text, history):
    """Extra system text for a planning or list turn."""
    now = planner.now()
    next_day = now + datetime.timedelta(days=1)
    head = '\n\n【今日任务】现在是 %s 周%s，明天是 %s 周%s。清单：\n%s\n另外设好的提醒：\n%s\n' % (
        now.strftime('%Y-%m-%d %H:%M'), _DAY[now.weekday()], next_day.strftime('%Y-%m-%d'), _DAY[next_day.weekday()],
        listing(planner), reminder_lines(standing(planner)))
    if is_plan_request(text):
        return head + (
            '他要你安排时间。先给他看安排，每件事一行，写成「时间 事情」，只排他说过的、清单里已有的和习惯里明确有的事；'
            '信息不够就先问。最后问他这样放进清单行不行。现在还没有写进清单，不能说已经放进去。'
            '不要替他决定哪条要提醒；可以告诉他，想在哪条加提醒说一声就行。')
    return head + (
        '用 todo 改清单，用 remind 管每天、每周这类重复提醒。清单里某件事的提醒，用 todo 的 remind 参数，'
        '只加在他点名的那几条上，其余一律不加。他刚同意你的安排时，把安排里的事逐条加进清单。'
        '他没说为什么事叫他时，text 只写「时间到了」，不替他编一件事。'
        '只响一次的闹钟、叫醒、到点喊他也用 remind，repeat 填 once 并给 date；「过多久」从现在的时间往后算。'
        '他只说几点、没说上午还是下午时，取从现在起最近的那一次，回话时说清是哪天几点。'
        '他说的是事情几点开始、没说几点提醒时，先把事记进清单，再问他想几点被提醒。'
        '他改口说「改成几点」「不用叫了」，多半指刚设的那条：用 remind 的 edit 或 delete，id 填方括号里的编号。'
        '他问记了什么、会不会叫他，清单和提醒都要看，照实答；编号不念给他听。'
        '他没说清是哪一条、几点或什么事，就先问，不要替他定。工具返回什么结果就照实说；没有成功的，不能说记下了或到点叫他。')


TODO_TOOL = {'type': 'function', 'function': {
    'name': 'todo',
    'description': '管主界面上能打勾的任务清单。action=add 用 items 一次加一条或多条；done 打勾；undone 取消打勾；'
                   'edit 改内容、日期或提醒；delete 删掉；list 查看。除 add 和 list 外都要给 id（清单里方括号中的编号）。'
                   '你排的计划必须等他同意后才能加。remind 只在他明确要求提醒的那一条上填。',
    'parameters': {'type': 'object', 'properties': {
        'action': {'type': 'string', 'description': 'add / done / undone / edit / delete / list'},
        'items': {'type': 'array', 'description': 'action=add 时用', 'items': {'type': 'object', 'properties': {
            'text': {'type': 'string', 'description': '任务内容；有时间安排就写在前面，如「14:00 写实验报告」'},
            'date': {'type': 'string', 'description': 'YYYY-MM-DD，不填就是今天'},
            'remind': {'type': 'string', 'description': '提醒时间 HH:MM 或 YYYY-MM-DD HH:MM；他没要求就不要填'}},
            'required': ['text']}},
        'id': {'type': 'string', 'description': '任务编号，如 t1766361600000'},
        'text': {'type': 'string', 'description': 'edit 时的新内容'},
        'date': {'type': 'string', 'description': 'edit 时的新日期'},
        'remind': {'type': 'string', 'description': 'edit 时的新提醒时间；填 none 取消提醒'}},
        'required': ['action']}}}


def _other_or_undated(planner, args, task_id, said):
    """「还书换成周六」 with no 还书 on the list: another item is not to be renamed into it. And a move needs its day."""
    task, said = next((t for t in planner.tasks() if t.get('id') == task_id), None), str(said or '')
    moved = todo_intent._CHANGE_RE.search(said)
    if not task or not moved:
        return ''
    old, new = str(task.get('text') or ''), str(args.get('text') or '').strip()
    if new and todo_intent._named(said[:moved.start()], new) and not todo_intent._named(said, old) and not todo_intent.same_topic(new, old):
        return '这条是「%s」，他说的是「%s」，两件事不一样。清单上没有他说的那条，就直说没有，问他要不要新加。' % (old, new)
    days = [d.isoformat() for d in days_meant(new or old, said, (), planner.now(), True)]
    if days and not args.get('date') and not args.get('remind') and task.get('date') not in days:
        return '他要改到 %s，date 没有填。填上 date，再调用一次。' % '或'.join(days[:4])
    return ''


def right_year(value, now):
    """12-31：on New Year's Eve the model wrote 「明天」 as 2026-01-01.  A day ten months or more
    behind us, and less than two months ahead in the year after, is that coming day."""
    text = str(value or '').strip()
    day = norm_date(text[:10])
    if not day:
        return value
    given = datetime.date.fromisoformat(day)
    if (now.date() - given).days < 300:
        return value
    try:
        coming = given.replace(year=given.year + 1)
    except ValueError:                      # 29 February
        return value
    return coming.isoformat() + text[10:] if 0 <= (coming - now.date()).days < 60 else value


def dates_put_right(args, now):
    """The same for every date a call of todo or remind carries."""
    args = dict(args, **{k: right_year(args[k], now) for k in ('date', 'remind') if args.get(k)})
    if isinstance(args.get('items'), list):
        args['items'] = [dates_put_right(x, now) if isinstance(x, dict) else x for x in args['items']]
    return args


def run_todo(planner, args, user_msg='', recent=(), placed=None):
    """Execute the tool; the two user rules are enforced here, not only asked for."""
    args = dates_put_right(args, planner.now())
    action = str(args.get('action') or 'list').strip().lower()
    said = [user_msg, *recent]
    may_remind = any(re.search(r'提醒|叫我|喊我|到点', t) or todo_intent.wants_reminder(t) for t in said)
    time_said = any(todo_intent.has_time(t) for t in said)
    try:
        if action == 'add':
            items = args.get('items') or ([{k: args[k] for k in ('text', 'date', 'remind') if args.get(k)}] if args.get('text') else [])
            items = [x if isinstance(x, dict) else {'text': x} for x in items]
            if not items:
                return '[工具出错] 没有给要加的任务。'
            if is_plan_request(user_msg):
                return '[需要确认] 还没加。先把安排列给他看，他同意后再写进清单。'
            out, past = [], past_today(user_msg, planner.now())
            for item in items:
                if past_call(past, item.get('remind') or item.get('text')):
                    out.append('没加「%s」：%s' % (item.get('text'), past_note(past, planner.now())))
                    continue
                # 「14:00 开会」: the time he agreed to is in the task itself.
                timed = time_said or todo_intent.has_time(item.get('text'))
                unsaid = '（他没有说几点，要先问他）' if item.get('remind') and may_remind and not timed else ''
                given = norm_date(item.get('date'))
                item = dict(item, date=day_put_right(item.get('text'), item.get('date'), user_msg, recent, planner.now()))
                if given and item['date'] != given and str(item.get('remind') or '').startswith(given):
                    item['remind'] = item['date'] + str(item['remind'])[len(given):]
                remind = item.get('remind') if may_remind and timed else ''
                off = wrong_day(item.get('text'), item.get('date'), user_msg, recent, planner.now())
                if off:
                    out.append('没加「%s」：%s' % (item.get('text'), off))
                    continue
                try:
                    task = planner.add_task(item.get('text'), str(item.get('date') or ''), remind)
                    if placed is not None and day_unsure(task['text'], given, task['date'], user_msg, recent, planner.now()):
                        placed.append((task['text'], task['date']))
                    out.append('已加入：%s（%s）%s' % (task['text'], task['date'],
                               '，%s 提醒' % task['remind_at'] if task['remind_at'] else '，没有设提醒' + unsaid))
                except ValueError as error:
                    out.append('没加「%s」：%s' % (item.get('text'), error))
            return '\n'.join(out) + '\n\n现在的清单：\n' + listing(planner)
        if action == 'list':
            return '%s\n另外设好的提醒：\n%s' % (listing(planner), reminder_lines(standing(planner)))
        task_id = str(args.get('id') or '').strip().strip('[]')
        if action == 'delete':
            planner.delete_task(task_id)
        elif action in ('done', 'undone'):
            planner.change_task(task_id, done=action == 'done')
        elif action == 'edit':
            off = args.get('date') and wrong_day(args.get('text') or next((t['text'] for t in planner.tasks() if t.get('id') == task_id), ''),
                                                 args['date'], user_msg, (), planner.now(), True)
            if off:
                return '[需要确认] 没有改。' + off
            off = _other_or_undated(planner, args, task_id, user_msg)
            if off:
                return '[需要确认] 没有改。' + off
            remind = args.get('remind')
            if remind is not None:
                remind = '' if str(remind).strip().lower() in ('none', '无', '取消', '') else remind
                if remind and not may_remind:
                    return '[需要确认] 他没有要求给这条加提醒，没有改。'
                current = next((t['text'] for t in planner.tasks() if t.get('id') == task_id), '')
                if remind and not (time_said or todo_intent.has_time(current)):
                    return '[需要确认] 他没有说几点提醒，没有改。先问他。'
            planner.change_task(task_id, text=args.get('text') or None, date=args.get('date') or None, remind=remind)
            # 「明天来不及了，后天吧」: a day the words do not settle is shown to him here as well.
            task = next((t for t in planner.tasks() if t.get('id') == task_id), None)
            if placed is not None and args.get('date') and task and task['date'] not in [
                    d.isoformat() for d in days_meant(task['text'], user_msg, (), planner.now(), True)]:
                placed.append((task['text'], task['date']))
        else:
            return '[工具出错] 不认识的 action：%s' % action
        return '改好了。现在的清单：\n' + listing(planner)
    except ValueError as error:
        return '[工具出错] %s\n现在的清单：\n%s' % (error, listing(planner))

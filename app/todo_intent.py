"""Which messages ask to change or read the task list and the reminders.

Rules are written per way of asking, not per sentence (user request of
2026-12-24): being called, alarms, being told after a while, not forgetting,
noting down, changing one listed item, asking what is left, and answering a
question about any of these.  ``promises`` is the other side: her words that
claim something was noted or will ring.
"""
import datetime
import re

_S = r'[^。！？!?\n]'                        # stays inside one sentence
_NUM = r'[0-9零〇一二两三四五六七八九十]{1,3}'
_PART = r'(?:凌晨|清晨|清早|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|半夜|今早|今晚|明早|明晚)'
# 「一点」 is a time only next to a time word: 有一点累 / 快一点 are not.
CLOCK_RE = re.compile(
    r'(?<!\d)\d{1,2}\s*[:：]\s*\d{2}(?!\d)'
    r'|' + _PART + r'\s*' + _NUM + r'\s*点'
    r'|(?<![第有快慢早晚好差多少大小轻重再近远高低])(?:' + _NUM + r')(?<![^十]一)(?<!^一)\s*点(?!建议|意见|理由|原因|要求|不足|好处|坏处|区别)'
    r'|(?<![第有快慢早晚好差多少大小])一点(?=钟|半|整|[一三]刻|' + _NUM + r'分|' + _S + r'{0,3}(?:叫|喊|催|提醒))'
    r'|(?:中午|正午|半夜)(?=叫|喊|提醒|的时候)')
DURATION_RE = re.compile(r'(?:' + _NUM + r'|半|几)\s*个?半?\s*(?:分钟|刻钟|小时|钟头|秒钟?|分)(?!之)')
DAY_RE = re.compile(
    r'今[天日早晚]|明[天日早晚]|后天|大后天|(?:这|本|下)*个?(?:周|星期|礼拜)[一二三四五六日天末]'
    r'|(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[号日](?!线|楼|馆)|月底|月初|月末|睡前|待会儿?|等会儿?|等下|过会儿?|到点|到时候?')
RECUR_RE = re.compile(r'每(?:天|日|晚|早|周|星期|礼拜|个?月|个?工作日|隔)|天天|工作日|以后都|周[一二三四五六日]到周[一二三四五六日]')


def _when(text):
    return bool(CLOCK_RE.search(text) or DURATION_RE.search(text) or DAY_RE.search(text) or RECUR_RE.search(text))


def has_time(text):
    """A moment she can set: a clock time or 「多久以后」."""
    return bool(CLOCK_RE.search(str(text or '')) or DURATION_RE.search(str(text or '')))


# --- who did it, and when ---------------------------------------------------
_OTHERS = (r'(?:我?(?:妈妈?|爸爸?|爷爷|奶奶|外公|外婆|姥姥|姥爷|哥哥?|姐姐?|弟弟?|妹妹?|老婆|老公|女朋友|男朋友|对象)'
           r'|老师|老板|领导|经理|组长|班长|导师|教练|室友|舍友|同学|同事|朋友|邻居|房东|司机|保安|护士|医生|别人|有人|人家|客服|系统|手机|软件|日历|闹钟'
           r'|(?:外卖|快递|服务|物业|配送)(?:员|小哥|师傅)?|[他她它]们?|谁)')
_GAP = r'(?:每天|天天|每次|总是?|老是?|又|刚刚?|刚才|昨[天晚]|今[天早]|也|都|会|就|还|在|一直|经常|已经|特地|特意|一大早|点名|过来|跑来|打电话|发消息|' \
       + _PART + r'|' + _NUM + r'点半?)*'
_BY_OTHERS_RE = re.compile(_OTHERS + _GAP + r'(?:来)?(?:叫醒?|喊|催|提醒|告诉|通知|赶|撵|押|轰)我')
_PAST_RE = re.compile(r'(?:昨天|昨晚|前天|刚才|刚刚|上次|上回|那天|那时|以前|从前|小时候|当年)'
                      r'(?:(?!今|明|后天|以后|待会|等会|等下|每)' + _S + r'){0,14}(?:叫醒?|喊|催|提醒|告诉|通知)(?:了|过)?我')
_WHY_RE = re.compile(r'(?:为什么|为啥|干嘛|干吗|怎么(?:总|老|又|不|没|还)|是不是(?:总|老))' + _S + r'{0,8}(?:叫|喊|催|提醒)')

# --- 叫我 / 喊我 / 催我 --------------------------------------------------------
_CALL = r'(?:叫|喊|催|戳|敲|呼)(?:醒|一下|一声)?我'
_NAMING_RE = re.compile(r'叫我(?:一声)?(?:亲爱|主人|宝|名字|全名|大名|小名|外号|昵称|哥|姐|老师|(?:小|老|阿)[^时早点睡]{1,2}(?:$|[吧，。！就好]))')
_WAKE_RE = re.compile(r'(?:叫|喊|弄|吵|闹)醒我|(?:把|让)我[^，。！？!?\n]{0,6}?(?:叫|喊|弄|拽|拉|拖|薅|哄|吵|闹)(?:醒|起来?)(?!了|过)|(?:赶|撵|押|轰)我(?:早点|按时|准时|快点)?(?:去|上)?(?:起床|睡|上床)|(?:叫|喊|催)我(?:一下|一声)?(?:早点|按时|准时|快点)?(?:起|睡|上床|出门|下楼|出发|吃药|关灯)')
_CALL_RE = re.compile(_CALL)
# 「两点拉我去开会」: only when the hour opens the clause, so nobody else is doing it.
_FETCH_RE = re.compile(r'(?:^|[，,。！？!?\s]|麻烦你?|你)(?:' + DAY_RE.pattern + r'|\s)*(?:' + CLOCK_RE.pattern + r')(?:半|整|钟|[一三]刻|的时候|你|记得|来|再|准时)*(?:拉|拽|拖|赶|催|撵)我(?:去|出门|下楼|起)(?!了|过|的)')
_TELL_RE = re.compile(r'(?:告诉|通知|提示|知会)我(?:一声|一下)?(?=$|[，。！!,、\s吧哦啊呀]|该|要|得|去|别|起|出)|(?:跟|和|给)我(?:说|讲|吱)(?:一声|一下|声)|(?:说|吱|响|告诉|通知|提醒|叫|喊|嚷|吼|招呼)(?:我)?一?(?:声|嗓子)')
# 「周日要交房租，到时候跟我说一声」: a day and no hour. It is a reminder all the same, and she asks the hour.
_SOMEDAY_RE = re.compile(DAY_RE.pattern.replace('|到点|到时候?', '') + r'|' + RECUR_RE.pattern
                         + r'|下下?个?(?:周|月|星期|礼拜)|过[两几]天|年[底初]|元旦|除夕|春节|过年|清明|端午|中秋|国庆|五一|双十一|生日')
_CUE = r'(?:到时候?|到那天|当天|那天|临时|提[前早]|前一[天晚]|头[一两]?天|临走|出门前|睡前|记得|别忘了|千万)'
_CUE_RE = re.compile(_CUE)
_POLITE_RE = re.compile(r'能不能|可不可以|能否|要不要|行不行|好不好|(?:别|不要|不能|可别)忘了?')
_TELL_END_RE = re.compile(r'(?:吧|哦|啊|呀|哈|呗|行吗|好吗|可以吗|就行|就好|谢谢)*(?:$|[，。！？!?,、；;～~\s]|该|要|得|去|别)')
# 「到时候告诉我一声带身份证」: what she is to say follows at once. A question or a result is an answer instead.
_TELL_WHAT_RE = re.compile(r'(?![^，,。！？!?\n]*(?:什么|怎么|哪|谁|几|多少|多久|吗|是否|你|结果|情况|答案|成绩|消息|(.)[不没]\1))[^，,。！？!?；;\n]{2,14}(?=$|[，,。！!；;\n])')
# 「小王说到时候告诉我一声」: it is his friend who will, and he only tells of it. 「帮我记着小王说…」 asks her.
_RELAYED_RE = re.compile(r'(?:^|(?<=[，,。！？!?；;\s]))(?!你|我(?:说|也|都|想|就|再)|[^，,。！？!?\n]{0,6}[跟和给对听])(?:(?!记(?!者)|帮|替|提醒|别忘|麻烦)[^，,。！？!?\n]){1,6}?(?:说|答应|约好|保证|讲)(?:好|过|了)*(?:她|他)?'
                         r'(?:' + DAY_RE.pattern + r')?(?:到时候?|到那天|当天|那天|临时|提[前早]|前一[天晚]|头一?天|' + _PART + r'|会|就|再|来|要|一定)+(?:来|去)?(?:(?:叫醒?|喊|催|提醒|告诉|通知|知会)我|(?:跟|和|给)我(?:说|讲))[^，,。！？!?；;\n]*')
# 「朋友忘了提醒我，结果迟到了」: what somebody else did not do is no request; the rest of the message may be one.
_FORGOT_ME_RE = re.compile(_OTHERS + r'(?:' + DAY_RE.pattern + r'|又|也|都|总是?|老是?|居然|竟然|好像|可能|每次)*(?:忘(?:记)?了?|没有?|不)(?:来|去)?'
                           r'(?:(?:叫醒?|喊|催|提醒|告诉|通知|知会)我|(?:跟|和|给)我(?:说|讲))[^，,。！？!?；;\n]*')
# 「提前一天通知我准备钱」: without 「一声」 what follows has to be something to do, or it is an answer he wants.
_TELL_TO_DO_RE = re.compile(r'(?:告诉|通知|提示|知会)我(?=(?:先|再|把|要|去)?(?:准备|收拾|整理|打印|检查|带|交|买|取|拿|还|付|缴|寄|订|约|充|洗|出门|出发|起床|打电话|换|续|报名|吃药|关|开))')
# What he wants told is an answer, or it is somebody else who tells or is told.
_ANSWER_RE = re.compile(r'什么|怎么|怎样|如何|哪|谁|几[点号个]|多少|多久|吗|是否|(.)[不没]\1')
_ON_HIS_SIDE_RE = re.compile(r'你(?!' + _CUE + r'|再|也|就|来|帮|给|替|跟|和|说|告诉|通知|提示|$)|有空|到家|到了|落地|忙完|想好|决定|要是|如果|的话')


def _tells_that_day(text, match):
    before, after = text[:match.start()], text[match.end():]
    last = re.split(r'[，,。！!；;：:\n\s]', before)[-1]
    event, teller = before[:len(before) - len(last)], _POLITE_RE.sub('', last)
    then = _CUE_RE.search(teller)
    if not re.search(r'声|嗓子|[叫喊催]', match.group()) and not then:
        return False            # 「明天的考试，跟我说一下」 asks about the exam
    if not _SOMEDAY_RE.search(before) and not (
            '到时' in teller and re.search(r'(?:要|得|该)(?!是|不|到)', before) or re.fullmatch(r'(?:那|嗯|你|行|好)*到时候?(?:你|再|记得|麻烦)*', before)):
        return False
    if not (_TELL_END_RE.match(after) or then and _TELL_WHAT_RE.match(after)) or _ANSWER_RE.search(event) or _ANSWER_RE.search(teller) or _ON_HIS_SIDE_RE.search(before):
        return False
    if re.search(r'没|不|别|会(?!议|考|员)|' + _OTHERS + r'|大家|(?:跟|和|给|向|同)(?!我)', teller):
        return False
    return '我' in match.group() or not re.search(r'我(?!要|得|该)', teller)


# --- 闹钟 -------------------------------------------------------------------
_BELL = r'(?:闹钟|闹铃|倒计时|计时器|定时器)'
_TIMER_RE = re.compile(r'(?:帮我|给我|替我|来个|^|[，。！\s])(?:定时|计时|倒数|倒计时)(?=' + _S + r'{0,4}(?:' + DURATION_RE.pattern + r'|' + CLOCK_RE.pattern + r'))')
_BELL_SET_RE = re.compile(
    r'(?:设|定|订|调|开(?!始)|来|加|弄|搞|整|建|要|(?<![早晚])上(?=个))' + _S + r'{0,12}' + _BELL
    + r'|(?:取消|关掉?|删掉?|改|换|停掉?|去掉)' + _S + r'{0,10}' + _BELL
    + r'|' + _BELL + _S + r'{0,8}(?:设|定|调|改|推迟|提前|换|挪)(?:到|成|为|在|个|一下)'
    + r'|(?:帮我|给我|替我)' + _S + r'{0,8}' + _BELL
    # 「我把闹钟按掉三次」 tells what he did: 「把闹钟…」 asks only when what follows sets, moves or stops it.
    + r'|把' + _S + r'{0,8}' + _BELL + r'(?!按|摁)' + _S + r'{0,2}(?:设|定|调|改|推迟|提前|延后|往[前后]|换|挪|取消|删|关|停|去掉|开|撤|清)'
    + r'|' + _BELL + _S + r'{0,4}(?:取消|删|关|不要)(?:掉|了)?吧?\s*(?:$|[。！，])')
# A program, picture or song about one is something to make, not to set.
_MADE = r'(?:的)?(?:小|网页|简单的?|桌面|手机|版)?(?:程序|软件|应用|工具|脚本|代码|网页|页面|网站|小程序|插件|组件|功能|界面|图标|图片|模块|函数|[Aa][Pp][Pp]|铃声|作文|故事)'
_MADE_RE = re.compile(r'(?:关于|有关)(?:闹钟|闹铃|倒计时|提醒|备忘录?|清单)|(?:闹钟|闹铃|倒计时|计时器|定时器|提醒|备忘录?|待办|清单|任务)' + _MADE)
# 「你以前会设闹钟吗」 asks about her; 「你能帮我设个闹钟吗」 does not.
_HER_HABIT_RE = re.compile(r'(?:^|[，。！？,\s])(?:那)?(?:你|您)(?:以前|从前|平时|平常|自己|也|有时候?|一般|通常|早上|每天|会不会|用不用|需要|喜欢|习惯|用|会(?!帮|替|给))'
                           r'(?!' + _S + r'{0,10}(?:帮我|替我|给我|叫我|喊我|催我|提醒我))' + _S + r'{0,14}(?:[?？]|吗|么|呢|不)')
_BELL_TALK_RE = re.compile(r'(?:怎么|如何|怎样|咋)' + _S + r'{0,6}(?:设|定|调|开|关|取消|用)|(?:设|定|订|开|调|上)(?:了|过)' + _S + r'{0,8}' + _BELL
                           + r'|' + _BELL + _S + r'{0,3}(?:响|吵|坏|没响|是谁|是什么|为什么)|没听(?:见|到)' + _S + r'{0,4}' + _BELL
                           + r'|' + _OTHERS + r'[^，,。！？!?\n]{0,6}(?:忘|不|没)[^，,。！？!?\n]{0,4}(?:设|定|订|开|上)[^，,。！？!?\n]{0,3}' + _BELL + r'[^，,。！？!?\n]{0,3}$')
# 「我刚把闹钟关了又睡着了」 tells what happened; the rest of the message still counts.
_BELL_STORY_RE = re.compile(r'(?:我(?:就|又|都|刚刚?|刚才|直接|顺手|已经|迷迷糊糊地?|' + _PART + r'){0,3}|(?:昨[天晚]|今[天早]|早上|刚刚?|刚才)(?:又|就|我|顺手|直接){0,3})'
                            r'(?:把)?(?:关|按|掐|' + _BELL + r')' + _S + r'{0,4}(?:关|按|掐|停|了|掉)' + _S + r'{0,3}(?:了|' + _BELL + r')[^，。！？!?\n]*')
# --- 别忘 / 帮我记 ------------------------------------------------------------
_FORGET_RE = re.compile(r'别(?:让|叫|给)我' + _S + r'{0,3}忘(?!了?[你他她我]|记?[你他她])|(?:免得|省得|防止|以防)我?(?:又|再|会|给)?忘')
_MISS_RE = re.compile(r'(?:别|不要|不能|千万别)(?:让|叫|给)我' + _S + r'{0,4}(?:错过|误了|耽误|迟到|睡过|漏掉?|晚了)|(?:免得|省得|以防|防止)我?' + _S + r'{0,3}(?:错过|迟到|睡过头|误了)')
_MEMO_RE = re.compile(r'(?<![爱欢会])(?:留|写|加|做|记|建|来|添|存|弄)(?:一?个|一?条|一?份|下|上|进|到|在)?(?:我的)?(?:备忘录?|便签|便条|待办)(?!' + _MADE + r')|(?:^|[，。！\s]|帮我|给我)备忘(?:一下|一条|[：:])')
_RECALL_ME_RE = re.compile(r'(?<![你他她还不])记得(?:叫|让|喊|催)我')
_FEAR_RE = re.compile(r'(?:怕|担心|容易|总是?|老是?|肯定|一定会|又要)(?:自己|我)?(?:会|又|再|给)?忘')
# 「你记得喊我收快递」 is asked of her though no hour is named; 「你还记得叫我什么吗」 is not.
_REMEMBER_CALL_RE = re.compile(r'(?:^|[，,。！!\s])(?:到时候?|到点|你|可|一定|千万|要|得)*记得(?:叫|喊|催)(?:醒|一下|一声)?我(?!什么|的|过|了)')
_LONG_AGO_RE = re.compile(r'昨天|昨晚|前天|上次|上回|那天|那时|以前|从前|小时候|当年')
_NOTE_RE = re.compile(r'(?:(?:帮|替|给|麻烦你?)我?(?:先)?记|(?<![我你他她们笔日标登忘惦])记)(?:一下|一笔|一条|下来?|着|住|上|个)')
_NOTE_LIKING_RE = re.compile(r'记(?:住|着|一下)[，：:]?\s*我(?:很|最|特别|一直|平时|一般)?(?:喜欢|爱|不爱|不吃|讨厌|习惯|不喜欢|对)')
# 「帮我记上」「帮我盯着点时间」: asked of her in so many words, the matter may stand before it.
_NOTE_FOR_ME_RE = re.compile(r'(?:帮|替|给)我(?:先)?记(?:一?下|一笔|上|着)')
_WATCH_RE = re.compile(r'(?:帮|替|给)我(?:盯|想|看|留意|惦记|留心)着(?:点儿?|些|一?下)?(?!好|怎么|办法|什么)|'
                       r'(?:帮|替|给)我(?:盯|看|留意|留心|掐|算|注意|数)(?:着|好|住|个)?(?:点儿?|一?下)?(?:时间|表|钟)(?!管理|复杂|差)')
# 「写待办」 is as often talked about as asked for, and nobody can list the ways of
# talking: only the ways of asking count as one. 「写个待办」 is a whole clause, 「帮我记备忘」 names her.
_PAD = r'(?:备忘录?|便签|便条|待办)'
_ASK_LEAD = r'\s*(?:那就?|再|就|先|来|也|顺便|对了|我要|我想|你|您|请|麻烦你?|(?:帮|给|替)我)*'
_PAD_ASKED_RE = re.compile(_ASK_LEAD + r'(?:写|记|加|建|留|添|做|弄|来|存)(?:下|上)?(?:一?[个条份张项])(?:我的)?' + _PAD
                           + r'(?:吧|呗|啊|哈|好吗|好不好|好么|行吗|行不行|可以吗|成吗|谢谢)?\s*[?？]?\s*')
_PAD_FOR_ME_RE = re.compile(r'(?:帮|给|替)我|麻烦你|(?:记|写|加|放|存|添)(?:进|到|在|入)(?:我的)?' + _PAD)
_ONE_MORE_RE = re.compile(_ASK_LEAD + r'(?:加|记|写|添)(?:上|下)?一?[条个项](?!月|人|字|小时|钟头).+')
# Something on the fire cannot be watched by her, only timed: she asks when to call.
_TIMED_THING_RE = re.compile(r'锅|汤|粥|饭|火|炉|灶|烤箱|水壶|开水|烧水|洗衣机|蒸|煮|炖|焖|时间')
_DO_RE = re.compile(r'(?:要|得|该|去|交|买|还(?!是|有|没|挺)|取|拿|缴|付|寄|带|订|约|开会|考试|打电话|回(?:邮件|信|电话))')
# --- 提醒 -------------------------------------------------------------------
_REMIND_ME_RE = re.compile(r'(?:提醒|提心|题醒|提星)(?:一下|下)?(?:我|俺|咱)|给我(?:一?个|来个)?提醒')
_REMIND_SET_RE = re.compile(r'(?:设|加|定|建|取消|删|关|改|停)' + _S + r'{0,10}提醒|提醒' + _S + r'{0,6}(?:取消|删|关掉|改到|改成|停掉)')
_REMIND_TALK_RE = re.compile(
    r'(?:谢|多亏|感谢|幸亏|幸好|还好)' + _S + r'{0,6}提醒|你(?:倒是?|这句|这话)?(?:也)?提醒(?:了|到|得)|提醒了|被提醒|提醒我想起'
    r'|提醒我的(?:人|是|话)|提醒你|(?:温馨|友情)提醒|(?:怎么|如何|怎样)' + _S + r'{0,4}(?:设|加|关|用|取消)' + _S + r'{0,4}提醒|提醒(?:功能|是怎么|怎么)')
# What he wants to hear again, not something he has to do.
_KNOWLEDGE_RE = re.compile(
    r'定律|定理|公式|定义|原理|概念|意思|内容|名字|叫什么|歌词|剧情|历史|区别|步骤|写法|读法|用法|拼写|答案|知识|规则|是什么|什么是|怎么|如何|为什么|为啥'
    r'|是谁|谁是|哪[里儿个些年天]?|几[个岁月年]|多少|上次|上回|之前|刚才|刚刚|昨天|说到|讲到|聊到|想不起来|记不起来')
# --- 清单里的某一条 / 查看 ------------------------------------------------------
_FINISH_RE = re.compile(r'做完|完成|搞定|弄好|弄完|写完|交了|办好|办完|打勾|打个勾|勾掉|勾上|买好|买了|买完|还了|寄了|结束了|[完好到掉过]了|回来了')
_SOME_DAY = r'今[天晚]|明[天早晚]|大?后天|(?:这|本|下)?个?(?:周|星期|礼拜)[一二三四五六日天末]|\d{1,2}\s*[号日]'
_CHANGE_RE = re.compile(r'划掉|划了|勾掉|打勾|去掉|删掉|删了|取消|不用[^，。]{0,3}了|不做了|不去了|不买了|改(?:到|成|为|在)|推迟|推到|挪到|往后|提前到|拖到'
                        r'|换(?:到|成|在|为)?(?:一?天|' + _SOME_DAY + r')|(?:挪|改|推|拖)(?:' + _SOME_DAY + r')|改天(?:吧|再)|还是(?:' + _SOME_DAY + r')[^，。？?吗]{0,4}(?:去|做|办|弄|吧)|[帮给替]我(?:改|换|挪)(?:一?下|个)')
# 「取快递那条别放周日了，换成周六」: one of the list, whether it is there or not.
_THAT_MOVED_RE = re.compile(r'\w{2}(?:那一?条|那件事|那项)' + _S + r'{0,3}[^。！？!?\n]{0,12}(?:改|换|挪|推迟?|放)(?:到|成|在)?(?:' + _SOME_DAY + r')(?![^。\n]*(?:[?？]|吗|么$))')
_ORDINAL_RE = re.compile(r'第[一二三四五六七八九十\d]+[条项件]|最后[一那][条项件]')
_LISTS = r'(?:清单|待办|任务|提醒|闹钟|日程)'
_READ_RE = re.compile(
    r'(?:^|[，,。！!；;\s]|[帮给替]我|先|再|来)(?:翻|瞄|瞅|瞧|扫)(?:翻|瞅|瞧|扫)?(?:一?[眼下遍])?(?:我的|今天的|明天的|现在的)?' + _LISTS + r'(?!式|\.)|'
    r'(?:看|查|(?<!如何|怎么|怎样)列(?!进|入|到|在|上|(?:清单|待办)(?:[上中和与跟能]|里(?!的|面|还|有)))|念|报|打开)(?:看|一?下|一遍|出来?)?' + _S + r'{0,6}(?:我的|今天的|明天的|现在的)?' + _LISTS
    + r'|(?:有|设|定|加|记)(?:了|过)?(?:哪些|哪几个|什么|几个|几条|多少)' + _S + r'{0,4}' + _LISTS
    + r'|' + _LISTS + r'(?:里|上)?(?:还|都|现在|一共|总共|目前){0,3}(?:有|剩)(?:哪些|什么|啥|几|多少)(?!区别|不同|差别|用|意思|意义|好处|关系|讲究)'
    + r'|(?:还|都)?(?:剩|差|欠)(?:下|着|了)?(?:哪|几|多少)(?:些|件|项|条|个)?(?:事|任务)(?:儿|情)?(?=$|[，,。！!?？\s了啊呢呀])|(?:还|都)?(?:剩|有|差|欠)(?:下|着|了)?(?:哪些|哪几|什么|啥|几件|几项|多少)' + _S + r'{0,6}(?:没做|没完成|没弄|没干|没办|没搞|没写|要做|要干|要办|得做|该做)'
    + r'|(?:哪些|什么|啥|哪几件)' + _S + r'{0,4}(?:还没|没)(?:做|完成|弄|干|办|搞)'
    + r'|(?:要|该|得|没)(?:做|办|干|完成)的(?:事情?|活儿?)?(?:还|都|一共|总共)*(?:有|剩)(?:哪些|哪几件|什么|啥|几件|多少)(?=\s*$|[，,。！!?？了啊呢呀])'
    + r'|(?:今天|明天|后天|今晚|明晚|(?:这|本|下)个?(?:周末?|星期|礼拜)|周[一二三四五六日末])(?:我)?(?:还)?有(?:什么|啥|哪些)(?:安排|日程|(?:事|活儿?)?(?:要做|要办|要干|得做|得办))(?!不|好)'
    + r'|我(?:今天|明天|后天|今晚|明晚)(?:都|还)?有(?:什么|啥|哪些)(?:安排|日程)(?!不|好)'
    + r'|(?:记|设|定|加|放)(?:下来?|上|好|进去|住)?了(?:吗|没|么|嘛)')
# 「看牙加进清单」, 「看展提醒我」: what is to be seen is the matter, the list is where it goes.
_LOOK_AT_RE = re.compile(r'(?P<verb>看|查|列|念|报|打开)(?P<once>看|一?下|一遍|出来?)?(?P<gap>.*?)(?:我的|今天的|明天的|现在的)?(?P<list>' + _LISTS + r')')
_PUTTING_RE = re.compile(r'(?:加|添|写|记|放|存|列|补|塞|录|填|排|设|定|建|划|删|归|挪|并)(?!的|了|过|好的|着)|从|往')
_ALTERED_RE = re.compile(r'删|划|勾|取消|去掉|改|推迟|关|加|添|记|写|设|定')
_ABOUT_HER_RE = re.compile(r'(?:^|[，。！？,\s])\s*(?:那)?(?:你|您)(?!看|帮|说|告诉|给|列|查|念|记|设|定|加|放|刚|有没有)')

_REFUSE_RE = re.compile(r'不要|不用|别|不行|算了|先不|取消|等等|等一下|不对|不必|没事')
_YES_RE = re.compile(r'^\s*(?:那就?)?(?:要|好|行|可以|嗯|对|成|ok|麻烦|需要|放|记|加)', re.I)
_ASKED_RE = re.compile(r'几点|什么时候|哪[天一条个]|什么事|做什么|提醒|叫你|喊你|催你|多久|清单|上午|下午|早上|晚上|闹钟|记下|日期|内容')
_QUESTION_RE = re.compile(r'[?？]|(?:吗|呢|么|没有)\s*$')


# 「五点就把我吵醒」 is what the noise did.
_WOKEN_RE = re.compile(r'(?:就|才|又|都|被)(?:把|给)?我?(?:吵|闹|弄)醒')


def _calls(text):
    if re.search(r'记得' + _CALL + _S + r'{0,8}那[次回天时]', text) or _NAMING_RE.search(text) or _BY_OTHERS_RE.search(text) or _PAST_RE.search(text) or _WHY_RE.search(text):
        return False
    if _WAKE_RE.search(text) and not _WOKEN_RE.search(text) and not re.search(_OTHERS + r'(?:的)?' + _S + r'{0,8}(?:弄|吵|闹|拽|拉|拖|薅|哄)', text):
        return True
    if _FETCH_RE.search(text) or _REMEMBER_CALL_RE.search(text) and not re.search(r'什么|(?<!好)(?<!行)(?<!以)吗', text):
        return True
    for match in _CALL_RE.finditer(text):
        before, after = text[max(0, match.start() - 18):match.start()], text[match.end():match.end() + 8]
        if _when(re.split(r'[。！？!?\n]', before)[-1]) or _when(after):
            return True
    if any(_tells_that_day(text, m) for m in [*re.finditer(_CALL + r'(?:一声|一下)', text), *_TELL_TO_DO_RE.finditer(text)]):
        return True
    for match in _TELL_RE.finditer(text):
        before = re.split(r'[。！？!?\n]', text[max(0, match.start() - 14):match.start()])[-1]
        if has_time(before) or '到点' in before or _tells_that_day(text, match):
            return True
    return False


# 「周末不用闹钟，一觉睡到十点」, 「我妈比闹钟还准，六点半掀我被子」: a bell and an hour, and nothing asked.
_BELL_TOLD_RE = re.compile(r'(?:不用|不靠|没有?|没了|比|跟|和|像)' + _S + r'{0,3}' + _BELL + r'|' + _BELL + r'(?:定|设|调|订)(?:早|晚|错)了|' + _BELL + r'是|' + _OTHERS + r'家?的' + _BELL
                           + r'|(?<!能)(?<!要)(?<!想)睡到|(?:睡|吵|闹|惊|自己|就|才|(?<!别)早|先)醒|(?<!早)醒了|才' + _S + r'{0,3}(?:起|到|发现)')

# 「我妈六点给我打电话，比我闹钟还早」: a bell only held up for comparison is none of his to set.
_LIKE_BELL_RE = re.compile(r'比[^，,。！？!?\n早晚]{0,4}' + _BELL + r'|(?:像|跟|和)个?' + _BELL + r'(?=一样|似的)')


def _bell(text):
    if _TIMER_RE.search(text) and not _BELL_TALK_RE.search(text):
        return True
    rest = _BELL_STORY_RE.sub('', text)
    if rest != text and has_time(rest) and re.search(r'(?:设|定|订|调|来)(?:一?个|成|到|在)', rest):
        return True        # 「我刚把闹钟关了，重新设一个八点的」
    told, text = _BELL_TOLD_RE.search(rest), _LIKE_BELL_RE.sub('', rest)
    if not re.search(_BELL, text) or _BELL_TALK_RE.search(text) or _HER_HABIT_RE.search(text):
        return False
    return bool(_BELL_SET_RE.search(text) or has_time(text) and not told)


# 「帮我记一下」 and nothing else: she is to ask what. 「记一下这个公式怎么推」 is another matter.
_NOTE_ALONE_RE = re.compile(r'(?:那|嗯|对了|来|麻烦|请|有[件个]事儿?|[，,\s])*(?:你)?(?:(?:帮|替|给)我|我(?:想|要))?(?:先|再|都)?记(?:一?下来?|上|一笔|一条|(?:一?[个件]|点儿?)(?:事情?儿?|东西))(?:吧|呗|啊|哈|好吗|好不好|可以吗|行吗|行不行|谢谢|[，,。！!？?～~\s])*')


def note_it(text):
    """「行，就按你说的，记下来吧」: one clause only tells her to write down what was just said."""
    return not re.search(r'[?？]', str(text or '')) and any(_NOTE_ALONE_RE.fullmatch(c.strip()) for c in clauses(text))


def clauses(text):
    return [c for c in re.split(r'[，,。！!；;：:\n]', str(text or '')) if c.strip()]


def memo_asked(text):
    """「加个待办：查一下怎么腌萝卜」: a note on her pad is asked for, not talked about."""
    if not _MEMO_RE.search(text):
        return False
    return any(_MEMO_RE.search(c) and (_PAD_ASKED_RE.fullmatch(c) or _PAD_FOR_ME_RE.search(c))
               or _ONE_MORE_RE.fullmatch(c) and not re.search(_PAD, c) for c in clauses(text))


def _note(text, memo=True):
    if _NOTE_ALONE_RE.fullmatch(text.strip()):
        return True
    if _FORGET_RE.search(text) or (
            _FEAR_RE.search(text) and _when(RECUR_RE.sub('', text)) and not _LONG_AGO_RE.search(text)):
        return True
    if ((_MISS_RE.search(text) or _RECALL_ME_RE.search(text)) and _when(text) and not _LONG_AGO_RE.search(text)) or (
            memo and (_MEMO_RE.search(text) and not _HER_HABIT_RE.search(text) and not re.search(r'怎么|如何', text) or memo_asked(text))):
        return True
    if _WATCH_RE.search(text) and (_when(text) or _TIMED_THING_RE.search(text)) or _NOTE_FOR_ME_RE.search(text) and _DO_RE.search(text):
        return True
    match = _NOTE_RE.search(text)
    if not match or _NOTE_LIKING_RE.search(text):
        return False
    return bool(_DO_RE.search(text[match.end():match.end() + 20]) or _when(text))


def _reminds(text):
    if _REMIND_TALK_RE.search(text) or _WHY_RE.search(text):
        return False
    if _REMIND_SET_RE.search(text):
        return True
    if _BY_OTHERS_RE.search(text) or _PAST_RE.search(text):
        return False
    match = _REMIND_ME_RE.search(text)
    if match:
        return _when(text) or not _KNOWLEDGE_RE.search(text)
    return '提醒' in text and _when(text)


# 「清单给我看看」「提醒念给我听听」: the list named first, the look after it. The clause has to
# end with the look (or with a question about the list): 「清单看一下就能背下来的人真厉害」 is no request.
_LOOK_V = r'(?:看|瞧|瞅|瞄|扫|翻|念|读|报|说|查|数|过|捋|对|列|核对|检查|复述)'
_LOOK_SHORT = (r'(?:' + _LOOK_V + r'(?:一?[下眼遍]儿?|一' + _LOOK_V + r')|(?P<v>看|瞧|瞅|瞄|扫|翻|念|读|报|说|查|数|捋|对)(?P=v)'
               r'|(?:念|读|报|说|列|拿|调|翻|找|拉|搬|打开|点开)(?:出来|过来|来)|(?:打开|点开)(?:一?下)?(?=(?:给|让)?我(?:看|瞧|听))|(?:念|读|报|说|列|拿|发)给我|(?:给|让|帮|替)我(?:看|瞧|念|读|报|列|查)|核对|检查|复述|显示|展示)')
_LIST_FIRST_RE = re.compile(
    r'(?P<before>[^，,。！!？?；;：:\n]*?)(?P<list>' + _LISTS + r')(?:[里上]面?的?)?(?:呢?[，,]\s*(?=(?:你)?(?:给|帮|替|让)我|念|报|读))?'
    r'(?:你|先|再|都|全部?|也|现在|有空|待会儿?|等会儿?|回头|顺便|麻烦|快|从头|挨个|一条条|一条一条|重新|能不能|能|可以|(?:给|让|帮|替)?我|想|要){0,5}' + _LOOK_SHORT
    + r'(?:(?:给|让)?我)?(?:看看?|听听?|瞧瞧?|(?:看|瞧|瞄|听)一?[下眼遍])?'
    r'(?:(?:还|都|现在|一共|总共|今天|明天){0,3}(?:有|剩|差)' + _S + r'{0,8}|是不是' + _S + r'{0,8}|(?=(?:再|然后|顺便|顺手)(?:把|给|帮|加|添|补|写|记|删|划|勾|定|设|改)))?'
    r'(?:就[行好]|吧|呗|啊|呀|嘛|呢|哈|好吗|好不好|行吗|行不行|可以吗|成吗|谢谢|吗|么)?\s*(?=$|[，,。！!？?；;~～\s]|再|然后|顺便|顺手)')
# What may stand before the list: his own list, and the small words of asking.
_LIST_LEAD_RE = re.compile(r'(?:\s|那|嗯|哦|喂|对了|梅梅|阮梅|先|再|来|就|你|请|麻烦|帮我|给我|替我|把|将|我想把|想把|我|我的|咱|今天|明天|后天|今晚|明晚|本周|这周|现在|目前|全部|所有|这些|手头|(?:之前|昨天|昨晚|上次|刚才?)?(?:设|定|订|建|加|记|写)[好过下]?的|的|购物|买菜|待办|任务|日程)*')
# Someone else's list, one on a picture, or one he is talking about.
_NOT_HIS_RE = re.compile(r'(?:你|您|他|她|它|们|人家|别人|老师|老板|同事)的?(?:购物|待办)?$|(?<!我)(?<![天晚周在前部有])的(?:购物|待办)?$|这[张份个]' + _S + r'{0,3}$|图|照片|屏幕|截图|文件|网页|代码')


def _list_first(text):
    for match in _LIST_FIRST_RE.finditer(text):
        before = match['before']
        if match['list'] in ('提醒', '任务'):        # 「老师提醒看一下」, 「这个任务看一下」
            if _LIST_LEAD_RE.fullmatch(before) and not re.search(r'你的|(?:^|\s)你$', before):
                return True
        elif not _NOT_HIS_RE.search(before.rstrip()) or _LIST_LEAD_RE.fullmatch(before) and '你的' not in before:
            return True
    return False


_NAMED_LIST_RE = re.compile(r'(?P<before>[^，,。！!？?；;：:\n]*?)(?P<list>' + _LISTS + r')(?P<after>[^，,。！!？?；;：:\n]{0,12})(?=$|[，,。！!？?；;：:\n])')
# Talk about lists and alarms as such; it only keeps the status line away, never the tools.
_LIST_AS_SUCH_RE = re.compile(r'^(?:式|体|栏|法|事项法|管理|看板|革命|这[种个]|是(?!啥|什么样|怎么?样|哪|不是)|[又都也没不]*一?响|按|摁|放在|软件|功能|的(?:时候|声音|人))|意思|概念|区别|怎么(?!样)|如何|为什么|人$|的人|会|就(?![行好])|挺|很|越|太|好[^吗]|多少钱|难|烦|累|心理|变化|错|坏|吵|讨厌|英文|完成|说明书|老板|同事|谢|觉得|以前|昨|上周')


def names_list(text, strict=False):
    """A clause that starts from his own list, whatever he wants of it. She may then look at it;
    ``strict``: and it is not talk about lists as such."""
    return any(_LIST_LEAD_RE.fullmatch(m['before']) and not re.search(r'(?:你|您)的?$', m['before'])
               and not re.match(r'我(?!的)|一?下', m['after'] if m['list'] == '提醒' else '')
               and not (strict and _LIST_AS_SUCH_RE.search(m['after']))
               for m in _NAMED_LIST_RE.finditer(str(text or '')))


def _names_a_thing(text, match):
    """The 「看」 belongs to what goes on or off the list: 「把想看的电影加进清单」."""
    look = _LOOK_AT_RE.fullmatch(match.group())
    if not look or not look['gap']:
        return False
    before = re.split(r'[，,。！!？?；;\n]', text[:match.start()])[-1]
    after = re.split(r'[，,。！!？?；;\n]', text[match.end():])[0]
    if look['once'] and not re.search(r'把|将', before):
        return False                    # 「看看写进清单了没」
    if re.match(r'(?:里面?|上面?|中)?的', after) or re.search(r'什么|啥|哪|几|多少|[吗没么]$', after):
        return False                    # 「看今天加进清单的东西」
    return bool(_PUTTING_RE.search(look['gap']) or _ALTERED_RE.search(after)
                or look['list'] == '提醒' and re.match(r'(?:一?下)?(?:我|俺|咱)', after))


# 「今天什么都没做成」「没什么要做的」: nothing at all, not which. 「还剩什么都没做」 still asks.
_NOTHING_RE = re.compile(r'(?<![剩差有欠])(?:什么|啥)(?:事情?|活儿?|东西)?(?:都|也)(?=[^，,。！!？?；;\n]{0,3}[没不别])|(?<!有)没有?(?:什么|啥)')


def plain_none(text):
    """His words with 「什么都没」 and 「没什么」 made plain, so that they do not look like a question."""
    return _NOTHING_RE.sub('全', str(text or ''))


def _reads(text):
    text = plain_none(text)
    if _list_first(text):
        return True
    match = _READ_RE.search(text)
    while match and _names_a_thing(text, match):
        match = _READ_RE.search(text, match.start() + 1)
    return bool(match) and not _ABOUT_HER_RE.search(text[:match.start() + 1])


def same_topic(text, task):
    task = re.sub(r'\W+', '', str(task or ''))
    if len(task) < 2:
        return bool(task) and task in text
    # 「菜买好了」 for 「买菜」: a short item may be said in another order.
    return any(task[i:i + 2] in text for i in range(len(task) - 1)) or (len(task) <= 3 and all(c in text for c in task))


def _touches_item(text, open_tasks):
    if not open_tasks or not (_FINISH_RE.search(text) or _CHANGE_RE.search(text)):
        return False
    if re.search(r'你|您|什么|吗|[?？]', text) and not _CHANGE_RE.search(text):
        return False
    return bool(_ORDINAL_RE.search(text)) or any(same_topic(text, t.get('text')) for t in open_tasks)


def makes_thing(text):
    """A program or picture about a list or an alarm, not the thing itself."""
    return bool(_MADE_RE.search(str(text or '')))


# 「到时候是几点叫我来着？」 asks which hour is set; nothing is to be written.
_WHICH_HOUR_RE = re.compile(r'(?:几点(?:钟)?|(?:什么|啥)时候)(?:会|要|来|再)?(?:叫|喊|催|提醒)(?:醒)?我[^，,。！!；;\n]{0,6}[?？]?\s*$|(?:设|定|订)的(?:是)?几点的?' + _BELL + r'[^，,。！!；;\n]{0,3}[?？]?\s*$')


def asks_to_read(text):
    return _reads(str(text or '')) or bool(_WHICH_HOUR_RE.search(str(text or '')))


# 「昨晚没定闹钟，今天迟到了」 tells of one that was never set. If the rest asks for anything
# or looks ahead, the message is read as before.
_NEVER_SET_RE = re.compile(r'(?:忘(?:了|记了?)?|没有?)(?:给自己|再|去)?(?:设|定|订|开|调|上|加|弄)(?:好|上|了|个|一个)*(?:的)?(?:闹钟|闹铃|提醒|倒计时)')
_BACK_THEN_RE = re.compile(r'昨[天晚]|前[天晚]|上(?:个)?(?:周|星期|礼拜|月|次|回)|那[天次回]|去年|以前|小时候')
_WENT_WRONG_RE = re.compile(r'迟到|睡过|错过|误了|晚了|起晚|没赶上|没起来|泡汤|[挨被][^，。]{0,4}(?:骂|说|批|扣)')
_ASKS_MORE_RE = re.compile(r'帮|替我|给我|麻烦|补|设|定|订|调|开个|来个|来一|加|记|改|提醒|叫|喊|催|别|以后|下次|明|后天|今晚|待会|等会|[早晚]上?[^，。]{0,3}点|重新|再')


def never_set(text):
    """He only tells that no bell was set and what came of it."""
    text = str(text or '')
    rest = _NEVER_SET_RE.sub('', text)
    return rest != text and not _ASKS_MORE_RE.search(rest) and bool(_BACK_THEN_RE.search(rest) or _WENT_WRONG_RE.search(rest))


def wants_reminder(text):
    """He asked to be called or reminded, not only to have something noted."""
    text = str(text or '')
    if never_set(text):
        return False
    return _calls(text) or _bell(text) or _reminds(text) or bool(_FORGET_RE.search(text) or _MISS_RE.search(text))


def request(text, open_tasks=(), notes=True, memo=True):
    text = _FORGOT_ME_RE.sub('', _RELAYED_RE.sub('', str(text or '')))
    return _request(text, open_tasks, notes, memo)


def _request(text, open_tasks, notes, memo):
    """The message by itself asks for the list or the reminders. Without `memo`, 「写待办」 alone does not count."""
    text = str(text or '')
    if _MADE_RE.search(text) and not _when(text) or never_set(text):
        return False
    return (_calls(text) or _bell(text) or notes and _note(text, memo) or _reminds(text) or _reads(text)
            or _touches_item(text, open_tasks) or bool(_THAT_MOVED_RE.search(text)))


_WANTS_TIME_RE = re.compile(r'(?:说|告诉|给|报|定|讲)' + _S + r'{0,8}(?:几点|时间|时候|时刻|多久|多长|分钟|钟头|小时|准数|个数)')
_OFFERS_RE = re.compile(r'(?:替|帮|给)你(?:盯|看|记|设|定|留意)|(?:叫|喊|催|提醒|通知)(?:醒)?你|把它?排进')


# 「四点已经过了，要我改成明天下午四点吗？」, and he takes it.
_NEXT_DAY_RE = re.compile(r'(?:改|设|换|定|挪|放)(?:成|到|在)?' + _S + r'{0,4}(?:明天|明早|明晚)[^。！？!?\n]*[?？]')
_TAKES_IT_RE = re.compile(r'^\s*(?:那就?|就)?(?:要|好|行|可以|嗯|对|成|ok|麻烦|需要|改|设|换|是|当然|没问题|明[天早晚](?=$|[吧，。！]))', re.I)


def answers_her(text, history, is_request):
    """He answers her question about a reminder, or accepts her offer of one."""
    text = str(text or '').strip()
    earlier = [m for m in (history or []) if isinstance(m, dict)][:-1]
    if not earlier or earlier[-1].get('role') != 'assistant' or len(text) > 40:
        return False
    asked = str(earlier[-1].get('content') or '')
    # 「你说个分钟数，到点我喊你」 asks without a question mark.
    if has_time(text) and not _QUESTION_RE.search(text) and not _besides_time(text).strip('过等') and _WANTS_TIME_RE.search(asked) and _OFFERS_RE.search(asked):
        return True
    if _NEXT_DAY_RE.search(asked) and len(text) <= 12 and _TAKES_IT_RE.search(text) and not (_REFUSE_RE.search(text) or _QUESTION_RE.search(text)):
        return True
    if not (_QUESTION_RE.search(asked) and _ASKED_RE.search(asked)):
        return False
    if _REFUSE_RE.search(text) and not has_time(text):
        return False
    if _QUESTION_RE.search(text) and not has_time(text):
        return False
    # Asked only for the time, 「我还要写报告」 is not an answer but another subject.
    if not re.search(r'什么(?!时候)|内容|哪[一条个件]|啥|要不要|还是', asked) and not (
            _when(text) or _YES_RE.search(text) or re.search(_NUM + r'|早|晚|中午|随便|都|你定|一会', text)):
        return False
    before = [m for m in earlier if m.get('role') == 'user']
    if before and is_request(str(before[-1].get('content') or ''), earlier[:-1]):
        return True
    offered = re.search(r'(?:要不要|要我|需要我|我(?:来|帮你|替你|给你))' + _S + r'{0,14}(?:清单|提醒|记|闹钟|叫你|喊你)', asked)
    return bool(offered and (_YES_RE.search(text) or has_time(text)))


# --- second thoughts about something already set --------------------------------
_LEAD = r'^(?:那就?|嗯|哦|啊|唔|好|行|诶|欸|要不|不如|我看|等等|算了|不对|不行|不是|错了|说错了?|记错了?|还是|就|再|帮我|给我|把?(?:它|时间|这个|那个|刚才的?)|[，,。、\s])*'
_TAIL = r'(?:就?(?:更|比较|最|挺)?(?:好|行|可以|合适|稳妥|方便|保险|妥当|从容)(?:一?些|一?点)?了?|算了|吧|啊|呀|哦|呢|了|[，,。！!～~\s])*$'
_MOVE = r'(?:改|换|调|挪|推|拖|延|顺)(?:迟|后|早|晚)?(?:成|到|为|在|个|一下)?|往后|往前|提前|推后|延后'
_NEW_TIME_RE = re.compile(_LEAD + r'(?:(?:' + _MOVE + r')|(?:再)?(?:晚|早|多|少)(?:个|上)?)?[^，。！？!?\n]{0,10}' + _TAIL)
_MOVE_RE = re.compile(_MOVE)
_SHIFT_RE = re.compile(_LEAD + r'(?:(?:改|换|调)(?:一?下|个)?时间|时间(?:改|换|调)(?:一?下)?|(?:再)?(?:晚|早)(?:一?点儿?|一?些|一会儿?)|(?:提前|推迟|延后|往后)(?:一?点儿?|一?些|一会儿?))(?:叫我?|喊我?|提醒我?)?' + _TAIL)
_FIX_RE = re.compile(r'^(?:那|哦|啊|[，,\s])*(?:还是|不对|不是|错了|说错|记错|要不|不如|算了)')
_CALL_OFF_RE = re.compile(r'(?:不用|不要|别|不必|甭|用不着|不需要)(?:再)?(?:叫|喊|催|提醒|通知|戳)(?:醒)?(?:我)?(?:了|啦)'
                          r'|^(?:那|就|先|好|行|嗯|[，,\s])*(?:不用|不要|别|不必|甭|用不着|不需要)(?:再)?(?:响|弹)(?:了|啦)?')
# 「你别催了，我在写」 answers her nagging; the reminder stays.
_NAGGED_RE = re.compile(r'(?:别|不要|不用)(?:再)?催(?:我)?(?:了|啦)?[，,\s]*(?:我)?(?:在|正|就|这就|马上|已经|快)')
_FOR_OTHERS_RE = re.compile(_OTHERS + r'(?:那边|自己|就|也|都|今天|明天)*(?:不用|不要|别|不必|不需要)')
_DROP = r'(?:不用|不要|不必|不需要|用不着|取消|撤|删|去掉|划掉|作废|算)(?:掉)?(?:了|啦)?'
_DROP_RE = re.compile(r'^(?:那|就|还是|都|先|哦|嗯|[，,\s])*' + _DROP + _TAIL)
# 「算了不去了，这条取消吧」: whatever he says before it, the last clause takes it away.
_DROP_LAST_RE = re.compile(r'(?:那|就|还是|都|先|给我|帮我|把|刚才|\s)*(?:那个|那条|这个|这条|它|那件事|这件事)?(?:也|就|都|给我|\s)*(?:取消|撤|删|去掉|划掉|作废)(?:掉)?(?:了|啦)?' + _TAIL)
_THAT_RE = re.compile(r'^(?:把|那|哦|对了|[，,\s])*([^，。！？!?\n]{0,8}?)(?:的)?(?:那个|那条|这个|这条|那件|这件|提醒|闹钟)(?:事)?(?:提醒|闹钟)?(?:就|也|先|都|还是|给我|帮我)*'
                      r'(?:' + _DROP + r'|(?:' + _MOVE + r')[^，。！？!?\n]{0,12}?)' + _TAIL)
_STANDS_RE = re.compile(r'^(?:那|那么|所以|[，,\s])*(?:你|到点|到时候?|明[天早晚])?[^，。！？!?\n]{0,4}(?:(?:会|能)(?:真的|准时|按时|一定)?(?:记得|记住|响|叫我?|喊我?|提醒我?)|(?:要|可要|可得)?记得(?:叫|喊|提醒)我)(?:的|我)?(?:吧|吗|么|啊|呀|哦|对吧|[?？])[?？。]*$')


def _his(history):
    return [str(m.get('content') or '') for m in (history or []) if isinstance(m, dict) and m.get('role') == 'user']


def _matter(text):
    """What a reminder is about, without its time."""
    return re.sub(r'时间|到了|[该了]', '', CLOCK_RE.sub('', text))


def _besides_time(text):
    """What is left of 「还是五点再叫我吧」 without the time: nothing; of 「四点有课」: 有课."""
    for pattern in (_CALL_RE, CLOCK_RE, DURATION_RE, DAY_RE, RECUR_RE):
        text = pattern.sub('', text)
    return re.sub(r'不对|不是|错了|说错|记错|还是|要不|不如|算了|合适|稳妥|方便|保险|妥当|从容|比较|[唔嗯诶欸那就再晚早多少改换调钟半整更最挺零一二两三四五六七八九十刻分\d以之后吧啊呀哦呢了好行可以叫喊提醒我的是\W]', '', text)


_DATED = r'今[天日晚]|明[天日早晚]|大?后天|(?:这|本|下)*个?(?:周|星期|礼拜)[一二三四五六日天末]|(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[号日](?!线|楼|馆)'
_REPORTED_RE = re.compile(r'(?:' + _OTHERS + r'|朋友|同学|同事|室友|他们?|她们?|群里)' + _S + r'{0,4}(?:说|讲|通知|告诉|决定)')
_CHOICE_RE = re.compile(r'[?？]|(?:吗|呢|么|没有)\s*$|(?:' + _DATED + r')还是(?:' + _DATED + r')')


def _names_day(text):
    return bool(re.search(_DATED, text))


# 「再加一条买猫粮」「把买猫粮也加上」「还有买猫粮也写上」: one more, for the list that was just spoken of.
_ADDS = r'(?:加|记|写|添|补|列|放|存)'
_ADD_ON_RE = re.compile(
    r'(?:那|嗯|对了|麻烦你?|请|你|顺便|顺手|[，,\s])*(?:再|还有|另外|还要?)(?:(?:帮|给|替)我)?' + _ADDS + r'(?:上|下|进去)?(?:一?[个条项件样]|[两几][个条项件样])[，,：:]?[^，,]{2,}'
    r'|(?!我把|我已|我刚|我都)[^，,]{1,18}?(?:也|都|一起|一并|顺便|顺手)(?:(?:帮|给|替)我)?' + _ADDS + r'(?:上去?|进去|进来|下来?|一下|着|(?:到|进|在)[^，,]{0,6})'
    r'|(?:对了|[，,\s])*(?:还有|另外)(?:一?[个条项件])?[：:]?(?:要|得|去)?(?:买|交|取|寄|缴|洗|订|还(?!有|是|没|要))(?![不舍])[^，,]{1,}'
    r'|(?:哦?对|[，,\s])*(?:还得|还要)(?:去)?(?:买|交|取|寄|缴|订)(?!不)[^，,]{1,}|[^，,]{1,14}?也(?:要|得)(?:买|交|取|寄|缴|订|办)|[^，,]{1,14}?也(?:算上|别漏了?|别落下)')
_ADD_TAG_RE = re.compile(r'(?:[，,]?(?:好吗|好不好|行吗|行不行|可以吗|可不可以|成吗|谢谢你?|吧|呗|哈|啊|哦|呀))+[?？。！!~\s]*$')
# Something being written or cooked takes additions as well.
_ADD_ELSEWHERE_RE = re.compile(r'[?？]|什么|怎么|哪|多少|为什么|就更|会不会|是不是|注释|代码|函数|段|句|标题|例子|备注栏|文章|作文|论文|[盐糖醋油水冰](?=也|$)|了$')


def adds_on(text):
    """He wants one more thing put down, without naming the list."""
    text = _ADD_TAG_RE.sub('', str(text or '').strip()).strip('。！!~ ')
    if re.match(r'你?(?:能不能|可不可以|能否)', text):
        text = _POLITE_RE.sub('', text).rstrip('?？')
    return len(text) <= 40 and not _ADD_ELSEWHERE_RE.search(text) and bool(
        _ADD_ON_RE.fullmatch(text) or any(_ADD_ON_RE.fullmatch(c) for c in clauses(text)))


def second_thought(text, history, pending=(), near=False):
    """'change', 'cancel', 'check', 'add' or '': about a reminder set a moment ago.

    ``near``: the round before this one was about the list, however it was worded.
    """
    text = str(text or '').strip()
    if len(text) > 30:
        return ''
    texts = [str(t.get('text') or '') for t in pending]
    # 「我朋友说聚会改到周六」 is news about something else, unless it is on the list.
    if _REPORTED_RE.search(text) and not any(same_topic(_matter(text), _matter(t)) for t in texts):
        return ''
    if texts and _CALL_OFF_RE.search(text) and not (_NAGGED_RE.search(text) or _FOR_OTHERS_RE.search(text)):
        return 'cancel'
    earlier = [m for m in (history or []) if isinstance(m, dict)][:-1]
    his = _his(earlier)
    just = near
    near = near or any(request(t) for t in his[-3:])
    that = _THAT_RE.match(text) if texts else None
    if that:
        topic = re.sub(r'\W', '', that.group(1))
        about = [t for t in his[-8:] if request(t)] + texts
        if near if not topic else any(all(c in t for c in topic) or same_topic(topic, t) for t in about):
            return 'change' if _MOVE_RE.search(text) else 'cancel'
    if _MOVE_RE.search(text) and _when(text) and any(same_topic(_matter(text), _matter(t)) for t in texts):
        return 'change'
    if _names_day(text) and not _CHOICE_RE.search(text) and re.search(r'还是' + _S + r'{0,3}(?:' + _DATED + r')', text) and any(same_topic(_matter(text), _matter(t)) for t in texts):
        return 'change'
    if (near or any(names_list(t) or adds_on(t) for t in his[-3:])) and adds_on(text):
        return 'add'
    if not near:
        return ''
    if texts and _names_day(text) and not _CHOICE_RE.search(text) and not re.search(r'[天日]' + _S + r'{0,2}(?:周|星期|礼拜)', text):
        firm = _MOVE_RE.search(text) or _FIX_RE.match(text)
        # 「还是周五」「周一也行，那就周一」: nothing in it but the day.
        if (firm or just and not text.endswith('了')) and not re.sub(r'[也定]', '', _besides_time(_MOVE_RE.sub('', text))):
            return 'change'
    said = clauses(text)
    if texts and len(said) > 1 and _DROP_LAST_RE.fullmatch(said[-1].strip()) and not re.search(r'[?？]', text):
        return 'cancel'
    if texts and _STANDS_RE.match(text):
        return 'check'
    if _SHIFT_RE.match(text):
        return 'change'
    if _NEW_TIME_RE.match(text) and _when(text) and (
            _MOVE_RE.search(text) or has_time(text) and not _QUESTION_RE.search(text) and not _besides_time(text)):
        # 「七点半好了」 alone counts right after the request, a correction or a move for longer.
        if _MOVE_RE.search(text) or _FIX_RE.match(text) or just or his and request(his[-1]):
            return 'change'
    asked = earlier[-1].get('role') == 'assistant' and re.search(r'[?？]\s*$', str(earlier[-1].get('content') or ''))
    return 'cancel' if texts and not asked and _DROP_RE.match(text) else ''


def admits(text):
    """She asks back, or says it is not done."""
    return bool(re.search(r'[?？]|没|未|无法|不了|不能|不清楚|不知道|哪[一条个]|几点', str(text or '')))


# --- what the tools may do with it ------------------------------------------
def said_for(text, history):
    """His words that belong to this request; her offer too once he accepts it."""
    said = [str(m.get('content') or '') for m in (history or [])[-6:] if isinstance(m, dict) and m.get('role') == 'user'][-3:]
    if not said or said[-1] != text:
        said.append(str(text or ''))
    earlier = [m for m in (history or []) if isinstance(m, dict)][:-1]
    if earlier and earlier[-1].get('role') == 'assistant' and _YES_RE.search(str(text or '')) and len(str(text)) <= 40:
        said.append(str(earlier[-1].get('content') or ''))
    return said


_FILLER_RE = re.compile(r'提醒|闹钟|一下|一声|时候|分钟|小时|以后|之后|[我你请帮给个的点钟半整过再后到在就吧啊哦呢吗好行要记得把\W\d零一二两三四五六七八九十]')


def reminder_missing(args, said):
    """What must be asked before a reminder is set, or ''."""
    if str(args.get('action') or '').strip().lower() == 'edit' and args.get('at') and not any(has_time(t) for t in said):
        return '[需要确认] 还没改。他没有说改到几点，先问他，不要替他定时间。'
    if str(args.get('action') or '').strip().lower() != 'add':
        return ''
    if not str(args.get('text') or '').strip():
        return '[需要确认] 还没设。不知道要提醒他什么，先问他。'
    if not any(has_time(t) for t in said):
        return '[需要确认] 还没设。他没有说几点，先问他，不要替他定时间。'
    left = ''.join(said)
    if '提醒' in left and not re.search(_CALL + '|' + _BELL, left):
        for pattern in (CLOCK_RE, DURATION_RE, DAY_RE, RECUR_RE, re.compile(_PART), _FILLER_RE):
            left = pattern.sub('', left)
        if not left:
            return '[需要确认] 还没设。他没有说要提醒什么事，先问他。'
    return ''


def reminder_repeat(args, said):
    """Once, unless he asked for something that comes back."""
    repeat = str(args.get('repeat') or '').strip() or 'once'
    return repeat if any(RECUR_RE.search(t) for t in said) else 'once'


# --- what she may say -------------------------------------------------------
_NEG = r'(?:没|不|别|未|无法|难以|尚|并非)'
_DONE_RE = re.compile(
    r'记(?:下来?|好|上|着)了|(?<!大概)(?<![体盖手脚腿它])记住了(?=[，,。！!~～\s]|$)|(?:替|帮|给)你记(?:着|住|下|好|上)'
    r'|(?:替|帮|给)你(?:都)?(?:设|定|弄|安排|改|取消)(?:好|掉)?了|(?:^|已经?|(?:替|帮|给)你)写下来?了'
    r'|(?:加|放|写|记|列|排|存|添|补|塞|填|录)(?:进|到|入|在)(?:了)?' + _S + r'{0,6}(?:清单|任务|待办|单子|本子|备忘录?)(?:里|中|上)?了'
    r'|(?:清单|待办|备忘录?)(?:里|中|上)(?:都|也|给你|帮你|替你)*(?:加|添|补|写|记|列|填)(?:好|上|进去)了'
    r'|(?:已经?|我|给你|帮你|替你)(?:先|都)?(?:加|放|写|记|列|存|添|补|塞|填|录)(?:进|到|入|在)' + _S + r'{0,6}(?:清单|待办|单子|备忘录?)'
    r'|(?:闹钟|闹铃|提醒|倒计时)' + _S + r'{0,8}(?:设|定|调|改|取消|删|加|开)(?:好|掉|上|到|成)?' + _S + r'{0,6}了'
    r'|(?:设|定|调|取消|删|加)(?:好了?|掉了?|上了?|了)' + _S + r'{0,8}(?:闹钟|闹铃|提醒)'
    r'|(?:我(?:来|去|就|再|会|现在|先|已经)?|(?:替|帮|给)你)(?:设|定|调|取消|删|加)' + _S + r'{0,8}(?:闹钟|闹铃|提醒)|(?:划|勾)掉了|打上?勾了|(?:这|那)(?:件|个|条)?事?(?:就)?(?:由|让|交给)?我(?:来)?记(?=[，,。！!\s]|$)')
# 「已经设好」 without 「了」, and the calendar. It may also be plain truth about
# what was set earlier, so it is held against the list, not taken as a new act.
_END = r'(?=[，,。！!；;：:、~～…\s）)]|$)'
_FOR = r'(?:都|全|先|也)?(?:(?:替|帮|给|为)你)?(?:都|全|先)?'
_BELLS = r'(?:闹钟|闹铃|提醒|倒计时)'
_SET = r'(?:设置|设定|设|定|调|建|排|开|加|添加|安排|改|取消|删除?|撤|关)'
_BOOK = r'(?:日程表?|日历|行程表?|清单|待办|单子|备忘录?)'
# No subject at all: 「已经设好，明早七点。」
_BARE_SET_RE = re.compile(r'(?:^|(?<=[，,。\s]))(?:都|全)?已经?' + _FOR + r'(?:设|定|安排|排)(?:置|定)?(?:好|上|妥)了?' + _END)
_SET_ALREADY_RE = re.compile(
    _BELLS + r'[^，,。！？!?\n]{0,10}[，,]?\s*(?:都|全)?已经?' + _FOR + _SET + r'(?:好|上|掉|成|妥)?了?' + _END
    + r'|' + _BELLS + r'[^，,。！？!?\n]{0,10}已经?(?:生效|就位|就绪|开着|排上)'
    r'|(?:^|(?<=[，,：:的个\s]))' + _BELLS + r'(?:也|都)?(?:(?:替|帮|给|为)你)?' + _SET + r'(?:好|上|掉|妥)' + _END
    + r'|已经?' + _FOR + _SET + r'(?:好|上|掉)?了?[^，,。！？!?\n]{0,10}' + _BELLS + _END
    + r'|(?:替|帮|给|为)你(?:都)?(?:设|定)(?:置|定)?(?:好|上|妥)' + _END
    + r'|已经?' + _FOR + r'(?:记(?:下来?|好|上|着)|(?:划|勾)掉)' + _END
    + r'|(?:加|放|写|记|列|排|存|添)(?:进|到|入|在)(?:了)?' + _S + r'{0,4}(?:日程表?|日历|行程表?)(?:里|中|上)?了'
    r'|(?:已经?|我|给你|帮你|替你|为你)(?:先|都)?(?:加|放|写|记|列|排|存|添)(?:进|到|入|在)' + _S + r'{0,4}(?:日程表?|日历|行程表?)'
    r'|' + _BOOK + r'(?:里|中|上)' + _S + r'{0,6}已经?' + _FOR + r'(?:加|记|添|排|放|写)(?:好|上|下|进去)了?' + _END)
# On a list turn the list needs no naming: 「买菜已经划掉。」
_LIST_STANDS_RE = re.compile(r'已经?' + _FOR + r'(?:(?:加|放|写|记|设|定|删|勾|划|改|排|调|挪|推)(?:好|进去|上|下|掉)|添加|加入|设置|设定|取消|删除|记录|安排)' + _END)
# What she suggests he say to somebody else, and code, promise nothing.
_QUOTED_RE = re.compile(r'```.*?(?:```|\Z)|“[^”]*”|「[^」]*」|『[^』]*』|"[^"\n]*"', re.S)
# Words that claim a change, right after something was set.
_CHANGED_RE = re.compile(
    r'(?:(?:改|换|调|挪|移|推迟?|提前|延后|定)(?:成|到|为|在|回)|(?:记|排|留)(?:在|到|回)|放(?:到|回)|[改回](?:回|到)|(?:变|就)?成)了?(?=' + _S + r'{0,12}(?:' + CLOCK_RE.pattern + r'|' + DURATION_RE.pattern + r'|' + DAY_RE.pattern + r'))'
    r'|只响(?:这|那)?一?[次遍]')
_JUST_TIME_RE = re.compile(r'^\s*(?:好的?|行|嗯|改了|改好了)[，,\s]*(?:那)?(?:就)?(?:' + _PART + r')?(?:' + CLOCK_RE.pattern + r')[半整钟一二三四五六七八九十刻分\d]*[。！!\s]*$')
_CALLED_OFF_RE = re.compile(r'(?:就|便)?不(?:再)?(?:叫|喊|催|提醒)(?:醒)?你?了|(?:取消|撤|删|去|划)掉?了|撤掉|已经?(?:都|全|给你|替你|帮你)?(?:取消|撤|删|去掉|划掉|作废)|把' + _S + r'{1,12}(?:取消|撤|删|去|划)掉?(?=[，,。！!\s]|$)|我(?:来|就|这就)?(?:把' + _S + r'{0,6})?(?:取消|撤|删)'
                            r'|(?:提醒|闹钟|闹铃|[那这]一?[条个])[^，,。！!？?\n]{0,4}(?:取消|撤|删|划|作废)(?:掉|了)?(?=[，,。！!\s]|$)|不(?:会)?再?响(?:了|(?=[，,。！!\s]|$))')
_UNCHANGED_RE = re.compile(r'没|未|原来|之前|先前|旧|无法|不了|不能|还是原|还在')
_LIST_DONE_RE = re.compile(r'(?:加|放|写|记|设|定|删|勾|划|改|排|取消|调|挪|推)(?:好|进去|上|下|掉|完)?了')
_WILL = r'(?:叫醒|叫|喊|催|提醒|通知)'
_WILL_RE = re.compile(
    r'(?:到点|到时候?|到(?:了)?那[天会]儿?|届时|准时|按时|' + _NUM + r'点(?:半|整|钟)?|(?:分钟|小时|钟头)(?:后|以后|之后)|今晚|明[天早晚]|每[天晚早周])' + _S + r'{0,10}' + _WILL + r'你(?!的|们)'
    r'|我(?:会|来|一定|自会|再)' + _S + r'{0,6}' + _WILL + r'你(?!的|们)|到点(?:我)?(?:再|就)?告诉你'
    r'|(?:到点|到时间|到时候?|届时)(?:了)?我?(?:会|就|再|自会)?(?:出声|吱声|开口|吭声)'
    # 「到点我会让那个每日的提醒去叫你」: the bell does it, not she.
    r'|' + _BELLS + r'(?:到点|到时候?|准时|自己|自然|自|也|都|会|就|再|去|来)+' + _WILL + r'你(?!的\w|们)'
    r'|(?:到点|到时间|到时候?|届时|准时|按时|' + _NUM + r'点(?:半|整|钟)?|(?:分钟|小时|钟头|刻钟)(?:后|以后|之后)|今晚|明[天早晚]|每[天晚早周])[^，,。！？!?\n]{0,8}(?:会|就|再|只)(?:响|提(?:醒)?你)')
# His own timer, not hers.
_HIS_BELL_RE = re.compile(r'手机|(?:你|自己)' + _S + r'{0,6}(?:定|设|调|上|开)' + _S + r'{0,10}' + _BELL)
# 「不会让你忘」 is a promise in the negative.
_KEEP_RE = re.compile(r'(?:放心|安心)[，,\s]*(?:我)?(?:忘不了|不会忘)(?!你|他|她|那)|(?:不会|绝不|不能)(?:误|耽误|错过|漏)(?:了|掉)?你' + _S + r'{0,3}(?:事|时间|点|车|考)|(?:不会|不能|绝不|怎么会|别想|不)(?:让|叫|教|许)你' + _S + r'{0,3}(?:忘|错过|误|迟到|睡过)|(?:有我|我)(?:会|来|替你|帮你|给你)?(?:盯|看|守|惦记)着' + _S + r'{0,4}(?:时间|点|忘)|(?:我|都)?(?:会)?(?:替|帮|给)你(?:盯|看|留意|惦记|想)着(?:时间|点|日子|这件事)')
# 「妈妈生日已经记下」 is about her birthday, not something she did.
_THEIR_DAY_RE = re.compile(_OTHERS + r'的?(?:生日|寿辰|复诊|体检|检查|航班|火车|车票|机票|手术|药|事)')
_NOT_ME_RE = re.compile(r'(?:' + _OTHERS + r'|身体|阳光|作者|仪器|传感器)' + _S + r'{0,6}$')
# 「你可以自己设」 leaves it to him, however many small words stand between.
_HIS_JOB_RE = re.compile(r'(?:要不要|(?<![帮替给为])你(?:先|自己|得|可以|最好|不妨|也|就|再|去|把|刚|说|该|应该|若|要|来|睡前|现在){0,4})$')
# 「搬家那天我会提醒你」 is still ahead.
_THEN_RE = re.compile(r'那时|当时|那年|(?<!到)那天(?!我(?:会|再))|曾|从前|小时候')
# Still waiting for him: she asks for what is missing, or 「你给个准数，我就…」.
_NEEDS_RE = re.compile(r'几点|什么时候|哪[天条个]|什么事|多久|想要|要不要')
_TELL_HER_RE = re.compile(r'说(?:个|一个|清|定|一声)|告诉我|给我?(?:个|一个)|点个头')
_IF_RE = re.compile(r'只要|如果|要是|假如|你若|若是|^\s*若')
_SENTENCE_RE = re.compile(r'[^。！？!?\n]+[。！？!?]?')


# A time given for what is set: 「20:20 响一次」.
_STATED_RE = re.compile(r'响|提醒|叫你|喊你|闹钟|[那这]一?条')


def claims(text, listed=False, changing=False, stated=False, names=()):
    """(kind, words) for each sentence that says something was noted, changed, or will ring.

    ``listed``: on a list turn 「定了」「改好了」 alone already means the list.
    ``changing``: the list was touched a moment ago, so 「改成七点半」 means that.
    ``stated``: also the times she merely gives, for a check against the list.
    ``names``: what is on the list; a reply that speaks of it is about the list.
    """
    text = _QUOTED_RE.sub('「」', str(text or ''))
    sentences = _SENTENCE_RE.findall(text)
    about = listed or stated and bool(re.search(r'提醒|闹钟|清单|[那这]一?条', text) or any(_named(text, n) for n in names))
    # 「几点？说了我就到点叫你」 is an offer that still waits for him.
    waiting = any(_TELL_HER_RE.search(s) or _NEEDS_RE.search(s) and _QUESTION_RE.search(s.rstrip('。！!')) for s in sentences)
    for i, sentence in enumerate(sentences):
        if _QUESTION_RE.search(sentence) or _THEN_RE.search(sentence) or re.match(r'\s*(?:若|如果|要是|假如)[^，,]*$', sentence):
            continue
        # A condition covers its own sentence, an offer the one after it too.
        if_he = bool(_IF_RE.search(sentence) or _TELL_HER_RE.search(sentence))
        offer = waiting or if_he or i > 0 and bool(_IF_RE.search(sentences[i - 1]))
        found = _claim(sentence, listed, changing, if_he, offer, about)
        if found:
            yield found
        elif stated and changing and not offer:
            for clause in re.split(r'[，,；;]|[：:](?!\d)', sentence):
                if _STATED_RE.search(clause) and (moments(clause) or _names_day(clause)) and not re.search(_NEG + r'|原|刚才|先前|之前|' + _OTHERS + r'(?!响)', clause):
                    yield 'changed', clause


def _claim(sentence, listed, changing, if_he, offer, about=False):
    if changing and not if_he:
        if _JUST_TIME_RE.match(sentence):
            return 'changed', sentence
        about = about or listed or re.search(r'你|提醒|闹钟|响|叫|[那这]条|清单', sentence) or (
            CLOCK_RE.search(sentence) and not re.search(_OTHERS + r'[^，]{0,3}不', sentence))
        for kind, pattern in (('changed', _CHANGED_RE), ('off', _CALLED_OFF_RE)) if about else ():
            for match in pattern.finditer(sentence):
                clause = re.split(r'[，,；;：:]', sentence[:match.end()])[-1] + re.split(r'[，,；;：:]', sentence[match.end():])[0]
                head = re.split(r'[，,；;：:]', sentence[:match.start()])[-1]
                if not (_UNCHANGED_RE.search(clause) or re.search(r'不(?:必|用|要|想)?$', head) or _HIS_JOB_RE.search(head)):
                    return kind, sentence if match.group(0).startswith('只响') else _bare(head) + sentence[match.start():]
    if _KEEP_RE.search(sentence) and not offer:
        return 'ring', sentence
    timed = CLOCK_RE.search(sentence) or DURATION_RE.search(sentence) or _names_day(sentence)
    for kind, pattern in (('done', _DONE_RE), ('done', _LIST_DONE_RE if listed else None), ('stands', _SET_ALREADY_RE),
                          ('stands', _LIST_STANDS_RE if listed else None), ('stands', _BARE_SET_RE if timed else None), ('ring', _WILL_RE)):
        for match in pattern.finditer(sentence) if pattern else ():
            clause = re.split(r'[，,；;：:]', sentence[:match.end()])[-1]
            head = re.split(r'[，,；;：:]', sentence[:match.start()])[-1]
            if re.search(_NEG, clause) or _HIS_JOB_RE.search(head) or _NOT_ME_RE.search(_THEIR_DAY_RE.sub('', head)):
                continue
            if kind == 'ring' and match.group(0).endswith('响') and _HIS_BELL_RE.search(sentence):
                continue
            if kind == 'ring' and (offer or re.search(r'要不要|' + _OTHERS + _S + r'{0,4}' + _WILL, clause)):
                continue
            return kind, sentence
    return None


# A chat turn where he spoke of a day or an hour: any of her words that put
# something into, or find it in, the list or the reminders are held against them.
_THINGS = r'(?:提醒|闹钟|闹铃|倒计时|日程表?|日历|行程表?|清单|待办|备忘录?)'
_PUT = r'(?:设|定|调|建|挂|排|加|添|增|补|记|写|列|录|放|存|更新|安排|多)'
_THERE = r'(?:' + _PUT + r'|就位|就绪|待命|生效|开着|开始|启动|有|在)'
_NOT_THAT = r'(?!得|满|够|旧|坏|响|过期|很|太)'
_PUT_THERE_RE = re.compile(
    _THINGS + _S + r'{0,10}' + _PUT + _NOT_THAT + r'[^，,。！？!?\n]{0,4}了'
    r'|' + _THINGS + _S + r'{0,14}已经?[^，,。！？!?\n]{0,4}' + _THERE + _NOT_THAT
    + r'|已经?[^。！？!?\n]{0,4}' + _THERE + _NOT_THAT + _S + r'{0,12}' + _THINGS
    + r'|' + _THINGS + r'[^，,。！？!?\n]{0,6}(?:(?:定|设|调|挂|排)(?:在|到|上|妥|好)|待命)'
    r'|(?:^|[，,。\s]|这[^，,。]{0,4}|事)我(?:都|会|已经?|这边|给你|替你|帮你)*记(?:下|住|着|好)')
# 「到时候我告诉你」「都安排上了」: neither names the list, both say it is taken care of.
_TAKEN_CARE_RE = re.compile(
    r'(?:到时候?|届时|到那天|那天|当天|提前|前一[天晚]|头一?天)' + _S + r'{0,8}(?:(?:告诉|叫醒?|喊|催|提醒|通知|知会)你|(?:跟|和|给)你(?:说|讲|提))'
    r'|(?:^|(?<=[，,。\s]))(?:我|都|全|也|已经?|(?:给|替|帮)你)*(?:安排|设|定|排|弄)(?:好|上|妥|下)[了啦]?(?:的|哦|呢|哈|呀)?(?=\W|$|你?(?:不用|不必|不会|别|放心|安心|尽管|只管))')
# 「加好了」 to 「再加一条买猫粮」.
_ADDED_RE = re.compile(r'(?:^|(?<=[，,。！!：:\s]))[^，,。！？!?\n没不]{0,8}?' + _ADDS + r'(?:好|上去?|进去|下来?|进|妥|完)?了(?!吗|没|么)')
# A question or a condition is about the whole sentence, somebody named covers what comes after,
# and the rest only the part it stands in: 「都安排上了，别担心」 is no 「not」.
_WAITS_RE = re.compile(r'[?？]|要不要|如果|要是|的话')
_SOMEBODY_RE = re.compile(r'[他她]')
_NOT_HERS_RE = re.compile(_NEG + r'|手机|你(?:的|自己|已)|自己|响过|(?:说|讲)(?:的|过)|这句|喜欢|味道|样子')


# 「培养皿弄好了没」「你明天忙吗」: 「弄好了」 is then the answer to it, unless he asks her to see to something.
_ASKS_HER_RE = re.compile(r'[?？]|[吗么没]\s*$|[吗没](?=[，,。！!\s])|没有\s*$|什么|怎么|几点|哪|(.)[不没]\1')
_SEE_TO_IT_RE = re.compile(r'[帮替给叫喊催]我|告诉我|通知我|跟我(?:说|讲)|提醒|闹钟|清单|待办|记|忘|靠你|交给你|拜托|麻烦|上[点个]?心|操心|留神|留意|盯着|(?:行|成|好|可以)[吗么]|行不行|好不好|能不能|可不可以|能否')


def puts_there(text, said='', more=False):
    """Sentences of hers that place something in the list or the reminders, however worded.

    ``more``: the list was added to a moment ago, so 「加好了」 alone means it.
    """
    said = str(said or '')
    if (more or adds_on(said)) and _ADDED_RE.search(str(text or '')) and not _WAITS_RE.search(str(text or '')):
        return [str(text)]
    asked = _ASKS_HER_RE.search(said) and not _SEE_TO_IT_RE.search(said)
    return [s for s in _SENTENCE_RE.findall(_QUOTED_RE.sub('「」', str(text or '')))
            if not _WAITS_RE.search(s) and any(_is_hers(s, m) for p in ((_PUT_THERE_RE,) if asked else (_PUT_THERE_RE, _TAKEN_CARE_RE))
                                               for m in p.finditer(s))]


# 「放清单里了」「都在清单里了」「清单里有了」: she names the list as the place and says something is there.
# Of his own list: 「试剂清单」 is another one.
_PLACE = r'(?:(?:你|咱们?)的?)?(?:购物|采购|任务|待办)?(?:清单|待办|备忘录?|(?:提醒|日程|(?<![菜账名床被])单子)(?=[里上中]))(?:里[头面边]?|上|中)?'
_LAID = r'(?:加|添|补|写|记|列|录|填|排|放|存|归|塞|丢|搁|挂|收|并|进|上|入)(?:好|进|到|在|入|上|去)*(?:了)?(?:同一?[张份个])?'
_IS_THERE_RE = re.compile(
    _LAID + _PLACE + r'(?:去)?[了啦]'
    r'|(?:都|全|也|已经?|[给帮替]你|一[起并块]|顺[手便])[^，,。！？!?\n]{0,4}(?:' + _LAID + r'|在)' + _PLACE + _END
    + r'|在' + _PLACE + r'(?:[了啦]|' + _END + r')'
    r'|' + _PLACE + r'(?:也|都|已经?|就)*(?:有[^，,。！？!?\n]{0,6}[了啦]|(?:有|在)(?:它|这|那)?' + _END + r'|(?:多|更新|添|加|补|记|写|列|排)' + _NOT_THAT + r'[^，,。！？!?\n]{0,8}[了啦])')
_NOT_THERE_RE = re.compile(_NEG + r'|手机|(?<![给帮替为])你(?:已经?|自己|刚才|之前|昨天|把|先|也|再)|(?:可以|想|最好|应该|要|得|不妨|建议|能)(?:先|也|都|再)?$|有点|有些乱')


def in_the_list(text):
    """Clauses of hers that say something is in his list, whatever she calls it."""
    out = []
    for sentence in _SENTENCE_RE.findall(_QUOTED_RE.sub('「」', str(text or ''))):
        if _WAITS_RE.search(sentence) or _THEN_RE.search(sentence):
            continue
        for match in _IS_THERE_RE.finditer(sentence):
            head = re.split(r'[，,；;：:]', sentence[:match.start()])[-1]
            if not (_SOMEBODY_RE.search(sentence[:match.end()]) or _NOT_THERE_RE.search(head) or re.search(_NEG, match.group())):
                out.append(sentence)
                break
    return out


def is_in(sentences, said, items):
    """What she says is there is there. 「在清单里」 without a name speaks of what he just named."""
    for sentence in sentences:
        if not any(_named(sentence, x[0]) for x in items) and not any(_named(str(said or ''), x[0]) for x in items):
            return False
    return True


# What she says is on the list is taken thing by thing. Everything in the clause that is not one of
# these words is a thing, and each thing must be there: a new way to say 「on the list」 needs no new rule,
# and a word that is missing here costs one line of fact, not an empty promise.
_AT_LIST_RE = re.compile(r'(?<![\u4e00-\u9fff])(?:(?:你|咱们?|我)的?|(?:都|也|还|就|先|已经?|[给帮替]你|一[起并块]|顺[手便]|全|好好|正|早就?|[^\W\d]{1,4}(?:也|都|还|已经?|就))*(?:在|' + _LAID + r'|躺|待|留|搁))?(?:在|进|到)?(?:你的?|咱们?的?)?(?:清单|待办|备忘录?|单子)(?:里[头面边]?|上[头面边]?|中)(?!的)')
_AND_RE = re.compile(r'[、和跟与及]|还有|以及|顺[便路带]|[之以]外|除了|另外|再(?=[买去取寄拿交])|[，,；;：:。！!]')
_ALL_RE = re.compile(r'都|全|[两俩三四五六七八九几2-9]\s*(?:样|件|条|个|项|桩|笔)|一[起并块]')
_NOT_A_THING_RE = re.compile(r'(?:你?[没别]忘|已经?|设置|创建|新建|建立|成功|[给帮替为]您|清单|待办|备忘录?|提醒|闹钟|日程|单子|事情?|别忘了?|忘不了|不会忘|忘了?|放心|安心|惦记|操心|担心|着急|急|时候|到时候?|现在|刚才|刚刚?|今天|一[起并块行条件笔个样]|顺[手便]|[给帮替为]你|写着|记着|记得|好好|[两俩三四五六七八九几十\d]+\s*(?:样|件|条|个|项|桩|笔)'
                        r'|东西|什么|慢慢|去吧|忙吧|没事|没问题|好的|不用|不必|不|别|[我你您它这那的地得了着过啦呢吧啊哦呀哈嗯好行都全也还就先再又早正在有是里上中头面边下进到入去来把将要会能可以说看留躺待搁挂存归塞丢收并加添补写记列录登填排放设定弄办安妥完成])+')


def _things(text):
    """What is left of her words besides those that only say it is noted."""
    text = _bare(str(text or ''))
    return [c for part in _AND_RE.split(text) for c in _NOT_A_THING_RE.split(part) if c and re.search(r'[\u4e00-\u9fffA-Za-z]', c)]


def at_list(text):
    """Clauses that say what stands on his list, however put: 「清单里替你留了一行」「清单上写着呢」."""
    out = []
    for sentence in _SENTENCE_RE.findall(_QUOTED_RE.sub('「」', str(text or ''))):
        if _WAITS_RE.search(sentence) or _QUESTION_RE.search(sentence) or _THEN_RE.search(sentence):
            continue
        for clause in re.split(r'[，,；;：:]', sentence):
            match = _AT_LIST_RE.search(clause)
            # 「清单里有还书，也有剪头发」
            also = out and out[-1] in sentence and re.match(r'\s*(?:也|还)有', clause)
            if (match or also) and not (_NOT_THERE_RE.search(clause) or _SOMEBODY_RE.search(clause)):
                out.append(clause)
    return out


# 「已记下还书和寄信」: what was noted comes after the word.
_NOTED_RE = re.compile(r'(?:^|(?<=[，,。！!\s]))(?:好的?|嗯)?(?:已经?|都|也|先|[给帮替]你|我)+记(?:下来?|上|好|住)了?(?=[^\W了来的过])')


def says_noted(text):
    return [s for s in _SENTENCE_RE.findall(_QUOTED_RE.sub('「」', str(text or '')))
            if _NOTED_RE.search(s) and not (_WAITS_RE.search(s) or _QUESTION_RE.search(s) or _THEN_RE.search(s))]


def all_of_his(text, said, items):
    """He names several things and only some are there: 「两样都给你留着了」 is not so, whatever the verb."""
    his = [p for p in _AND_RE.split(str(said or '')) if _things(p)]
    there = [any(_named(p, x[0]) for x in items) for p in his]
    if _QUESTION_RE.search(str(said or '')) or all(there) or not any(there):
        return True
    return not any(_ALL_RE.search(c) and re.search(r'(?:了|记着呢?|留着呢?)\s*$', c) and not re.search(_NEG + r'|你(?:自己|先|都|已)|太|[好够累忙]了$', re.sub(_FOR + r'(?:记|设|安排|弄|加|写|列|排)(?:好|妥)了', '了', c))
                   for s in _SENTENCE_RE.findall(_QUOTED_RE.sub('「」', str(text or ''))) if not _WAITS_RE.search(s) for c in re.split(r'[，,；;：:。！!]', s) if c)


def all_there(words, said, items):
    """Each thing she says is noted is there: of 「还书和寄信都记下了」 with only one of them, no.

    With no thing named, 「都」 and 「两样」 speak of everything he just named, a bare 「在清单里」 of any of it.
    """
    def there(part):
        return any(_named(part, x[0]) or part in x[0] for x in items)
    for clause in re.split(r'[，,；;。！!]', str(words or '')):
        if not re.search(_PUT + '|' + _PLACE + r'|^\s*(?:也|还)有', clause) or re.search(_NEG, clause) or _SOMEBODY_RE.search(clause):
            continue
        parts = [p for p in _AND_RE.split(clause) if _things(p)]
        if parts:
            if not all(there(p) or any(there(c) for c in _things(p)) for p in parts):
                return False
        elif _ALL_RE.search(clause):
            his = [p for p in _AND_RE.split(str(said or '')) if _things(p)]
            # None of them there: he spoke of something else, 「有你真好」, and is_in and holds decide.
            # 「还书和寄信你都记着吗」 asks of each of them.
            if (not _QUESTION_RE.search(str(said)) or re.search(r'记[着了下住得]|清单|待办', str(said))) and any(there(p) for p in his) and not all(there(p) for p in his):
                return False
    return True


def stands_whole(text, said, items):
    """All he names is on the list already, and all she says is there is there."""
    his = [p for p in _AND_RE.split(str(said or '')) if _things(p)]
    hers = at_list(text) + in_the_list(text)
    return bool(his and hers) and all(any(_named(p, x[0]) for x in items) for p in his) and all(all_there(w, said, items) for w in hers)


# 「列上了。」 and no more, to something he said: only a list is 「列上」. 「添上了」 may be tea in his cup.
_BARE_PUT_RE = re.compile(r'\s*(?:(?:好|嗯|行|可以)(?:的|了)?[，,。\s]*)?(?:(?:也|都|一[起并块]|顺[手便]|[给帮替]你)*)'
                          r'(?:(?P<verb>列|排|录|登|添|补|加)(?:好|上去?|进去)了|已经?(?:[给帮替]你)*(?:登记|列入|排进去?|列进去?|录入)了?|[两三四五六七八九几](?:样|件|条|项|桩)(?:也|都|[给帮替]你)*(?:列|排|录|登|添|补|加)(?:好|上去?|进去)了)(?:' + _END + r')')
_AT_HAND_RE = re.compile(r'(?<![发药香墨])水(?![费电果管彩表])|[茶饭汤粥酒菜糖盐醋油酱火柴碗杯勺壶锅衣被毯花炭墨香]|味|淡|咸|冷|渴|饿')


def bare_put(text, said):
    """Her answer opens with 「列上了」 and he asked nothing: it can only mean his list."""
    match = _BARE_PUT_RE.match(str(text or ''))
    return bool(match) and not re.search(r'[?？吗呢]\s*$', str(said or '')) and not (
        (match.group('verb') or '列') in '添补加' and _AT_HAND_RE.search(str(said or '')))


# 「你昨天写日记了吗」「你给花浇水了吗」.
_YOU_DID_RE = re.compile(r'(?:^|[，,。！!？?\s]|梅)你(?!' + _S + r'{0,3}(?:帮|替|给)我)' + _S + r'{0,8}?(?P<verb>[^\W加记设定列添补存排改删划取叫催提的了过])' + _S + r'{0,8}?(?:[了过]|过' + _S + r'{1,8})(?:吗|没有?|么)?\s*[?？]?\s*$')


def her_own_doing(said):
    """He asks whether she did something of her own; 「写了，记下了那场雨」 is then about that."""
    said = str(said or '')
    asked = re.search(r'吗|没|么|[?？]', said)
    return bool(asked and _YOU_DID_RE.search(said)) and not _SEE_TO_IT_RE.search(re.sub(r'日记|记录|笔记|周记|手记', '', said))


def asks_her(said):
    """A question to her that asks nothing of her."""
    said = re.sub(r'日记|记录|笔记|周记|手记|记者', '', str(said or ''))
    return bool(_ASKS_HER_RE.search(said)) and not _SEE_TO_IT_RE.search(said)


def _is_hers(sentence, match):
    before = sentence[:match.end()]
    part = re.split(r'[，,；;：:]', sentence[:match.start()])[-1] + match.group()
    # 「没」 after the words still undoes them only at once: 「设好了没有」.
    return not (_SOMEBODY_RE.search(before) or _NOT_HERS_RE.search(part) or re.match(r'没', sentence[match.end():]))


def promises(text, listed=False, changing=False):
    """Her reply says something was noted, changed, or will ring."""
    return next(claims(text, listed, changing), None) is not None


# --- is it so? --------------------------------------------------------------
_DIGIT = {c: i for i, c in enumerate('零一二三四五六七八九')}
_DIGIT.update({'〇': 0, '两': 2})
_MOMENT_RE = re.compile(r'(\d{1,2})\s*[:：]\s*(\d{2})|(' + _NUM + r')\s*点(?:钟|整)?(半|[一三]刻|' + _NUM + r'(?=分|[^点小个\d]|$))?')


def _number(word):
    if word.isdigit():
        return int(word)
    if '十' in word:
        tens, ones = word.split('十', 1)
        return (_DIGIT.get(tens, 1) if tens else 1) * 10 + (_DIGIT.get(ones, 0) if ones else 0)
    return _DIGIT.get(word[-1], 0)


def moments(text):
    """The clock times in it, as minutes on a twelve-hour dial."""
    out = []
    for match in _MOMENT_RE.finditer(str(text or '')):
        if match.group(1):
            hour, minute = int(match.group(1)), int(match.group(2))
        else:
            rest = match.group(4) or ''
            hour = _number(match.group(3))
            minute = {'半': 30, '一刻': 15, '三刻': 45}.get(rest) if rest in ('半', '一刻', '三刻') else _number(rest) if rest else 0
        out.append((hour % 12) * 60 + minute)
    return out


_HALF_RE = re.compile(r'([今明]早|早上|早晨|清晨|清早|上午|凌晨)|([今明每]晚|晚上|傍晚|下午)')


def halves_hold(text, items):
    """「明晚七点」 is not the seven o'clock in the morning that is set."""
    for clause in re.split(r'[，,；;。！？!?\n]', str(text or '')):
        said, found = moments(clause), _MOMENT_RE.search(clause)
        marks = list(_HALF_RE.finditer(clause[:found.start()])) if found else []
        if not marks or said[0] < 60:       # twelve o'clock belongs to either half
            continue
        hours = [int(x[1][-5:-3]) for x in items if x[1] and said[0] in moments(x[1][-5:])]
        if hours and not any((h >= 12) == bool(marks[-1].group(2)) for h in hours):
            return False
    return True


EVERY_DAY, WORKDAYS = frozenset(range(1, 8)), frozenset(range(1, 6))
_WEEK = r'(?:周|星期|礼拜)'
_NO_RHYTHM_RE = re.compile(r'[?？]|没(?!错)|不[是用必止只要会]|并非|除了|除外|如果|要是|的话|还是')
_SPAN_RE = re.compile(_WEEK + r'([一二三四五六日天])(?:到|至|[-~—])' + _WEEK + r'?([一二三四五六日天])')
_ON_DAYS_RE = re.compile(r'(?:每(?:个|逢|到)?|逢)' + _WEEK + r'([一二三四五六日天](?![次回个遍趟条点])(?:[、和跟与及]?' + _WEEK + r'?[一二三四五六日天](?![次回个遍趟条点十]))*)')
_DAILY_RE = re.compile(r'每一?个?(?:天|日|晚|早|清晨|上午|中午|下午|傍晚|夜)|天天|日日|夜夜|(?:以后|往后|今后)[^，。]{0,8}都[^，。]{0,6}(?:叫|喊|响|提醒|点)')
_X = r'(?:一次|一回|一遍|[这那]一?[次天回]|[今明]\s*[天早晚]|后天)'
_ONCE_RE = re.compile(r'(?:只|仅)[^，。]{0,6}' + _X + r'|就(?:响|叫你?|管)?' + _X + r'|单次|一次性')


def _weekday(char):
    return '一二三四五六日'.index(char.replace('天', '日')) + 1


def rhythms(text):
    """How often, as the words have it: sets of weekdays, 'once', 'week' (which day is not said), 'odd' (monthly, every other day)."""
    out = set()
    for clause in re.split(r'[，,；;：:。！!\n]', str(text or '')):
        if _NO_RHYTHM_RE.search(clause):
            continue
        span, on = _SPAN_RE.search(clause), _ON_DAYS_RE.search(clause)
        if re.search(r'每隔|隔[天日周]|每个?(?:月|年|季)', clause):
            out.add('odd')
        elif span and _weekday(span.group(1)) < _weekday(span.group(2)):
            out.add(frozenset(range(_weekday(span.group(1)), _weekday(span.group(2)) + 1)))
        elif '工作日' in clause:
            out.add(WORKDAYS)
        elif re.search(r'每个?' + _WEEK + '末', clause):
            out.add(frozenset((6, 7)))
        elif on:
            out.add(frozenset(_weekday(c) for c in re.sub(_WEEK + r'|[、和跟与及]', '', on.group(1))))
        elif re.search(r'每个?' + _WEEK, clause):
            out.add('week')
        elif _DAILY_RE.search(clause):
            out.add(EVERY_DAY)
        elif _ONCE_RE.search(clause):
            out.add('once')
    return out


def _bare(text):
    for pattern in (CLOCK_RE, DURATION_RE, DAY_RE, RECUR_RE, re.compile(r'提醒|时间到了|清单|该|了')):
        text = pattern.sub(' ', text)
    return text


def _named(words, name):
    """These words speak of this item; 「时间到了，可以…」 is no name."""
    name = re.sub(r'时间到了?|可以|起来|今天|明天|记得|[该了的去要]|\d+|\W', '', _bare(name))
    return len(name) > 1 and same_topic(words, name)


def _later(text):
    """「半小时后」 in minutes, or None."""
    match = re.search(r'(半|' + _NUM + r')\s*个?(半)?\s*(分钟|刻钟|小时|钟头)(?:后|以后|之后)', text)
    if not match:
        return None
    count = 0.5 if match.group(1) == '半' else _number(match.group(1))
    return (count + (0.5 if match.group(2) else 0)) * {'分钟': 1, '刻钟': 15}.get(match.group(3), 60)


def _on_day(clause, day, now):
    """Every day named in the clause can be this date."""
    today, gap = now.date(), (day - now.date()).days
    if re.search(r'今[天日]', clause) and gap or re.search(r'今晚', clause) and gap not in (0, 1):
        return False
    if re.search(r'明[天日早晚]', clause) and gap != 1 and not (now.hour < 5 and gap == 0):
        return False
    if '后天' in clause and gap != (3 if '大后天' in clause else 2):
        return False
    match = re.search(r'(?:(\d{1,2})\s*月\s*)?(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[号日](?!线|楼|馆)', clause)
    if match and (_number(match.group(2)) != day.day or match.group(1) and int(match.group(1)) != day.month):
        return False
    match = re.search(r'(下)?个?(?:周|星期|礼拜)([一二三四五六日天末])', clause)
    if match:
        if day.weekday() not in ((5, 6) if match.group(2) == '末' else ('一二三四五六日'.index(match.group(2).replace('天', '日')),)):
            return False
        if match.group(1) and day <= today:
            return False
    return True


_AFTER_TOMORROW_RE = re.compile(r'(?<!以)大?后天')           # not 「以后天天」
# 「记一下周五还书」 is this Friday; 「记下周五还书」 may be either.
_WEEKDAY_RE = re.compile(r'(?:(?<=[记醒])(下)|((?:(?<!一)下)*))(?:一?个)?(?:周|星期|礼拜)([一二三四五六日天末])')
_DATE_RE = re.compile(r'(?:(\d{1,2}|[一二三四五六七八九十]{1,2})\s*月\s*)?(?<!\d)(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[号日](?!线|楼|馆|内|后|前|子)')
# Counted from the day he names, repeated, or a span: which date he means is not settled by the word.
_LOOSE_DAY_RE = re.compile(RECUR_RE.pattern + r'|提前|前一|[头前后][一两几]?天(?!气)|推迟|推后|延后|顺延|[早晚][一两几]\s*[天日周]|(?<![加记写添列])上(?:一?个)?(?:周|星期|礼拜)|[一二三四五六日天]\s*(?:到|至|[-~—])|之?前|以后|之后|月')


def dates_said(clause, now):
    """The dates the days named in this clause stand for, soonest first; [] when they do not settle one."""
    clause = str(clause or '')
    loose = _LOOSE_DAY_RE.search(_AFTER_TOMORROW_RE.sub('', _DATE_RE.sub('', clause)))
    if loose:
        return []
    today, gaps = now.date(), set()
    if re.search(r'今[天日晚]', clause):
        gaps.add(0)
    if re.search(r'明[天日早晚]', clause):
        gaps |= {0, 1} if now.hour < 5 else {1}
    if _AFTER_TOMORROW_RE.search(clause):
        gaps.add(3 if '大后天' in clause else 2)
    for either, weeks, day in _WEEKDAY_RE.findall(clause):
        for index in (5, 6) if day == '末' else ('一二三四五六日'.index(day.replace('天', '日')),):
            gap = index - today.weekday()
            gaps |= {gap + 7 * len(weeks)} if weeks else {0, 7} if gap == 0 else {gap % 7}
            if either:
                gaps.add(gap + 7)
    found = {today + datetime.timedelta(days=g) for g in gaps}
    for month, day in _DATE_RE.findall(clause):
        for ahead in range(366):
            date = today + datetime.timedelta(days=ahead)
            if date.day == _number(day) and (not month or date.month == _number(month)):
                found.add(date)
                break
    if re.search(r'十二点|12\s*[点:：]|零点|0点|半夜|凌晨|夜里', clause):      # 「今晚十二点」 is the next date
        found |= {d + datetime.timedelta(days=1) for d in found}
    return sorted(found)


# Only where the day opens the request is it surely the day for doing it: 「记一下周五还书」, 「今晚八点提醒我…」.
# After anything else it may belong to the thing: 「买周日聚餐的菜」, 「下午三点提醒我抢明天的票」, 「去3号门」.
_LEAD_RE = re.compile(r'(?:[\s，,：:、]|那|嗯|好的?|对了|麻烦你?|请|你|我|再|还有?|另外|顺便|要(?!是)|(?:帮|给|替)我|别(?:让我)?忘了?|记得'
                      r'|(?:往|在|把)?清单(?:里|上)?|(?:加|记|写|添|列)(?:上|下(?!个?(?:周|星期|礼拜))|进去?|着|一下)?|一[条个项件]|提醒我?一?下?|(?:叫|喊|催)我)*')
_DAY_TOKEN = r'(?:今[天日晚]|明[天日早晚]|大?后天|(?:这|本|下)*(?:一?个)?(?:周|星期|礼拜)[一二三四五六日天末]|(?:(?:\d{1,2}|[一二三四五六七八九十]{1,2})\s*月\s*)?(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[号日])'
_OPENS_RE = re.compile(_DAY_TOKEN + r'(?:[\s（(）)]*' + _DAY_TOKEN + r')*')
_BARE_NUMBER_RE = re.compile(r'(?<![月\d一二三四五六七八九十])\s*(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[号日]\Z')
# 「明天的考试」 is on that day; 「明天的课件」 is not.
_EVENT_RE = re.compile(r'的[^，,。的]{0,6}(?:考试|笔试|面试|会|会议|课|讲座|比赛|演出|答辩|手术|约会)(?=$|[，,。]|(?:帮|给|替)我|记|别忘|提醒)')
_MOVED_RE = re.compile(r'(?:改|挪|推迟?|换|调|延后?|放|移|提前|顺延)(?:到|成|至|在)')


def day_of_doing(clause, now, moving=False):
    """The dates of the day he set for doing it, or [] where the words do not make that sure."""
    clause = str(clause or '')
    if moving:                              # 「原来说周五还书，挪到下周一」: the day it moves to
        spots = list(_MOVED_RE.finditer(clause))
        if not spots:
            return []
        start = spots[-1].end()
    else:
        start = _LEAD_RE.match(clause).end()    # 「加上周一…」 is no 上周一
        if _LOOSE_DAY_RE.search(_AFTER_TOMORROW_RE.sub('', _DATE_RE.sub('', clause[start:]))):
            return []
    day = _OPENS_RE.match(clause, start)
    if not day:
        return []
    # 「明天下午两点提醒我订周末的位子」: after 提醒我 comes the thing.
    rest = re.split(r'(?:提醒|叫|喊)我', clause[day.end():])[0]
    number = _BARE_NUMBER_RE.search(day.group())
    if not moving and re.search(r'今[天日晚]|明[天日早晚]|后天|(?:周|星期|礼拜)[一二三四五六日天末]', rest):
        return []                           # two days in one breath: 「周五还书周日看牙医」
    if number and re.match(r'\s*(?:线|楼|馆|门|窗|台|桌|房|床|机|柜|院|厅|库|店|出口|电池|样|实验|螺丝|字)', rest):
        return []
    if number and _number(number.group(1)) < 20 and not moving and not re.match(
            r'\s*(?:$|的|要|得|去|有|我|开会|早|晚|上午|中午|下午|[\d一二两三四五六七八九十]+\s*[点:：])', rest):
        return []
    if not moving and rest.startswith('的') and not _EVENT_RE.match(rest):
        return []
    # 「记下周五」 may be either week: that 下 has to be seen.
    head = clause[max(0, start - 2):start] if not moving else ''
    hour = re.match(r'[^，,。]{0,4}?(?:十二点|12\s*[点:：]|零点|0点|半夜|凌晨|夜里)', rest)
    return dates_said(head[-1:] * (head[-1:] in '记醒') + day.group() + (hour.group() if hour else ''), now)


def _days_hold(words, items, now):
    """None when no day is named, else whether the days are those of the items meant."""
    seen = None
    for i, clause in enumerate(re.split(r'[，,；;：:。]', words)):
        if not _names_day(clause) or i and re.search(_NEG + r'|原|刚才|先前|之前|从前', clause):
            continue
        named = [x for x in items if _named(clause, x[0])]
        if i and not named:
            continue
        pool = named or [x for x in items if _named(words, x[0])] or items
        seen = True
        if not any(len(x) < 3 or x[2] is None or any(_on_day(clause, datetime.date.fromisoformat(d), now) for d in x[2]) for x in pool):
            return False
    return seen


def _on_that_day(words, items, now):
    """「已经设好，后天七点」 names nothing: something at that time must be on that day."""
    for clause in re.split(r'[，,；;：。]', words):
        said = moments(clause)
        if said and _names_day(clause):
            pool = [x for x in items if said[0] in moments(x[1])]
            return any(x[2] is None or any(_on_day(clause, datetime.date.fromisoformat(d), now) for d in x[2]) for x in pool)
    return True


_OFF_RE = re.compile(r'(?:取消|删|撤|划|勾|去)(?:除|掉)?了?' + _END)


def settle(found, items, changing, now):
    """Say what each claim is about once the list is known.

    「还书已经记在清单里了」 speaks of what is there, not of a new act;
    「起床的提醒已取消」 is false while that one is still there.
    """
    out = []
    for kind, words in found:
        if kind == 'done' and re.search(r'已经?', words) and any(_named(words, x[0]) for x in items):
            kind = 'stands'
        if kind == 'stands' and _OFF_RE.search(words):
            named = [x for x in items if _named(words, x[0])]
            said = moments(words)
            same = named or [x for x in items if not said or said[0] in moments(x[1])]
            if same and (named or _days_hold(words, same, now) is not False):
                kind = 'untrue'
            elif changing:
                continue
        out.append((kind, words))
    return out


def holds(found, items, looked=False, now=None):
    """Every claim is what the list really says now.

    ``items``: (text, 'HH:MM' or '', dates) of what is open and what will ring;
    no dates (None) for what comes back every day or week.
    ``looked``: she read the list this round.
    """
    now = now or datetime.datetime.now()
    times = [t for x in items for t in moments(x[1])] + [t for x in items for t in moments(x[0])]
    rings = any(x[1] for x in items)
    for kind, words in found:
        said, later, days = moments(words), _later(words), _days_hold(words, items, now)
        if kind == 'untrue':
            return False
        if kind == 'off':
            if items and (rings or not re.search(r'响|提醒|闹钟', words)):
                return False
        elif kind == 'done':
            if not (looked and any(same_topic(_bare(words), _bare(x[0]).strip()) for x in items)):
                return False
        elif days is False:
            return False
        elif kind == 'stands' and not said and later is None and not days:
            if not any(_named(words, x[0]) for x in items):
                return False
        elif kind == 'stands' and days is None and not _on_that_day(words, items, now):
            return False
        elif later is not None:
            due = (now.hour * 60 + now.minute + later) % 720
            if not any(min((due - t) % 720, (t - due) % 720) <= 3 for x in items for t in moments(x[1])):
                return False
        elif said:
            # 「三点开会，四点接孩子，到点都叫你」: each hour she names.
            if said[0] not in times or kind == 'ring' and _ALL_RE.search(words) and any(t not in times for t in said):
                return False
        elif kind == 'ring':
            if not (rings and (looked or days)):
                return False
        elif not days:
            return False
    return True

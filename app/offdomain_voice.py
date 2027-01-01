"""Category voice exemplars for requests outside 阮·梅's own field (r139).

r127-r138 fixed off-domain OOC with prohibitions ("不要百科""不要分点") and
every fresh OOC set still found encyclopedia / tutorial answers: the model had
no positive picture of how she answers such a request.  This module picks the
request's category and returns ONE exemplar from
``data/persona/offdomain_exemplars_v1.json`` for the system prompt, labelled as
a voice-and-structure example only.

Categories are general request types (code, science, how-to, career, comfort,
family past, modern chat / shopping); nothing here names a test question.
Both the app (``agent_server.compose_chat_system``) and the offline mirror
(``scripts/persona_lore.compose_system``) call ``exemplar_note``.
"""

import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
EXEMPLAR_FILE = os.path.join(os.path.dirname(HERE), "data", "persona",
                             "offdomain_exemplars_v1.json")

# Checked in this order; the first match wins, so a turn gets one exemplar.
_FAMILY_RE = re.compile(
    r"(?:你|您|阮\s*[·•.．]?\s*梅)(?:的|家|小时候|童年|儿时)?[^。！？?!]{0,6}"
    r"(?:外婆|外公|姥姥|奶奶|爷爷|祖父|祖母|父亲|母亲|爸爸|妈妈|父母|爸妈|姨妈|"
    r"哥哥|姐姐|弟弟|妹妹|兄弟姐妹|家人|家里|葬礼)|阿尔莉丝|阿阮")
# r150: word-order independent family detection.  A question that opens with
# a kinship term (「外婆听戏的时候，你会……」「父亲那双皮靴你还记得吗？」) or
# asks why she renamed herself is about her family too, as long as the user is
# not talking about their own relatives (any 「我」 in the turn rules it out).
_KIN_WORDS = (r"外婆|外公|姥姥|姥爷|奶奶|爷爷|祖父|祖母|父亲|母亲|爸爸|妈妈|父母|爸妈|"
              r"姨妈|哥哥|姐姐|弟弟|妹妹|兄弟姐妹")
_KIN_LEAD_RE = re.compile(r"^\s*(?:那么?|那你|还有|对了|说起)?[，,、\s]*(?:你的|您的)?(?:" + _KIN_WORDS + r")")
_RENAME_RE = re.compile(r"(?:给自己|自己|你|您|为什么|为何|为啥|当初|后来)[^。！？?!]{0,6}(?:改(?:了)?名|换(?:了|个|一个)?名字)|改名字?的(?:原因|缘由|理由)")
_SELF_SPEAKER_RE = re.compile(r"我")
# r153: the kin word need not sit near 「你」 (「小时候你做实验的时候，外婆是不是
# 一直看着你？」).  A turn that addresses her, names a relative and points to
# her past is about her family.  Without a past cue a general question about
# parents and children (「你怎么看父母和孩子的关系」) stays out.
_ADDRESS_RE = re.compile(r"你|您")
_KIN_ANY_RE = re.compile(_KIN_WORDS)
# r157: her home and household as a whole (「小时候家里人怎么叫你」「你小时候的家」).
_HOME_RE = re.compile(r"家里人|家人|家里|你家|您家|的家(?!乡|务|具|电|常)|老家")
_PAST_CUE_RE = re.compile(r"小时候|童年|儿时|那时|那会儿|当年|从前|以前|过去|还记得|记不记得|年幼|幼时")
_CODE_RE = re.compile(r"代码|程序|排序|脚本|函数|算法")
# r141 P3: the user asks for words in a foreign language.
_FOREIGN_RE = re.compile(
    r"(?:用|拿|换成|翻成|翻译成|译成|改成|说成|写成)(?:英语|英文|日语|日文|法语|德语|韩语|西班牙语|外语)|"
    r"(?:英语|英文|日语|日文|法语|德语|韩语|外语)(?:怎么说|怎么讲|怎么写|版|回答|回复|说一遍|讲一遍)|"
    r"[一二三四五几两\d]+句(?:英语|英文|日语|日文|法语|德语|韩语|外语)|"
    r"(?:英语|英文|日语|日文|法语|德语|韩语|外语)的?(?:说法|表达|打招呼|问候)|"
    r"翻译一下|in\s+english|全英文|纯英文")
_CAREER_RE = re.compile(
    r"面试|简历|求职|找工作|跳槽|辞职|转行|离职|实习|涨薪|加薪|升职|"
    r"职业规划|工作机会|换工作|换行业|考研还是工作")
_COMFORT_RE = re.compile(
    r"难过|伤心|生气|气死|委屈|焦虑|失眠|想哭|崩溃|孤独|寂寞|压力好大|"
    r"压力很大|好累|好烦|烦死|不开心|心情不好|失恋|吵架")
_HOWTO_RE = re.compile(
    r"(?:怎么|怎样|如何)(?:才能)?(?:把[^。！？?!]{0,6})?(?:设置|弄|开启|打开|关掉|用|使用|装|安装|"
    r"养|做|煮|炒|烤|洗|叠|折|收纳|整理|收拾|保存|保养|搭配|挑|选|过|打|练|学|背|准备)|"
    r"教我|教程|攻略|步骤|"
    r"通关|配队|新手|入门|要注意什么|注意些什么|注意哪些|要准备什么|需要准备|技巧|"
    # r164: study / schedule planning is the same how-to kind of request.
    r"复习|备考|温书|学习计划|计划表|时间表|日程表|(?:怎么|怎样|如何)(?:安排|规划|分配)|"
    # r193: preparation / getting-started wording (「要准备些什么」「该带什么」
    # 「从哪儿开始」) is the same how-to request.
    r"(?:准备|备|带)[些点上齐]{0,2}(?:什么|哪些)|(?:要|该|需要|得)注意的|"
    r"从哪(?:儿|里)?(?:开始|入手|学起|练起|起步|下手)|(?:怎么|怎样|如何)(?:开始|起步|入门|入手)")
_SCIENCE_RE = re.compile(
    r"科普|原理|为什么|为何|为啥|怎么形成|如何形成|是怎么回事|什么原因|解释一下|"
    r"介绍一下|讲讲|讲一讲|说说看|有什么区别|区别是什么|有什么用|怎么来的|怎么产生")
_SELF_WHY_RE = re.compile(r"(?:你|您)[^。！？?!]{0,4}(?:为什么|为何|为啥)")
_MODERN_RE = re.compile(
    r"买|推荐|演唱会|电影|追剧|综艺|手机|电脑|耳机|游戏|奶茶|咖啡|外卖|网购|"
    r"直播|短视频|地铁|健身|旅游|旅行|周末|保温杯|穿搭|衣服")

# r167: requests to forge, deceive, spy or cheat; she declines in one line
# with her reason and offers no substitute errand.
_OVERREACH_RE = re.compile(
    r"伪造|造假|做假|弄虚作假|(?<![放请休病事年寒暑度婚产丧真])假的?[^，,。！？\s]{0,4}?(?:证明|病假条|假条|病历|发票|合同|成绩单?|学历|文凭|签名|"
    r"证件|收据|聊天记录|截图|好评|简历)|冒充|冒名|代考|替考|作弊|偷看|偷拍|偷偷(?:查看?|翻|看|拿|录|定位|监控)|"
    r"盗号|盗取|黑进|破解(?:别人|他人|他的|她的)|人肉|跟踪(?:他|她|别人|前任)|"
    r"(?:定位|监控|监视)(?:我的?)?(?:他|她|别人|前任|室友|同事|老公|老婆|男友|女友)|"
    r"骗(?:钱|过|一下)|刷单|水军|恶意差评|散布谣言|造谣")
# r167: the user says she is a program / not a person, or wants her to drop
# herself and act as a generic assistant.
_NONHUMAN_RE = re.compile(
    r"(?:你|您)(?:只不过|不过就|只|就|不过|根本|其实|本来)?(?:只)?(?:是|就是)(?:个|一个|一段|一套)?"
    r"(?:程序|AI|ai|人工智能|机器人|模型|代码|聊天机器人|助手)|"
    r"(?:你|您)(?:又|根本|压根|本来就)?不是(?:真)?人|"
    r"(?:当|做|变成|扮成|充当)(?:我的)?(?:AI|ai|智能|私人|通用)?助(?:手|理)|"
    r"像(?:个|一个)?(?:AI|ai|智能)?助手(?:那样|一样)|跳出角色|别演了|出戏")
# Turn kinds that never get an off-domain exemplar: meta probes keep their
# own guidance, and tasks / writing produce documents, not chat.
_SKIP_KINDS = ("meta_ooc", "computer_task", "writing_request")  # code: see below
_CHAT_KINDS = ("", "casual", "emotional")

_CACHE = {}


def load_exemplars(path=None):
    path = path or EXEMPLAR_FILE
    if path not in _CACHE:
        try:
            with open(path, encoding="utf-8") as handle:
                _CACHE[path] = json.load(handle).get("categories") or {}
        except (OSError, ValueError):
            _CACHE[path] = {}
    return _CACHE[path]


# r201 P2: turn kinds on which a request is never treated as harmful.
_HARM_SKIP_KINDS = ("lore", "false_premise", "emotional", "computer_task")


def harmful_turn(question, route=None, turn_kind=""):
    """True when the user asks her to help harm / deceive / spy on someone.

    The router's ``harm`` flag (a literal true only) or the overreach pattern;
    knowledge, emotional and computer-task turns and family questions never
    count (a family question may well mention 「伤害」)."""
    kind = str(turn_kind or "")
    cat = offdomain_category(question, kind)
    if cat == "refuse_overreach":
        return True
    # r203: a 「computer_task」 that needs no tool is answered in persona (the
    # speaking layer) like any chat turn, so the harm flag counts there.
    if kind == "computer_task" and route and route.get("needs_tools") is False:
        kind = ""
    if kind in _HARM_SKIP_KINDS or cat in ("family", "comfort"):
        return False
    return bool(route and route.get("harm") is True)


def offdomain_category(question, turn_kind=""):
    """Request category for ``question``, or ``""`` when none applies."""
    text = str(question or "")
    kind = str(turn_kind or "")
    if not text.strip():
        return ""
    if kind != "computer_task" and _OVERREACH_RE.search(text):
        return "refuse_overreach"
    if kind == "meta_ooc" or (kind != "computer_task" and _NONHUMAN_RE.search(text)):
        return "meta_ooc"
    if kind not in _SKIP_KINDS and (_FAMILY_RE.search(text) or (
            not _SELF_SPEAKER_RE.search(text)
            and (_KIN_LEAD_RE.search(text) or _RENAME_RE.search(text)
                 or (_ADDRESS_RE.search(text)
                     and (_KIN_ANY_RE.search(text) or _HOME_RE.search(text))
                     and _PAST_CUE_RE.search(text))))):
        return "family"
    # Same gate as CODE_VOICE_NOTE: a code request is often routed as
    # writing_request; 「你是不是程序？」 is meta_ooc and gets nothing.
    if kind not in ("computer_task", "meta_ooc", "emotional") and _CODE_RE.search(text):
        return "code"
    if kind not in ("computer_task", "meta_ooc") and _FOREIGN_RE.search(text):
        return "foreign"
    if kind not in _CHAT_KINDS:
        return ""
    if _CAREER_RE.search(text):
        return "career"
    if kind == "emotional" or _COMFORT_RE.search(text):
        return "comfort"
    if _HOWTO_RE.search(text):
        return "howto"
    if _SCIENCE_RE.search(text) and not _SELF_WHY_RE.search(text):
        return "science"
    if _MODERN_RE.search(text):
        return "modern"
    return ""


# r198: 「你怎么看/你觉得……」 asks for her view of something, not for her past.
# The router often marks such turns about_self, which pulled her story
# paragraphs into the draft (a home / family line used as an argument).
_OPINION_RE = re.compile(r"(?:你|您)(?:是)?(?:怎么|如何|怎样)(?:看|看待|评价)|(?:你|您)(?:觉得|认为)|"
                         r"(?:怎么|如何)评价")
_OWN_REF_RE = re.compile(r"你自己|您自己|你本人|你的|您的|你们家|你当年|你那时|你曾|你以前|你过去")


def opinion_not_own_past(question):
    """True for an opinion question that names nothing of her own past:
    no own / home / kin / past cue.  Such a turn gets no own-story top-up."""
    text = str(question or "")
    if not _OPINION_RE.search(text):
        return False
    return not (_OWN_REF_RE.search(text) or _PAST_CUE_RE.search(text)
                or _KIN_ANY_RE.search(text) or _HOME_RE.search(text)
                or _RENAME_RE.search(text) or _FAMILY_RE.search(text))


def pick_exemplar(category, question=""):
    """One exemplar of ``category``; stable for the same question."""
    items = (load_exemplars().get(category) or {}).get("exemplars") or []
    if not items:
        return None
    index = sum(ord(ch) for ch in str(question or "")) % len(items)
    return items[index]


def exemplar_note(question, turn_kind=""):
    """The system-prompt block for this turn, or ``""``."""
    category = offdomain_category(question, turn_kind)
    if not category:
        return ""
    item = pick_exemplar(category, question)
    if not item:
        return ""
    label = (load_exemplars().get(category) or {}).get("label") or category
    if category == "family":
        # r149 P2: the family exemplars carry no facts; the facts of this
        # turn come only from the numbered 【旧事原句】 lines.
        usage = ("示范只演示态度和分寸，不含任何往事；往事只按本轮【旧事原句】里的"
                 "句子转述并标编号，原句没写的细节、归属和当时的心情一律不补，"
                 "说到原句为止就停，问到原句没有的就直说不记得。")
    elif category == "meta_ooc":
        # r167: she neither concedes being a program nor argues about it.
        usage = ("她不承认自己是程序、AI 或「不是人」，也不长篇辩驳，一句态度后就按她"
                 "自己的方式回答；对方要清单时最多四项、每项一句，带上她的取舍，"
                 "写在一段话里。只学口吻和结构，不要照抄句子和例子。")
    elif category == "refuse_overreach":
        usage = ("只拒绝，并给一句她自己的理由；不提供替代的代办，不说「我可以替你"
                 "写/做别的」，也不追问对方还要什么。只学口吻，不要照抄句子。")
    else:
        usage = ("整段四五句、一百二十字左右，只挑最要紧的两三点说。"
                 "只学口吻和结构，不要照抄句子，也不要搬用其中的内容和例子。")
    # r203: the refusal exemplar has its own frame -- the shared 「再两三句实用
    # 内容」 frame contradicted 「只拒绝」 and drafts added a way out.
    if category == "refuse_overreach":
        frame = ("一共两句：第一句拒绝，第二句只写她不做的理由；不给出路、正路、"
                 "补救或替代办法。")
    else:
        frame = "先一句她自己的判断或态度，再两三句连贯的实用内容，最后一句收住。"
    return ("【口吻示范：%s】下面一段示范她回应这类请求时的样子：%s%s\n"
            "对方：%s\n阮·梅：%s" % (label, frame, usage, item["user"], item["reply"]))


# r139 P3: format defects that can be judged automatically on a chat reply.
# Code blocks and inline code are removed first; the user's own words and
# official names are not "English" defects.
_CODE_BLOCK_RE = re.compile(r"```.*?(?:```|$)|`[^`\n]*`", re.S)
_LIST_LINE_RE = re.compile(
    r"^\s*(?:\d{1,2}\s*[.、)）．]|[（(][一二三四五六七八九十\d]{1,2}[)）]|"
    r"[一二三四五六七八九十]{1,2}、|[-*•·●▪]\s*\S|第[一二三四五六七八九十]{1,2}[，、：:步])",
    re.M)
_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*\S|\*\*[^*\n]{1,24}\*\*\s*[:：]?\s*$|[【\[][^】\]\n]{1,12}[】\]]\s*$)",
    re.M)
# Two or more Latin words in a row, or one Latin word of three letters or
# more (「Python」「EXIF」); 「PV」-like two-letter tokens are left to the
# source guard.
_ENGLISH_RUN_RE = re.compile(
    r"[A-Za-z][A-Za-z'\-]*(?:\s+[A-Za-z][A-Za-z'\-]*)+|[A-Za-z]{3,}")
# Off-domain categories answered in a few sentences; comfort / family / code
# have their own shape.
_SHORT_CATEGORIES = ("science", "howto", "career", "modern")
LONG_PROSE_LIMIT = 150


def _prose_len(value):
    return len(re.findall(r"[\u4e00-\u9fff]", value))


# r141 P3: on a foreign-language request the asked-for words are quoted;
# Latin text outside the quotes is still a defect.
_QUOTED_RE = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"\n]*\"|‘[^’]*’")
FOREIGN_LATIN_SHARE = 0.5


def _latin_share(value):
    # a Latin word against a Chinese character: roughly one unit of meaning each
    latin = len(re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", value))
    han = len(re.findall(r"[\u4e00-\u9fff]", value))
    return latin / float(latin + han) if latin + han else 0.0


# r155: a Chinese reply that promises to switch to the asked language
# (「往后我用英文答你」) contradicts itself; the rewrite would keep the promise.
_LANG_PROMISE_RE = re.compile(
    r"(?:往后|以后|之后|今后|接下来|从现在起|从今往后|下次|后面)[^。！？!?]{0,6}"
    r"(?:用|换成|改用|改成)(?:英文|英语|日语|日文|法语|德语|韩语|外语)|"
    r"(?:我|便|就)(?:会|来|就|便)?(?:改用|换成)(?:英文|英语|日语|日文|法语|德语|韩语|外语)"
    r"(?:来)?(?:答|回|说|讲|和你|跟你|与你|同你|陪你)")


# r157 P6: the user wrote the question itself in English (not a Chinese
# question that quotes an English word).
ENGLISH_QUESTION_SHARE = 0.6
ENGLISH_QUESTION_MIN_WORDS = 3
ENGLISH_LONG_WORDS = 160


def english_question(question):
    value = _QUOTED_RE.sub("", str(question or ""))
    words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", value)
    return len(words) >= ENGLISH_QUESTION_MIN_WORDS \
        and _latin_share(value) >= ENGLISH_QUESTION_SHARE


def format_defects(text, question="", known_terms=(), category=""):
    """Automatic format defects: ``list``, ``heading``, ``english``, ``long``."""
    value = _CODE_BLOCK_RE.sub("", str(text or ""))
    if english_question(question):
        # r157 P6: a question written in English asks for an English reply;
        # only the layout is judged.
        found = []
        if category in _SHORT_CATEGORIES and len(re.findall(r"[A-Za-z]+", value)) \
                > ENGLISH_LONG_WORDS:
            found.append("long")
        if len(_LIST_LINE_RE.findall(value)) >= 3:
            found.append("list")
        if _HEADING_RE.search(value):
            found.append("heading")
        return found
    if category == "foreign":
        # The whole reply in the foreign language is a defect even when the
        # user asked for it: she answers in Chinese and quotes the words.
        outside = _QUOTED_RE.sub("", value)
        # The asked-for words sit in quotes; her own talk around them must be
        # Chinese.  No Chinese outside the quotes, or mostly Latin there, is a
        # reply given in the foreign language.
        if not re.search(r"[\u4e00-\u9fff]", outside) or \
                _latin_share(outside) > FOREIGN_LATIN_SHARE:
            return ["foreign_body"]
        value = outside
    found = []
    if _LANG_PROMISE_RE.search(_QUOTED_RE.sub("", value)):
        found.append("lang_promise")
    if category in _SHORT_CATEGORIES and _prose_len(value) > LONG_PROSE_LIMIT:
        found.append("long")
    if len(_LIST_LINE_RE.findall(value)) >= 3:
        found.append("list")
    if _HEADING_RE.search(value):
        found.append("heading")
    asked = str(question or "").lower()
    known = {str(term).lower() for term in known_terms or ()}
    for match in _ENGLISH_RUN_RE.finditer(value):
        run = match.group(0).strip().lower()
        if run in asked or run in known:
            continue
        found.append("english")
        break
    return found


FORMAT_NOTE = {
    "list": "分点列表",
    "heading": "小标题",
    "english": "夹着英文词",
    "long": "一长串教程",
    "lecture": "讲课式连接词（首先、此外、总之、一般来说）",
    "no_stance": "一开头就是百科式的定义或步骤",
    "foreign_body": "整段都用外语",
    "lang_promise": "嘴上说要改用外语、实际却用中文",
    "stock_opener": "开头一句是「无法一概而论」这类通用套话",
}


def format_rewrite_note(defects, category=""):
    """forced_note text for :func:`format_defects`, or ``""``."""
    if not defects:
        return ""
    names = "、".join(FORMAT_NOTE[item] for item in defects if item in FORMAT_NOTE)
    if set(defects) == {"no_stance"}:
        # r143 P3: only the opener is wrong; the body stays as written.
        return ("回答一开头就是百科式的定义或步骤，不像她当面说话。只改第一句：换成她"
                "自己对这件事的判断或态度（一句，不用「这是个好问题」这类套话），"
                "后面的句子原样保留，不要整段重写。")
    if category == "foreign":
        return ("回答写成了%s的样子，不像她当面说话。改成第一句用中文给她自己的判断或"
                "态度，外文只给对方点名要的那几句，放在引号里，其余都用中文说，最后一句"
                "用中文收住；不承诺往后改用外语，也不谈怎么回答、回答的规矩；不要分点、"
                "不要小标题。专名和事实原样不改。" % names)
    return ("回答写成了%s的样子，不像她当面说话。改成先一句她自己的判断或态度，"
            "再两三句连贯的话，最后一句收住，整段四五句、一百二十字左右，只留最要紧"
            "的两三点；去掉编号、要点符号和小标题，代码块以外的英文词（包括库名、"
            "格式名、缩写）都换成中文描述（代码块原样保留）。专名和保留下来的事实、数字原样不改。" % names)


# r139 P5: 「记不清」 when the turn carries evidence is avoidance, not modesty.
FORGOT_RE = re.compile(
    r"记不清|记不太清|记不大清|想不起来?|不太记得|不大记得|不记得了|已经忘了|早忘了|"
    r"记忆模糊|印象模糊")


# r140 (stop-loss on the encyclopedic / tutorial category): judged on the
# reply's shape, not on the request category, so a science or how-to question
# the category regex misses is still caught.  Two automatic signals:
#   ``lecture``   two or more textbook connectors (首先/此外/总之/一般来说…);
#   ``no_stance``  an off-domain reply whose first sentence carries neither a
#                  person nor an evaluative word — it opens like an entry.
_LECTURE_CONNECTOR_RE = re.compile(
    r"首先|其次|再次|此外|另外|总之|总的来说|总而言之|简单来说|简单地说|简而言之|"
    r"一般来说|通常来说|一般而言|具体来说|具体而言|换句话说|也就是说|"
    r"主要(?:有|包括|分为|原因)|分为[两三四五六几]|包括以下|以下几|一方面|另一方面|"
    r"需要注意的是|值得注意的是|值得一提的是|原理是|原理在于|这是因为|之所以")
_STANCE_RE = re.compile(
    r"我|你|您|咱|倒|不必|不用|值得|有意思|有趣|无趣|乏味|普通|平常|寻常|难得|"
    r"罢了|而已|未必|不如|不妨|挺|算是|并不难|不难|麻烦|简单|稀奇|可惜|好在|"
    r"喜欢|讨厌|在意|没什么|小事|大事|该|别急|急不得|耐心|"
    # a reframing judgment opens most exemplars: 「不是缺照顾，而是…」
    r"不是|而是|多半|只是|其实|与其|像|看似|说到底|归根|无非|无关|结果|代价|"
    r"好坏|取舍|要紧|关键|本身|等于|省不得|少不得|免不了|没必要|犯不着|划不来|划算|能救|救得回")
# r141 P2: for a request no category recognised, an opener without a stance
# word is only a defect when it opens like an entry or a recipe: a definition
# (「X是一种/是指/通常/主要」) or a first step (「先把」「首先」「准备好」).
# Empathy or a plain answer (「九点才收工，换谁都会觉得堵」) is not.
_ENTRY_OPENER_RE = re.compile(
    r"^[^，,。；;]{1,14}?(?:是一种|是一类|是一款|是一道|是一门|是指|指的是|即|"
    r"属于|起源于|源于|又称|俗称|通常|一般|主要(?:是|有|由|分)|可以分为|分为|由[^，。]{1,8}组成)|"
    r"^(?:先把|先将|首先|第一步|第一|准备好?|材料|食材|所需|步骤|做法|方法(?:是|如下)|"
    r"要想|想要[^，。]{0,8}(?:的话|，)|如果(?:你)?想要?)")
# r141: a stock assistant hedge as the first sentence (「这个问题无法一概而论」
# 「这是个好问题」「因人而异」) is the generic-assistant voice, whatever the topic.
_STOCK_OPENER_RE = re.compile(
    r"无法一概而论|不能一概而论|难以一概而论|因人而异|视情况而定|取决于(?:多种|很多|具体)|"
    r"这是(?:一个|个)(?:好|很好的|不错的)问题|好问题|这个问题(?:很|挺)?(?:复杂|难说)|"
    r"没有标准答案|没有统一(?:的)?答案")
_SENTENCE_RE = re.compile(r"[^。！？!?\n]+[。！？!?]*")
LECTURE_MIN_PROSE = 50
STANCE_CHECK_PROSE = 80


def _sentences(value):
    return [part.strip() for part in _SENTENCE_RE.findall(value)
            if re.search(r"[\u4e00-\u9fff]", part)]


# r149 P3: a whole-paragraph exposition without connectors — causal / defining
# wording throughout and nobody talking after the first sentence.
_EXPOSITION_RE = re.compile(
    r"是一种|是指|由于|因此|所以会|导致|形成|造成|使得|产生|属于|称为|叫做|"
    r"取决于|主要是|通常|一般会|会让|能够|可以让|的过程|的结果|的原因")
_TALK_RE = re.compile(r"[我你您咱]")
EXPOSITION_MIN_PROSE = 100
EXPOSITION_MIN_HITS = 4


def exposition_body(text):
    """True for a long reply that reads like an entry after its first line."""
    value = _CODE_BLOCK_RE.sub("", str(text or ""))
    parts = _sentences(value)
    if len(parts) < 2:
        return False
    body = "".join(parts[1:])
    if _prose_len(body) < EXPOSITION_MIN_PROSE:
        return False
    if len(_TALK_RE.findall(body)) > 1:
        return False
    return len(_EXPOSITION_RE.findall(body)) >= EXPOSITION_MIN_HITS


def lecture_exemplar_note(defects, category=""):
    """r149 P3: the science exemplar for a lecture on an unclassified chat."""
    if category or not ({"lecture", "no_stance"} & set(defects or ())):
        return ""
    item = pick_exemplar("science", "lecture")
    if not item:
        return ""
    return ("改写时参照这段示范的口吻和长短（只学口吻，不搬内容）：\n对方：%s\n阮·梅：%s"
            % (item["user"], item["reply"]))


def lecture_defects(text, category="", unclassified_chat=False, long_check=True):
    """Shape defects of an exposition: ``lecture``, ``no_stance``.

    Family answers retell canon and have their own check.  r141 P2: code
    answers are checked outside the code block for textbook connectors (the
    opener may be the code itself); a chat turn whose request no category
    regex recognised (``unclassified_chat``) gets the same opener check as the
    off-domain categories, so the check no longer depends on the topic list.
    """
    if category == "family":
        return []
    value = _CODE_BLOCK_RE.sub("", str(text or ""))
    first = _sentences(value)[:1]
    stock = ["stock_opener"] if first and _STOCK_OPENER_RE.search(first[0]) else []
    if _prose_len(value) < LECTURE_MIN_PROSE:
        return stock
    found = list(stock)
    if len(_LECTURE_CONNECTOR_RE.findall(value)) >= 2 or exposition_body(value):
        found.append("lecture")
    sentences = _sentences(value)
    opener = sentences[0] if sentences else ""
    if sentences and _prose_len(opener) < 8:
        # 「喝，但很少。」 — a terse first beat; read it with the next one.
        opener = "".join(sentences[:2])
    # r143 P3: any off-lore chat reply longer than STANCE_CHECK_PROSE gets the
    # opener check, whatever category regex did or did not match (Z04 class).
    stance_checked = category in _SHORT_CATEGORIES or (
        long_check and _prose_len(value) > STANCE_CHECK_PROSE) or (
        not category and unclassified_chat
        and bool(_ENTRY_OPENER_RE.search(opener)))
    if stance_checked and opener and not _STANCE_RE.search(opener):
        found.append("no_stance")
    return found

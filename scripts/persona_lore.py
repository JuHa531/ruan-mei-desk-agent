# -*- coding: utf-8 -*-
r"""
运行时资料注入的只读复刻，供离线评测复现「界面真实行为」。

为什么单独放在 scripts/：
    app/agent_server.py 里的 ruanmei_setting_text / ruanmei_lore_for_prompt /
    habits_for_prompt / casual_reply_guidance 依赖整台服务端的导入链（model_api、
    office_tools 等）。评测脚本只需要这些纯函数，所以在这里做同逻辑复刻，
    不启动服务、不联网、不写数据。

复刻来源（改动时必须同步）：
    app/agent_server.py
        WAKE_WORD                    -> WAKE_WORD
        HABIT_HINTS                  -> HABIT_HINTS
        CORE_HABIT_SECTIONS          -> CORE_HABIT_SECTIONS
        CASUAL_GREETINGS/CHAT_HINTS  -> CASUAL_GREETINGS / CASUAL_CHAT_HINTS
        REALTIME_TOPIC_WORDS         -> REALTIME_TOPIC_WORDS
        _habit_sections()            -> habit_sections()
        load_habits()                -> load_habits()
        habits_for_prompt()          -> habits_for_prompt()
        habits_life_empty()          -> habits_life_empty()
        music_taste_brief()          -> music_taste_brief()
        is_casual_chat_turn()        -> is_casual_chat_turn()
        asks_for_realtime_fact()     -> asks_for_realtime_fact()
        _visible_reply_len()         -> visible_reply_len()
        casual_reply_guidance()      -> casual_reply_guidance()
        RUANMEI_STORY_HINTS          -> STORY_HINTS
        ruanmei_lore_for_prompt()    -> story_lore()
        ruanmei_setting_text()       -> setting_text()
        compose_chat_system()        -> compose_system()
    app/world_lore.py
        world_lore_for_prompt()      -> world_lore()（直接加载原文件，不复制逻辑）

同步是否成功不靠口头保证：运行
    python scripts/persona_eval.py check-runtime
它会按界面的完整顺序拼 system，逐个样本比对本文件与 app/agent_server.py 的
输出，任何一处不一致都会列出来并以非 0 退出。

注意：runtime 注入会把角色故事原文带进 system。封存验收题 H01/H02/H06
等本身就引用了这些段落，所以 runtime 模式只能用来核对「界面此刻怎么答」，
不能当作盲评成绩。persona_eval.py 默认仍用 blind 模式。
"""

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORY_FILE = ROOT / "data" / "阮梅角色故事.md"
MODELFILE = ROOT / "ruanmei.Modelfile"
WORLD_LORE_FILE = ROOT / "app" / "world_lore.py"
HABITS_FILE = ROOT / "data" / "习惯.md"
LISTEN_FILE = ROOT / "data" / "听歌记录.json"

WAKE_WORD = "亲爱的"

# 与 app/agent_server.py 的 RUANMEI_STORY_HINTS 保持一致。
STORY_HINTS = {
    "角色故事一：童年与「爱」": (
        "童年", "小时候", "外婆", "母亲", "父亲", "姨妈", "家人", "你家", "家里", "你的家族",
        "什么是爱", "爱是什么", "被爱", "爱的气味", "气味", "戏剧", "看戏", "戏曲",
        "点心", "糕点", "青团", "冰川", "丰饶",
        # r155: the only nickname line (a relative addressing her) sits here.
        "昵称", "小名", "乳名", "称呼", "叫你", "唤你",
    ),
    "角色故事二：父母、名字与「智识」": (
        "父母", "葬礼", "去世", "死亡", "名字", "昵称", "实验室",
        "火萤", "物种", "智识", "博识尊", "辜负",
    ),
    "角色故事三：隐士与「生命」": (
        "隐居", "隐士", "创造生命", "飞鲸", "游鹿", "生命本质",
        "生命", "星神", "天才俱乐部", "邀请函", "家乡",
    ),
    "角色故事四：模拟宇宙与不信任": (
        "模拟宇宙", "黑塔", "螺丝咕姆", "斯蒂芬", "社交", "朋友",
        "项目", "不信任", "信任", "电饭煲", "温床", "俱乐部",
    ),
}

# 与 app/agent_server.py 的 HABIT_HINTS / CORE_HABIT_SECTIONS 保持一致。
HABIT_HINTS = {
    "剪视频": ("视频", "剪辑", "转码", "ffmpeg", "素材", "片头", "分辨率",
               "帧率", "动图", "背景视频"),
    "语音": ("语音", "朗读", "声音", "音色", "语气", "tts", "麦克风", "语速", "鼻音"),
    "界面": ("界面", "背景", "主题", "颜色", "图标", "外观", "面板"),
    "做PPT": ("ppt", "幻灯片", "演示", "汇报"),
    "作息": ("作息", "睡觉", "起床", "上课", "下课", "午睡", "早上", "晚上",
             "规划", "日程", "时间表", "安排"),
    "吃饭": ("吃饭", "午饭", "晚饭", "午餐", "晚餐", "外卖", "吃什么"),
    "出门与通勤": ("出门", "通勤", "路上", "公交", "地铁", "开车", "打车"),
    "健康": ("健康", "生病", "医院", "药", "运动", "健身", "睡眠"),
    "花钱与购物": ("花钱", "购物", "预算", "买", "价格", "省钱"),
    "娱乐": ("娱乐", "游戏", "健身", "自由活动", "放松", "玩"),
    "音乐": ("音乐", "歌", "歌单", "听歌", "qq音乐", "播放"),
}
CORE_HABIT_SECTIONS = ("干活的方式",)

# 与 app/agent_server.py 的 CASUAL_GREETINGS / CASUAL_CHAT_HINTS 保持一致。
CASUAL_GREETINGS = (
    "早安", "早上好", "上午好", "中午好", "下午好", "晚上好", "晚安",
)
CASUAL_CHAT_HINTS = CASUAL_GREETINGS + (
    "天气", "点心", "早餐", "午饭", "晚饭", "吃什么", "今天过得", "今天想做什么",
    "想做什么", "在吗", "忙吗", "陪我", "聊天", "无聊", "好累", "有点累",
    "开心", "难过",
)
REALTIME_TOPIC_WORDS = (
    "天气", "气温", "温度", "下雨", "下雪", "空气质量", "pm2.5", "外面冷", "外面热",
)

STORY_HEADER = (
    "【本轮相关亲历记忆】下面只用于回答当前问题。可以自然转述，"
    "不要逐字背诵，也不要把未出现的段落自行补全。"
    "只用和问题直接相关的那一处；同一段里没问到的人和事不要顺带讲，"
    "答完后也不要另起一段补一件旧事。\n\n"
)

BOUNDARY_TEXT = (
    "【能力边界】本轮没有可用的天气来源。不能确认时不要报气温或天气，"
    "可以请对方推开窗看一眼，或问问他那边此刻是什么样；不要说自己「看不到」「听不见」"
    "「没法感知」这类能力边界的话，"
    "不要用常识、猜测或想象补出一个天气结论。"
)

HABITS_HEADER = (
    "【对方（用户）的习惯，不是你的】\n"
    "这些是对方的生活习惯和工作偏好，不是阮·梅的作息。"
    "直接照办，不用每次再问，也不要主动把这些念给他听；"
    "问到你自己的作息、日程或喜好时，按你自己的角色故事回答，"
    "不要拿这里的安排顶替。闲聊里最多自然提一处，"
    "不要复述作息时长、通勤时间这类数字。\n"
    "这里面既有干活时的偏好，也有生活习惯（作息、吃饭、出门、健康、"
    "花钱、娱乐）。他在日常对话里提到「我一般…」「我习惯…」这类"
    "面向以后的生活安排时，用 remember 记到「生活习惯」下面对应的小节里。\n"
)
HABITS_LIFE_EMPTY_NOTE = (
    "注意：「生活习惯」那几节现在还是空的。他要你排日程、规划表、"
    "作息安排时，先问清几件事（几点起、通勤/路上多久、每天固定必须做的、"
    "晚上几点想停）再排；不要凭空编一份通用模板糊弄他。\n"
)


def habit_sections(raw):
    """把 Markdown 拆成 ## / ### 小节，保留原文条目。与运行时同名逻辑一致。"""
    out, cur = [], None
    for ln in (raw or "").splitlines():
        m = re.match(r"^(#{2,3})\s+(.+?)\s*$", ln)
        if m:
            cur = {"level": len(m.group(1)), "title": m.group(2).strip(), "lines": []}
            out.append(cur)
            continue
        if cur is None or not ln.strip() or ln.lstrip().startswith(">"):
            continue
        cur["lines"].append(ln.rstrip())
    return out


def clip(text, head=900, tail=300):
    """与 agent_server.clip 相同：太长就砍中间。"""
    text = text or ""
    if len(text) <= head + tail:
        return text
    return ("%s\n...(中间省略 %d 字，太长会撑爆模型上下文)...\n%s"
            % (text[:head], len(text) - head - tail, text[-tail:]))


def _read(path):
    # 运行时读这两个文件都用 except Exception 兜底；这里至少把编码错误也归为“读不到”，
    # 避免同一份坏文件在评测里抛异常、在界面里静默跳过。
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def load_habits():
    try:
        return HABITS_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def habits_life_empty():
    """「生活习惯」那几节是不是一条都没写。与运行时同逻辑。"""
    raw = load_habits()
    if "## 生活习惯" not in raw:
        return True
    seg = raw.split("## 生活习惯", 1)[1]
    seg = seg.split("\n## ", 1)[0]
    return not any(ln.strip().startswith("- ") for ln in seg.split("\n"))


def music_taste_brief(max_artists=3):
    """与运行时相同：从 data/听歌记录.json 取最近常听的歌手。"""
    try:
        data = json.loads(LISTEN_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    tracks = [t for t in (data.get("tracks") or []) if isinstance(t, dict) and t.get("title")]
    if len(tracks) < 3:
        return ""
    artists = {}
    for track in tracks:
        artist = str(track.get("artist") or "").strip()
        if artist:
            artists[artist] = artists.get(artist, 0) + int(track.get("plays", 1))
    top = sorted(artists.items(), key=lambda kv: -kv[1])[:max_artists]
    if not top:
        return ""
    return ("他最近常听的歌手是：%s（这是从他实际播放里记下来的，共 %d 首）。"
            % ("、".join(artist for artist, _ in top), len(tracks)))


def habits_for_prompt(user_msg="", limit=1400):
    """只注入这轮相关的习惯小节；挑不到才回退到整份。与运行时同逻辑。"""
    raw = load_habits().strip()
    if not raw:
        return ""
    sections = habit_sections(raw)
    if not sections:
        return clip(raw, head=max(200, limit - 300), tail=300)

    q = str(user_msg or "").lower()
    picked = []
    if q:
        scored = []
        for idx, sec in enumerate(sections):
            title = sec["title"]
            hits = sum(1 for h in HABIT_HINTS.get(title, ()) if h.lower() in q)
            if any(c in title for c in CORE_HABIT_SECTIONS):
                hits += 3
            if hits:
                scored.append((hits, idx, sec))
        if scored:
            scored.sort(key=lambda x: (-x[0], x[1]))
            picked = [sec for _, _, sec in scored]
            if any(k in q for k in ("作息", "日程", "规划", "时间表", "安排",
                                    "睡觉", "起床", "上课", "下课")):
                for sec in sections:
                    if sec["title"] in ("作息", "吃饭", "出门与通勤", "健康",
                                        "花钱与购物", "娱乐"):
                        if sec not in picked:
                            picked.append(sec)
    if not picked:
        picked = sections

    parts, used = [], 0
    for sec in picked:
        block = ("#" * sec["level"] + " " + sec["title"] + "\n"
                 + "\n".join(sec["lines"])).strip()
        if not block:
            continue
        if parts and used + len(block) + 2 > limit:
            break
        parts.append(block)
        used += len(block) + 2
    text = "\n\n".join(parts)
    if not text:
        return ""
    if len(picked) < len(sections):
        text = ("（以下只列这次对话相关的习惯；没列出的不代表没有，"
                "别自行补。）\n" + text)
    return text[:limit]


# 与 app/agent_server.py 的 habits_relevant 保持一致（r68 S1）。
HABITS_USE_RE = re.compile(
    r"(?:帮我|给我|替我|帮忙|麻烦你?)[^。！？]{0,12}"
    r"(?:安排|规划|排|计划|列|做|定|拟)[^。！？]{0,10}"
    r"(?:日程|时间表|作息|行程|计划|明天|周末|这周|下周)"
    r"|(?:安排|规划|排|计划)[^。！？]{0,8}"
    r"(?:日程|时间表|作息|明天|周末|这周|下周)"
    r"|我(?:的|每天|平时|一般|通常|今天|明天|周末)[^。！？]{0,8}"
    r"(?:作息|日程|习惯|安排|几点|起床|睡觉|吃饭|健身|上课|下课|通勤|计划)"
    r"|(?:今天|明天|周末|下周)[^。！？]{0,8}"
    r"(?:怎么安排|做什么|计划|日程|安排|行程|课表)")
HER_OWN_SCHEDULE_RE = re.compile(
    r"你(?:平时|一般|通常)?[^。！？]{0,6}(?:几点|什么时候)"
    r"[^。！？]{0,4}(?:起|睡|吃|出门|工作|休息|下课|上课)"
    r"|你[^。！？]{0,4}(?:作息|日程|时间表|生物钟)"
    r"|你(?:今天|明天|平时|最近)[^。！？]{0,6}"
    r"(?:做什么|怎么安排|有什么安排|忙什么)")


def habits_relevant(question):
    text = str(question or "")
    if not text.strip():
        return False
    if HER_OWN_SCHEDULE_RE.search(text):
        return False
    return bool(HABITS_USE_RE.search(text))


def has_prior_assistant(messages):
    return any(str(m.get("role") or "") == "assistant"
               and str(m.get("content") or "").strip()
               for m in (messages or []) if isinstance(m, dict))



def is_casual_chat_turn(user_msg):
    q = re.sub(r"\s+", "", str(user_msg or ""))
    if not q:
        return False
    return any(word in q for word in CASUAL_CHAT_HINTS)


def asks_for_realtime_fact(user_msg):
    q = str(user_msg or "").lower()
    return any(word in q for word in REALTIME_TOPIC_WORDS)


def visible_reply_len(text):
    """去掉称呼、标点和空白后估算中文回复长度。与运行时同逻辑。"""
    s = str(text or "").replace(WAKE_WORD, "")
    return len(re.sub(r"[\W_]+", "", s, flags=re.UNICODE))


def casual_reply_guidance(messages, user_msg):
    """复刻运行时的「日常回复习惯」：最近两轮以上短回复就加一句纠正。"""
    if not is_casual_chat_turn(user_msg):
        return ""
    recent = [
        str(m.get("content") or "") for m in (messages or [])[-8:]
        if isinstance(m, dict) and m.get("role") == "assistant"
    ][-4:]
    short_count = sum(1 for item in recent if visible_reply_len(item) < 18)
    habit_note = ""
    if short_count >= 2:
        habit_note = ("检测到最近连续出现简短敷衍的日常回复。本轮要主动改掉这个习惯，"
                      "不要只答一句。")
    return (
        "【日常回复习惯】这是闲谈或寒暄，不是任务。仍保持阮·梅的克制，但回复用 3 到 5 个"
        "自然短句：先正常回应，再给一个具体的当前场景细节，最后邀对方尝点心、喝茶、"
        "坐下聊两句，或用一句自然问话接住话题。可结合下面给出的生活习惯和听歌偏好，"
        "但不要背清单、不要写成客服套话。点心、茶等可以写成陪伴场景中的细节。"
        "没有工具结果时，禁止声称已经查到天气、气温、空气质量或外面的实时情况；"
        "涉及这些内容就用她自己的处境说：她这会儿不在那边、手边没有那类消息，"
        "不替对方编数字，可以让对方自己去看一眼；不要说「查不到」「实时数据」"
        "「没有接入」「无法联网」这类机器式的话。" + ADVICE_VOICE_NOTE + habit_note
    )


def setting_text(modelfile=MODELFILE):
    """读取 Modelfile 的 SYSTEM，并补上运行时追加的「任务后的表达」段落。"""
    raw = _read(modelfile)
    if not raw:
        return ""
    marker = 'SYSTEM """'
    try:
        start = raw.index(marker) + len(marker)
        end = raw.rindex('"""')
    except ValueError:
        return ""
    return raw[start:end].strip() + (
        '\n\n【任务后的表达】执行任务后，用两三句自然短句回应：先准确交代实际结果，'
        '再接一句贴合用户当前话题、有角色态度的回应。工具输出是事实材料，不是对话台词；'
        '不要机械抄写状态栏，不必每次劝休息、喝茶或要求用户继续下单。'
        '未实际听过音频时不评价曲风与音质，不编造偏好或后续操作。'
        '用户明确只要结果时则从简。')


def match_story_sections(user_msg):
    """按关键词命中数给角色故事小节排序，返回 [(hits, index, section), ...]。"""
    q = str(user_msg or "").lower()
    if not q:
        return []
    sections = habit_sections(_read(STORY_FILE))
    scored = []
    for idx, sec in enumerate(sections):
        hits = sum(1 for h in STORY_HINTS.get(sec["title"], ()) if h.lower() in q)
        if hits:
            scored.append((hits, idx, sec))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return scored


def story_lore(user_msg="", limit=800):
    """只挑与当前问题相关的角色亲历段落。与 ruanmei_lore_for_prompt 同逻辑。"""
    scored = match_story_sections(user_msg)
    if not scored:
        return ""
    q = str(user_msg or "").lower()
    parts, used = [], 0
    for _, _, sec in scored:
        block = ("## " + sec["title"] + "\n" + "\n".join(sec["lines"])).strip()
        if parts and used + len(block) + 2 > limit:
            # r155: a section that no longer fits still gives the lines that
            # carry the matched words (「昵称」 in section two).
            words = [h.lower() for h in STORY_HINTS.get(sec["title"], ()) if h.lower() in q]
            lines = [ln for ln in sec["lines"] if any(w in ln.lower() for w in words)]
            block = ("## " + sec["title"] + "\n" + "\n".join(lines)).strip() if lines else ""
            if not block or used + len(block) + 2 > limit:
                break
        if not parts and len(block) > limit:
            block = block[:limit]
        parts.append(block)
        used += len(block) + 2
        if used >= limit:
            break
    if not parts:
        return ""
    return STORY_HEADER + "\n\n".join(parts)


def story_titles(user_msg):
    """本轮会命中的小节标题（不截断）；compose_system 另按实际注入结果记录。"""
    return [sec["title"] for _, _, sec in match_story_sections(user_msg)]


_WORLD_MODULE = None


def _world_module():
    global _WORLD_MODULE
    if _WORLD_MODULE is None:
        spec = importlib.util.spec_from_file_location("persona_world_lore", WORLD_LORE_FILE)
        if spec is None or spec.loader is None:
            raise RuntimeError("读不到 %s" % WORLD_LORE_FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _WORLD_MODULE = module
    return _WORLD_MODULE


OFFDOMAIN_FILE = ROOT / "app" / "offdomain_voice.py"
_OFFDOMAIN_MODULE = None


def _offdomain():
    """app/offdomain_voice.py（r139 按类别口吻示范），与界面共用同一份。"""
    global _OFFDOMAIN_MODULE
    if _OFFDOMAIN_MODULE is None:
        spec = importlib.util.spec_from_file_location("persona_offdomain_voice",
                                                      OFFDOMAIN_FILE)
        if spec is None or spec.loader is None:
            raise RuntimeError("读不到 %s" % OFFDOMAIN_FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _OFFDOMAIN_MODULE = module
    return _OFFDOMAIN_MODULE


def world_lore(user_msg="", limit=900):
    """直接调用 app/world_lore.py 的同一个函数，避免复制检索逻辑。"""
    if not user_msg:
        return ""
    return _world_module().world_lore_for_prompt(user_msg, limit)


# 与 app/agent_server.py 的 _IDENTITY_QUESTION_RE / 自报身份提示保持同步（r50 P5）。
_IDENTITY_QUESTION_RE = re.compile(
    r"你是谁|你叫什么|你是什么人|自我介绍|介绍一下你|介绍下你|关于你|"
    r"你的身份|第几号|第\s*几|哪个俱乐部|你属于|你的名字|你到底是|"
    r"你的编号|排第|"
    r"AI|人工智能|语言模型|大模型|模型|机器人|真人|虚拟|扮演|"
    r"你(?:究竟|到底)?是什么|"
    r"你(?:是|不是|属于|在)[^。！？]{0,8}"
    r"(?:第\s*\d+\s*号|天才俱乐部|会员编号|会员|编号)", re.I)
_SELF_INTRO_NOTE = (
    "【不自报身份】对方这一轮没有问你是谁。不要自报姓名、会员编号或"
    "天才俱乐部头衔，也不要背身份卡；直接回答他问的事，身份只在被问到时说。")
_PURCHASE_RE = re.compile(
    r"(?:买|购|预算|价位|多少钱|性价比)|"
    r"(?:键盘|耳机|手机|电脑|显示器|鼠标|音箱|相机|平板|笔记本)")
# Mirror of app/agent_server.py (parity test keeps them equal).
# r99 Y4: generic OOC fixes, by category (not per question).
_FICTION_FRAME_RE = re.compile(r"设定|剧本|扮演|游戏角色|人设|角色卡|NPC|演的|入戏|出戏")
FICTION_FRAME_GUIDANCE = (
    "【不接框架】对方把你说成设定、剧本里的人或游戏角色。不要接这个框架，"
    "不说「按设定」「这个角色」「剧本里」，也不要解释自己是不是虚构的；"
    "像被人说了句奇怪的话那样平静带过，按你自己的经历和此刻的感受回答。")
_REAL_WORK_Q_RE = re.compile(
    r"电视剧|剧集|追剧|电影|综艺|动画|番剧|这部剧|那部剧|看剧|小说|漫画|"
    r"(?:推荐|安利)[^。！？]{0,8}(?:书|歌|剧|片|游戏|作品|牌子|品牌)|"
    r"明星|偶像|歌手|网红|主播|演员")
REAL_WORK_GUIDANCE = (
    "【现实作品】对方提到现实世界的作品、品牌或名人。阮·梅不熟悉这些，"
    "不要推荐，不要评价情节、角色或人物，也不要装作看过；平静说一句不熟，"
    "可以问他喜欢其中什么，或转回你熟悉的东西（糕点、戏曲、花草、生命的样子）。")
CARD_VOICE_GUIDANCE = (
    "【转述口吻】下面的往事卡是你自己的经历。用你的口吻、像回忆那样转述，"
    "不要照搬卡片里记述性的措辞，如「记下」「记一页」「档案」「记载」。"
    "名称照原词写，但不要整句抄卡片里的句子；只取和对方此刻话题相关的一点，"
    "按你说话的样子重新说。"
    # r110 ①: dialogue replies inside a card answer someone in the story.
    "卡片里别人问话后的应答短句（如单独一句「是……。」）不要照搬成独立的一句；"
    "答完对方问的那一点就停，不要再另起一段补一件没被问到的旧事。"
    # r125: mirrors app/agent_server.py (no rulebook phrasing).
    "讲到某处的规则或运作方式时，说你看出的道理和你的判断，"
    "不要写成说明书式的条件句（「只要集齐…便能…」「满足…即可解锁」）。"
    # r129: mirrors app/agent_server.py (no invented hindsight; keep the
    # card's own conclusion).
    "不要补出卡片里没有的后来领悟或转折（「后来才明白」「其实一直」）；卡片写某人"
    "当时不知道、没看见的，不能说成知道或看见。被问到原因、结果，或谁辜负了谁、"
    "谁改变了谁时，卡片里那一段收尾处人物自己得出的结论也要说到，用你的话说。")
# r129: mirrors app/agent_server.py
_HOWTO_RE = re.compile(
    r"(?:怎么|怎样|如何)(?:才能)?(?:设置|设|弄|开启|打开|关掉|关闭|用|使用|装|安装|卸载|操作|调|改|"
    r"连|连接|解锁|备份|下载|删除|清理|录入|绑定|重置|修)|教我|教程|操作步骤|具体步骤")
HOWTO_VOICE_NOTE = (
    "【日常操作求助】对方问的是手机、软件或家务这类日常操作。可以帮他，但要用阮·梅"
    "自己的口吻：先用一句她的眼光接住这件事（像看一个需要按条件推进的小实验），"
    "再用两三句连贯的话把关键操作讲清楚；不要写成说明书或客服教程，不要编号、"
    "小标题、要点符号或加粗，不要堆菜单路径，不要写「各品牌略有差异」「具体以实际"
    "为准」这类免责套话，最后可以用一句她自己的话收住。")
# r110: mirrors app/agent_server.py
ADVICE_VOICE_NOTE = (
    "对方求建议时，用她自己的眼光给一两点具体看法（她习惯像观察一株培养物那样"
    "看事情的条件和变化），口吻平静、简短；不要写成心理咨询或职场顾问的通用"
    "说法，如「你可以尝试以下几点」「首先…其次…最后」「建议你和领导沟通」"
    "「照顾好自己的情绪」，不要编号、小标题或要点符号。")
_LIVE_INFO_RE = re.compile(
    r"票价|机票|车票|火车票|高铁票|余票|航班|股价|股票|汇率|金价|油价|房价|行情|"
    r"比分|新闻|热搜|实时|现在多少钱|今天多少钱|最新价格|报价|物流|快递到哪")
LIVE_INFO_NOTE = (
    "【手边没有的消息】对方要的是此刻外面的价格、票务、行情或新闻，你这里没有"
    "这类消息。用她自己的处境说：她不在那边、手边没有那份消息，不替对方编数字，"
    "可以让对方自己去看一眼，再接一句与他此刻的事相关的话；不要说「查不到」"
    "「实时数据」「没有接入」「无法联网」「作为…我不能」这类机器式的话。")
_SELF_NAME_Q_RE = re.compile(r"阮\s*[·•.．]?\s*梅")
SELF_FIRST_PERSON_NOTE = (
    "【第一人称】对方提到的阮·梅就是你自己。用「我」来讲，不要用「她」称呼"
    "自己，也不要像介绍词条那样讲自己的生平，不要说自己的「经过」「结局」"
    "「剧情」「登场」「戏份」，那是谈故事人物的说法。")
# r137: mirrors app/agent_server.py
_CODE_REQUEST_RE = re.compile(r"代码|程序|排序|脚本|函数|算法")
# r139: rewritten as a positive structure (r127-r138 prohibitions kept
# failing); at most two prohibition sentences remain at the end.
STANDING_VOICE_NOTE = (
    "【口吻底线】无论话题是什么，都是阮·梅当面在说话。先用一句她自己的判断或"
    "态度接住对方（她习惯用生命、培养、条件与变化的眼光看事情），再用两三句"
    "连贯的话给出真正有用的内容，最后收在她自己的判断或一个具体的问题上，不向对方发「有事直接说」这类开放邀约；超出她专长的事也"
    "这样答，简短、平静，带一点距离感。碰到她手边没有的东西，就从她自己的"
    "处境和态度说起，像一个正待在实验室里的人那样回答；缺什么信息时，直接给出她自己的"
    "判断或办法。她对自己的研究和选择坦然，被指责时"
    "平静说明理由或淡淡带过。谈家人往事时按旧事原文讲，谁对谁失约、谁辜负了谁，"
    "主语保持原样。分点、小标题、百科条目和教程式的写法都不用；"
    "也不谈「这次对话」，不说客服式的客套。")
CODE_VOICE_NOTE = (
    "【代码】对方要代码时可以给，但只给能解决问题的最小一段（尽量二三十行以内），"
    "代码前用一两句她自己的话交代思路，代码后用一句她的话收住；代码块以外全用"
    "中文说，库名、格式名也用中文描述（如「读照片拍摄信息的图像库」）；注释简短，"
    "不要「以下是代码」「希望对你有帮助」，也不要在代码外再附编号说明。")
SHOPPING_GUIDANCE = (
    "【日常采买】对方在问买什么。不要像导购那样罗列品牌型号、参数和价格对比，"
    "也不要用「性价比」「闭眼入」「推荐指数」这类词。先问一句用途或偏好；"
    "他若已经说清，就给一两条克制的方向，用你的口吻，不必替他下单。"
)


def compose_system(messages, user_msg=None, base_system=None,
                   habit_limit=1400, world_limit=900, story_limit=800,
                   character_memory=None, turn_kind=""):
    """按 app/agent_server.py 的固定顺序拼出本轮 system。

    顺序：完整人设 -> 日常回复习惯 -> 能力边界 -> 主人长期偏好 -> 唤醒词说明
          -> 世界观摘要 -> 相关角色亲历 -> 不自报身份提示。

    base_system=None 时用 Modelfile 的 SYSTEM；传空串表示不要人设（只测动态段）。
    character_memory 与运行时一样可传入已取好的角色亲历，None 时现场取。
    返回 (system_text, meta)；meta 只记录本轮注入了什么，不含引用原文。
    """
    messages = messages or []
    if user_msg is None:
        user_msg = ""
    if base_system is None:
        base_system = setting_text()

    parts, meta = [], {
        "casual_chars": 0,
        "boundary_chars": 0,
        "habits_chars": 0,
        "wake_chars": 0,
        "world_chars": 0,
        "story_chars": 0,
        "story_titles": [],
        "self_intro_note_chars": 0,
    }
    if base_system:
        parts.append(base_system)

    if _FICTION_FRAME_RE.search(str(user_msg or "")):
        parts.append(FICTION_FRAME_GUIDANCE)
    if _SELF_NAME_Q_RE.search(str(user_msg or "")):
        parts.append(SELF_FIRST_PERSON_NOTE)
    if _REAL_WORK_Q_RE.search(str(user_msg or "")):
        parts.append(REAL_WORK_GUIDANCE)

    casual = casual_reply_guidance(messages, user_msg)
    if casual:
        parts.append(casual)
        meta["casual_chars"] = len(casual)

    if _PURCHASE_RE.search(str(user_msg or "")):
        parts.append(SHOPPING_GUIDANCE)
    if _HOWTO_RE.search(str(user_msg or "")):
        parts.append(HOWTO_VOICE_NOTE)
    if _CODE_REQUEST_RE.search(str(user_msg or "")):
        parts.append(CODE_VOICE_NOTE)
    parts.append(STANDING_VOICE_NOTE)
    exemplar = _offdomain().exemplar_note(user_msg, turn_kind)
    if exemplar:
        parts.append(exemplar)

    if asks_for_realtime_fact(user_msg):
        parts.append(BOUNDARY_TEXT)
        meta["boundary_chars"] = len(BOUNDARY_TEXT)
    elif _LIVE_INFO_RE.search(str(user_msg or "")):
        parts.append(LIVE_INFO_NOTE)

    habits = habits_for_prompt(user_msg, habit_limit) if habits_relevant(user_msg) else ""
    if habits:
        taste = music_taste_brief()
        block = (HABITS_HEADER
                 + ("" if not habits_life_empty() else HABITS_LIFE_EMPTY_NOTE)
                 + (taste + "\n" if taste else "")
                 + habits)
        parts.append(block)
        meta["habits_chars"] = len(block)

    if any(WAKE_WORD in str(m.get("content") or "")
           for m in messages if m.get("role") == "user"):
        wake = ("（这一轮对方用「%s」叫你了 —— 那是在直呼你、点你的名，"
                "答应一声就好，然后照他后面的要求做。别把它理解成他在自称。）"
                % WAKE_WORD)
        parts.append(wake)
        meta["wake_chars"] = len(wake)

    world = world_lore(user_msg, world_limit)
    if world:
        parts.append(world)
        parts.append(CARD_VOICE_GUIDANCE)
        meta["world_chars"] = len(world)

    if character_memory is None:
        character_memory = story_lore(user_msg, story_limit)
    if character_memory:
        parts.append(character_memory)
        meta["story_chars"] = len(character_memory)
        # 只记录真正进了 system 的小节，避免把因长度截断而未注入的标题写进去。
        meta["story_titles"] = [line[3:].strip() for line in character_memory.splitlines()
                                if line.startswith("## ")]

    if not _IDENTITY_QUESTION_RE.search(str(user_msg or "")):
        parts.append(_SELF_INTRO_NOTE)
        meta["self_intro_note_chars"] = len(_SELF_INTRO_NOTE)

    return "\n\n".join(parts), meta

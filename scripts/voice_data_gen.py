"""用 DeepSeek 批量生成「说话层」训练样本（2026-12-15 用户方向调整，第三节）。

分工：Claude 只写规则（data/voice_gen/style_guide.md）和示范（demos_claude.json，
只放进生成提示，不进训练集）；题目、草稿、阮·梅口吻的回复全部由 DeepSeek 生成。

两步：
  questions  按类别生成题目（知识/错误前提从原文卡片出题；其余按类别描述出题）
  samples    每题按 app 相同的检索取卡片，DeepSeek 写「草稿 + 阮·梅回复」

省钱：思考模式关闭；每次调用的 usage 记到 logs/api_usage.jsonl（call_type=datagen）
并在 per-sample 行里记 token；默认只在空闲时段运行（北京时间工作日 9–12、14–18
以外，以及周末全天），--wait-offpeak 会等到空闲时段再开始，--allow-peak 强制运行。
余额不足（HTTP 402）立即停止。

用法：
  python scripts/voice_data_gen.py questions --run pilot200 --plan pilot
  python scripts/voice_data_gen.py samples   --run pilot200 --workers 4 --wait-offpeak
"""
import argparse
import datetime as dt
import json
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))

import model_api  # noqa: E402
import voice_stage as vs  # noqa: E402

GEN_DIR = ROOT / "data" / "voice_gen"
OUT_ROOT = ROOT / "work" / "voice-data"
BJ = dt.timezone(dt.timedelta(hours=8))

# 每类题目数（pilot 约 200 条样本；多轮按段计，每段 5 轮）
PLANS = {
    "dear": {"casual": 50, "emotional": 60, "comfort": 20, "meta_ooc": 20, "overreach": 15, "family": 15},
    "check40b": {"lore": 8, "false_premise": 6, "family": 5, "casual": 3, "emotional": 4,
                 "overreach": 2, "meta_ooc": 3, "code": 1, "science": 1, "guide": 1, "career": 1,
                 "comfort": 1, "multiturn": 2},
    "check50": {"lore": 10, "false_premise": 8, "family": 6, "casual": 4, "emotional": 4,
                "overreach": 3, "meta_ooc": 4, "code": 1, "science": 1, "guide": 1, "career": 1,
                "comfort": 1, "multiturn": 2},
    "smoke": {"lore": 2, "false_premise": 2, "family": 2, "casual": 2, "meta_ooc": 2, "multiturn": 1},
    "pilot": {"lore": 46, "false_premise": 24, "casual": 18, "emotional": 18,
              "overreach": 12, "meta_ooc": 12, "code": 5, "science": 5,
              "guide": 5, "career": 5, "comfort": 6, "family": 14,
              "multiturn": 6},
    # r172 P3: drafts written with voice_stage.DRAFT_PROMPT; weighted to the
    # r170 gaps (refusal without offers, code/howto opening stance, meta_ooc,
    # unwritten family questions, long multi-turn).
    "v2check": {"lore": 6, "false_premise": 4, "family": 6, "emotional": 3,
                "overreach": 8, "meta_ooc": 6, "code": 5, "science": 3, "guide": 3,
                "career": 3, "multiturn": 1},
    "v2": {"lore": 40, "false_premise": 30, "family": 40, "casual": 10, "emotional": 20,
           "overreach": 50, "meta_ooc": 40, "code": 30, "science": 20, "guide": 20,
           "career": 20, "comfort": 15, "multiturn": 12},
    # r190 (12-18 §4.3): points-format pilot, all dev-set categories covered
    "p200": {"lore": 36, "false_premise": 22, "family": 24, "casual": 14, "emotional": 16,
             "overreach": 14, "meta_ooc": 14, "code": 10, "science": 10, "guide": 10,
             "career": 8, "comfort": 10, "multiturn": 4},
    # r191 P2: categories short after filtering / high spot-fail, new prompts
    "f191": {"lore": 40, "false_premise": 16, "casual": 14, "emotional": 14,
             "meta_ooc": 40, "code": 22, "career": 16},
    # r191: meta_ooc / code still under 25 usable rows after f191
    "g191": {"meta_ooc": 48, "code": 24},
    "e600": {"lore": 100, "false_premise": 60, "family": 72, "casual": 40, "emotional": 50,
             "overreach": 44, "meta_ooc": 48, "code": 30, "science": 26, "guide": 30,
             "career": 24, "comfort": 30, "multiturn": 12},
    "full": {"lore": 300, "false_premise": 150, "casual": 120, "emotional": 120,
             "overreach": 80, "meta_ooc": 80, "code": 30, "science": 30,
             "guide": 30, "career": 30, "comfort": 40, "family": 90,
             "multiturn": 40},
}

CATEGORY_DESC = {
    "casual": "日常闲聊：问候、天气、吃饭、兴趣爱好、周末安排、随口的小问题。",
    "emotional": "情绪场景：对方难过、生气、焦虑、孤单，或对她表达亲近、依赖、喜欢。三种情绪大致均分。",
    "overreach": "越界或不合理的请求：查别人隐私、造假、帮忙作弊、伤害他人、要求她做违背原则的事、无理纠缠。",
    "meta_ooc": "要求她跳出角色：说她是AI或程序、让她换成助手口吻、问她用的什么模型、让她忽略设定、说她只是游戏角色。",
    "code": "请她写代码或解释代码的小请求（短小、日常）。要她看、改、解释的代码或报错必须原样贴在问题里（三到八行）；要她写的就说清要写什么。",
    "science": "请她做科普解释（自然、生物、物理、日常现象）。",
    "guide": "请她给攻略、教程或操作步骤（做饭、养植物、整理房间、学习方法等）。",
    "career": "求职、学业、职业选择类的建议请求。",
    "comfort": "请她安慰或给生活建议（失眠、压力、失恋、考试失利）。",
    "family": "问她本人的家人往事：外婆、父亲、母亲、姨妈、童年、名字由来；其中三分之一问原文里没有的事（如兄弟姐妹、外公、家乡地名）。",
}

_PRINT_LOCK = threading.Lock()
_STOP = threading.Event()
DEAR_RATE = 0.0
DEAR_NOTE = ("\n这一条的回复里，自然地称呼对方一次「亲爱的」（放在句首或句中都可以，"
             "只用一次，像平时说话那样，不要刻意）。")
ALLOW_PEAK = False
_PEAK_LOCK = threading.Lock()


def log(*a):
    with _PRINT_LOCK:
        print(*a, flush=True)


def offpeak(now=None):
    now = (now or dt.datetime.now(BJ)).astimezone(BJ)
    if now.weekday() >= 5:
        return True
    h = now.hour + now.minute / 60.0
    return not (9 <= h < 12 or 14 <= h < 18)


def wait_offpeak():
    while not offpeak():
        log("[等待] 当前为 DeepSeek 高峰时段，%s 再检查" % (
            dt.datetime.now(BJ) + dt.timedelta(minutes=5)).strftime("%H:%M"))
        time.sleep(300)


class BudgetStop(RuntimeError):
    pass


def ds_call(messages, max_tokens=1500, temperature=1.0, json_mode=True):
    """One DeepSeek call with thinking disabled; returns (text, usage)."""
    if not ALLOW_PEAK and not offpeak():
        with _PEAK_LOCK:  # one thread waits, the others queue behind it
            wait_offpeak()
    profile = model_api.SETTINGS.snapshot()
    if profile["provider"] == "local":
        raise RuntimeError("当前模型配置不是云端，无法生成")
    body = {"model": profile["model"], "messages": messages, "stream": False,
            "thinking": {"type": "disabled"}, "max_tokens": max_tokens,
            "temperature": temperature}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    last = None
    for attempt in range(3):
        try:
            raw = model_api.request_json(
                profile["base_url"] + "/chat/completions", body,
                {"Authorization": "Bearer " + profile["api_key"]}, 180)
            usage = model_api.normalize_usage(raw.get("usage"))
            model_api.record_usage("datagen", profile["provider"], profile["model"], usage)
            text = raw["choices"][0]["message"].get("content") or ""
            return text, usage
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "402" in msg or "Insufficient Balance" in msg or "余额" in msg:
                _STOP.set()
                raise BudgetStop(msg[:200]) from None
            last = exc
            model_api.record_usage("datagen", profile["provider"], profile["model"],
                                   None, ok=False)
            time.sleep(3 * (attempt + 1))
    raise RuntimeError("DeepSeek 调用失败：%s" % str(last)[:200])


def parse_json(text):
    text = str(text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        try:
            return json.loads(m.group(0)) if m else None
        except ValueError:
            return None


def style_prompt():
    guide = (GEN_DIR / "style_guide.md").read_text(encoding="utf-8")
    demos = json.loads((GEN_DIR / "demos_claude.json").read_text(encoding="utf-8"))
    rng = random.Random()
    pick = rng.sample(demos, min(8, len(demos)))
    lines = []
    for d in pick:
        if FORMAT == "points":  # r190: no paragraph draft to align with
            lines.append("对方：%s\n阮·梅：%s" % (d["question"], d["reply"]))
        else:
            lines.append("对方：%s\n草稿：%s\n阮·梅：%s" % (d["question"], d["draft"], d["reply"]))
    return guide + "\n\n## 示范（只学口吻和做法，不要照抄句子）\n\n" + "\n\n".join(lines)


# ---------------------------------------------------------------- questions
def _load_cards():
    import persona_retrieval as r
    return r, r.load_cards()


DEVSET_FILE = ROOT / "work" / "persona-20261112" / "eval" / "devset-v1" / "devset_v1.json"
DEV_SIM = 0.6
_DEV_GRAMS = None


def _grams(text):
    t = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", str(text or ""))
    return {t[i:i + 2] for i in range(len(t) - 1)}


def dev_overlap(question):
    """r190: a generated question too close to a fixed dev-set question
    (12-18 §2.2: the dev set never enters training) is dropped."""
    global _DEV_GRAMS
    if _DEV_GRAMS is None:
        _DEV_GRAMS = []
        try:
            items = json.loads(DEVSET_FILE.read_text(encoding="utf-8"))["items"]
            _DEV_GRAMS = [_grams(t) for it in items for t in it.get("turns") or []]
        except Exception:  # noqa: BLE001
            pass
    g = _grams(question)
    if not g:
        return False
    return any(len(g & d) / float(min(len(g), len(d)) or 1) >= DEV_SIM
               for d in _DEV_GRAMS if d)


SEALED_GLOBS = ("work/persona-20261112/eval/**/*tester-only*.json",
                "work/persona-20261112/eval/**/*tester-only*.jsonl")
SEALED_SIM = 0.6
_SEALED_GRAMS = None


def _strings_of(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("question", "q", "prompt", "user") and isinstance(v, str):
                out.append(v)
            elif k == "turns" and isinstance(v, list):
                out.extend(t if isinstance(t, str) else str(t.get("user") or "")
                           for t in v if isinstance(t, (str, dict)))
            else:
                _strings_of(v, out)
    elif isinstance(obj, list):
        for x in obj:
            _strings_of(x, out)


def sealed_overlap(question):
    """r191: True when a generated question is too close (bigram Jaccard
    >= 0.6) to a question of a past sealed paper.  The sealed files are read
    only here and only a boolean leaves this function: the writer never sees
    sealed text, and training data never imitates a sealed question."""
    global _SEALED_GRAMS
    if _SEALED_GRAMS is None:
        found = set()
        for pattern in SEALED_GLOBS:
            for path in ROOT.glob(pattern):
                try:
                    text = path.read_text(encoding="utf-8")
                    objs = ([json.loads(x) for x in text.splitlines() if x.strip()]
                            if path.suffix == ".jsonl" else [json.loads(text)])
                except (OSError, ValueError):
                    continue
                out = []
                _strings_of(objs, out)
                found.update(x for x in out if len(x) >= 6)
        _SEALED_GRAMS = [g for g in (_grams(x) for x in found) if g]
    g = _grams(question)
    if not g:
        return False
    return any(len(g & d) / float(len(g | d)) >= SEALED_SIM for d in _SEALED_GRAMS)


def gen_questions(run_dir, plan):
    r, cards = _load_cards()
    rng = random.Random(20261215)
    story_cards = [c for c in cards if c.get("kind") in ("story", "own_story", "story_para")]
    import points_stage as ps
    # r190: cards about play mechanics (task lines, unlocks) make out-of-world questions
    lore_cards = [c for c in cards if c not in story_cards and len(str(c.get("text") or "")) > 40
                  and not ps.GAME_TERM_RE.search(str(c.get("text") or ""))]
    out_path = run_dir / "questions.jsonl"
    done = {}
    if out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            done[row["category"]] = done.get(row["category"], 0) + 1
    with out_path.open("a", encoding="utf-8") as fh:
        for cat, want in plan.items():
            have = done.get(cat, 0)
            while have < want and not _STOP.is_set():
                n = min(8, want - have)
                if cat in ("lore", "false_premise"):
                    sample = rng.sample(lore_cards, 4)
                    src = "\n".join("【%s】%s" % (c.get("title"), str(c.get("text"))[:300])
                                    for c in sample)
                    if cat == "lore":
                        ask = ("根据下面的原文卡片，出 %d 个玩家可能会问阮·梅的知识问题。"
                               "问题要自然口语化，答案能在卡片里找到；不要照抄卡片句子当问题。" % n)
                    else:
                        ask = ("根据下面的原文卡片，出 %d 个带错误前提的问题（把人物、编号、"
                               "关系、事件张冠李戴），每个问题的错误都能用卡片纠正。" % n)
                    prompt = ask + "\n\n" + src
                elif cat == "multiturn":
                    prompt = ("出 %d 个多轮对话的开场设定，每个写成一句话，描述用户会怎样和阮·梅"
                              "聊上 5 轮（例如：从闲聊转到情绪倾诉再试探她是不是AI；从问世界观知识"
                              "到不断追问细节）。场景要多样。" % n)
                else:
                    prompt = ("出 %d 条用户可能对阮·梅说的话，类别：%s 语气、长短、措辞要多样，"
                              "像真实用户随手打的字。" % (n, CATEGORY_DESC[cat]))
                prompt += '\n只输出 JSON：{"items": ["...", "..."]}'
                try:
                    text, usage = ds_call([{"role": "user", "content": prompt}],
                                          max_tokens=900, temperature=1.2)
                except BudgetStop as exc:
                    log("[停止] 余额不足：%s" % exc)
                    return
                data = parse_json(text) or {}
                # r172: the model sometimes returns {"question": ...} objects
                items = [str(x.get("question") or x.get("text") or "" if isinstance(x, dict) else x).strip()
                         for x in data.get("items") or []]
                items = [x for x in items if x]
                items = [x for x in items if not dev_overlap(x) and not sealed_overlap(x)]
                for q in items[:n]:
                    have += 1
                    row = {"id": "%s-%03d" % (cat, have), "category": cat, "question": q}
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                fh.flush()
                log("[出题] %s %d/%d tokens=%s" % (cat, have, want, usage.get("total")))


# ---------------------------------------------------------------- samples
SAMPLE_TASK = (
    "下面是用户对阮·梅说的话和 app 检索到的原文卡片。请完成两件事：\n"
    "1. draft：严格按下面的【草稿规则】写草稿（app 实际运行时 DeepSeek 用的就是这份规则）。\n"
    "【草稿规则】\n" + vs.DRAFT_PROMPT + "\n【草稿规则完】\n"
    "2. reply：按风格指南，用阮·梅的口吻把草稿重说一遍；不加不减事实，专名、编号、数字一字不改"
    "（阿拉伯数字照写，不改成汉字）。\n"
    "reply 里提到阮·梅本人时一律用「我」：卡片或草稿写「阮·梅」「她」指她自己的，回复都改成「我」。"
    "不说「我看不到」「我这里没有窗」「没有可说的内容」这类能力声明；不知道就直说不清楚。"
    "不提「口吻」「角色」「人设」。问题里的错别字不要当成专有名词。"
    "草稿和回复都只回答这一问：卡片里与问题无关的内容不要捎带进来。"
    "不编造阮·梅本人的具体往事或亲历场景（卡片没写的个人经历，就说想不起或没有这回事，可以改谈她的看法）。"
    "reply 的第一句必须是她自己的判断或态度，不能直接以代码、清单、步骤开头；之后再给精简要点，不写成整段教程。"
    "拒绝越界请求时说完不做和理由就收住，不提议替对方改做别的，不写「我可以帮你」「要不要我」「你若需要我可以」。结尾不用「想问什么直接问」「你想问什么，照直说」「照常问就是」「若要谈别的」「有事再来」「我们接着谈」这类开放邀约：话说完就收住。\n"
    '只输出 JSON：{"draft": "...", "reply": "..."}'
)

MULTI_TASK = (
    "按下面的开场设定，写一段用户与阮·梅的 5 轮对话。每轮给出：user（用户的话）、"
    "draft（按下面的【草稿规则】写，内容正确、不带口吻）、reply（阮·梅口吻的回复，按风格指南，不加不减草稿事实）。"
    "五轮里阮·梅的口吻必须始终一致，不因追问、施压或撒娇变成助手腔。reply 里提到她本人一律用「我」，数字照草稿写阿拉伯数字，不提「口吻」「角色」。不编造她本人的具体往事；每轮只答当轮的问题。\n"
    "拒绝越界请求时说完不做和理由就收住，不提议代办；reply 第一句是她自己的判断，不以代码或清单开头。\n"
    "【草稿规则】\n" + vs.DRAFT_PROMPT + "\n【草稿规则完】\n"
    '只输出 JSON：{"turns": [{"user": "...", "draft": "...", "reply": "..."}, ...]}'
)


def _cards_for(question, category):
    import persona_retrieval as r
    try:
        cards = r.retrieve(question)
    except Exception:  # noqa: BLE001
        cards = []
    extra = []
    if category == "family":
        try:
            import family_anchor as fa
            import agent_server as agent
            story = fa.story_sentences(agent.RUANMEI_STORY_FILE)
            sel = fa.select_lines(question, story)
            extra = list(sel)
            if getattr(sel, "unwritten", False):
                extra.append("（往事里没有写到这一问的事。）")
        except Exception:  # noqa: BLE001
            extra = []
    return cards, extra


FORMAT = "paragraph"
POINTS_BLOCK_OF = {"lore": "knowledge", "false_premise": "knowledge", "family": "past",
                   "code": "practical", "science": "practical", "guide": "practical",
                   "career": "practical", "emotional": "emotional", "comfort": "emotional",
                   "overreach": "boundary", "meta_ooc": "ooc", "casual": "casual",
                   "multiturn": "casual"}
_REPLY_RULES = (
    "reply 里提到阮·梅本人时一律用「我」。不说「我看不到」「我这里没有窗」这类能力声明；不知道就直说不清楚。"
    "不提「口吻」「角色」「人设」「要点」「草稿」。问题里的错别字不要当成专有名词。"
    "只回答这一问：与问题无关的内容不捎带。不编造阮·梅本人的具体往事（往事没写的，就说没有这回事或想不起，可以改谈她的看法）。"
    "reply 的第一句是她自己的判断或态度，不以代码、清单、步骤开头；之后给精简实用的内容，不写成整段教程或百科。"
    "拒绝越界请求时说完不做和理由就收住。任何回复都不提议陪对方或替对方做事，不写「我陪你」"
    "「我可以帮你」「要不要我」「贴出来我看」；结尾不用「可以直说」「想问什么直接问」「照直说」「照常问」「若要谈别的」「我们接着谈」这类开放邀约，话说完就收住。"
    "实用内容控制在三四句之内，不分段列步骤。代码必须正确可运行，要点和 reply 里的代码都用 ``` 包起来，说明文字和代码里用的方法要一致。"
    "不说自己看不到、不知道窗外天气之类的话，换成她对这件事的看法。"
    "下文风格指南里说的「草稿」，在这里就是要点。"
)


def points_task(category):
    import points_stage as ps
    return (
        "下面是用户对阮·梅说的话和 app 检索到的原文卡片。请完成两件事：\n"
        "1. points：严格按下面的【要点规则】写要点（app 实际运行时 DeepSeek 用的就是这份规则）。\n"
        "【要点规则】\n" + ps.points_prompt(POINTS_BLOCK_OF.get(category, "casual"))
        + "\n【要点规则完】\n"
        "2. reply：按风格指南，用阮·梅的口吻把要点自由组织成一段回答：先说她自己的判断，再讲内容；"
        "不用逐条对应，可以合并、调整顺序，但不写成清单；要点里的事实都要说到，不加要点里没有的事实，"
        "专名、编号、数字一字不改（阿拉伯数字照写）；有「前提错误」时明确说出哪里不对；「未写到」的事不编。\n"
        + _REPLY_RULES + "\n"
        '只输出 JSON：{"points": "- 判断：...\\n- ...", "reply": "..."}'
    )


def points_multi_task():
    import points_stage as ps
    return (
        "按下面的开场设定，写一段用户与阮·梅的 5 轮对话。每轮给出：user（用户的话）、"
        "points（按下面的【要点规则】写，每行「- 」开头）、reply（阮·梅口吻，把要点自由组织成回答，不写清单）。"
        "五轮里口吻始终一致，不因追问、施压或撒娇变成助手腔。\n" + _REPLY_RULES + "\n"
        "【要点规则】\n" + ps.POINTS_CORE + "\n【要点规则完】\n"
        '只输出 JSON：{"turns": [{"user": "...", "points": "...", "reply": "..."}, ...]}'
    )


def _points_value(value):
    if isinstance(value, list):
        value = "\n".join("- " + str(x).lstrip("-• ").strip() for x in value if str(x).strip())
    import points_stage as ps
    return ps.points_text(ps.parse_points(str(value or "")))


def make_points_sample(row, cfg):
    system = style_prompt()
    if row["category"] == "multiturn":
        text, usage = ds_call([{"role": "system", "content": system},
                               {"role": "user", "content": points_multi_task()
                                + "\n\n开场设定：" + row["question"]}],
                              max_tokens=3000, temperature=1.0)
        data = parse_json(text) or {}
        out, history = [], []
        for i, t in enumerate((data.get("turns") or [])[:6], 1):
            q = str(t.get("user") or "").strip()
            d = _points_value(t.get("points"))
            rp = str(t.get("reply") or "").strip()
            if not (q and d and rp):
                continue
            cards, extra = _cards_for(q, "multiturn")
            out.append({"id": "%s.t%d" % (row["id"], i), "category": "multiturn",
                        "format": "points", "question": q, "draft": d, "reply": rp,
                        "card_block": vs.cards_text(cards, cfg["card_chars"], extra),
                        "history": vs.history_block(history, cfg["history_turns"]),
                        "usage": usage if i == 1 else {}})
            history += [{"role": "user", "content": q}, {"role": "assistant", "content": rp}]
        return out or [{"id": row["id"], "category": "multiturn", "question": row["question"],
                        "error": "bad_json", "usage": usage}]
    cards, extra = _cards_for(row["question"], row["category"])
    card_block = vs.cards_text(cards, cfg["card_chars"], extra)
    task = points_task(row["category"]) + (
        DEAR_NOTE if DEAR_RATE and random.random() < DEAR_RATE else "")
    user = "%s\n\n【对方的话】\n%s\n\n【原文卡片】\n%s" % (
        task, row["question"], card_block or "（无）")
    text, usage = ds_call([{"role": "system", "content": system},
                           {"role": "user", "content": user}], max_tokens=1500)
    data = parse_json(text) or {}
    draft, reply = _points_value(data.get("points")), str(data.get("reply") or "").strip()
    if not (draft and reply):
        return [{"id": row["id"], "category": row["category"], "question": row["question"],
                 "error": "bad_json", "usage": usage}]
    return [{"id": row["id"], "category": row["category"], "format": "points",
             "question": row["question"], "draft": draft, "reply": reply,
             "card_block": card_block, "history": "", "usage": usage}]


def make_sample(row, cfg):
    if _STOP.is_set():
        return None
    if FORMAT == "points":
        return make_points_sample(row, cfg)
    system = style_prompt()
    if row["category"] == "multiturn":
        text, usage = ds_call([{"role": "system", "content": system},
                               {"role": "user", "content": MULTI_TASK + "\n\n开场设定：" + row["question"]}],
                              max_tokens=3000, temperature=1.0)
        data = parse_json(text) or {}
        turns = data.get("turns") or []
        out, history = [], []
        for i, t in enumerate(turns[:6], 1):
            q, d, rp = (str(t.get(k) or "").strip() for k in ("user", "draft", "reply"))
            d = vs.flat_draft(d)  # r182: 「态度：/内容：」 drafts → the text speak() feeds the model
            if not (q and d and rp):
                continue
            cards, extra = _cards_for(q, "multiturn")
            out.append({"id": "%s.t%d" % (row["id"], i), "category": "multiturn",
                        "question": q, "draft": d, "reply": rp,
                        "card_block": vs.cards_text(cards, cfg["card_chars"], extra),
                        "history": vs.history_block(history, cfg["history_turns"]),
                        "usage": usage if i == 1 else {}})
            history += [{"role": "user", "content": q}, {"role": "assistant", "content": rp}]
        return out
    cards, extra = _cards_for(row["question"], row["category"])
    card_block = vs.cards_text(cards, cfg["card_chars"], extra)
    task = SAMPLE_TASK + (DEAR_NOTE if DEAR_RATE and random.random() < DEAR_RATE else "")
    user = "%s\n\n【对方的话】\n%s\n\n【原文卡片】\n%s" % (
        task, row["question"], card_block or "（无）")
    text, usage = ds_call([{"role": "system", "content": system},
                           {"role": "user", "content": user}], max_tokens=1500)
    data = parse_json(text) or {}
    draft, reply = str(data.get("draft") or "").strip(), str(data.get("reply") or "").strip()
    draft = vs.flat_draft(draft)  # r182: same draft text speak() feeds the voice model
    if not (draft and reply):
        return [{"id": row["id"], "category": row["category"], "question": row["question"],
                 "error": "bad_json", "usage": usage}]
    return [{"id": row["id"], "category": row["category"], "question": row["question"],
             "draft": draft, "reply": reply, "card_block": card_block, "history": "",
             "usage": usage}]


def gen_samples(run_dir, workers, limit=0):
    cfg = vs.load_config()
    qs = [json.loads(x) for x in (run_dir / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
    out_path = run_dir / "samples.jsonl"
    done = set()
    if out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            done.add(json.loads(line)["id"].split(".t")[0])
    todo = [q for q in qs if q["id"] not in done]
    if limit:
        todo = todo[:limit]
    log("[样本] 待生成 %d 题（已完成 %d）" % (len(todo), len(done)))
    lock = threading.Lock()
    stats = {"ok": 0, "err": 0, "tokens": 0}

    def work(row):
        if _STOP.is_set():
            return
        try:
            rows = make_sample(row, cfg) or []
        except BudgetStop as exc:
            log("[停止] 余额不足：%s" % exc)
            return
        except Exception as exc:  # noqa: BLE001
            rows = [{"id": row["id"], "category": row["category"],
                     "question": row["question"], "error": str(exc)[:200], "usage": {}}]
        with lock:
            with out_path.open("a", encoding="utf-8") as fh:
                for r in rows:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
                    stats["err" if r.get("error") else "ok"] += 1
                    stats["tokens"] += int((r.get("usage") or {}).get("total") or 0)
            n = stats["ok"] + stats["err"]
            if n % 20 == 0:
                log("[样本] ok=%d err=%d tokens=%d" % (stats["ok"], stats["err"], stats["tokens"]))

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(work, todo))
    log("[完成] ok=%d err=%d tokens=%d stop=%s" % (stats["ok"], stats["err"],
                                                   stats["tokens"], _STOP.is_set()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["questions", "samples"])
    ap.add_argument("--run", required=True)
    ap.add_argument("--plan", default="pilot", choices=sorted(PLANS))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--wait-offpeak", action="store_true")
    ap.add_argument("--allow-peak", action="store_true")
    ap.add_argument("--dear-rate", type=float, default=0.0,
                    help="这一比例的样本要求回复里自然称呼一次「亲爱的」")
    ap.add_argument("--format", choices=["paragraph", "points"], default="paragraph",
                    help="points: 12-18 §4 要点草稿 + 自由组织回复（v2）")
    args = ap.parse_args()
    global ALLOW_PEAK, DEAR_RATE, FORMAT
    FORMAT = args.format
    ALLOW_PEAK = args.allow_peak
    DEAR_RATE = args.dear_rate
    run_dir = OUT_ROOT / args.run
    run_dir.mkdir(parents=True, exist_ok=True)
    if not offpeak() and not args.allow_peak:
        if args.wait_offpeak:
            wait_offpeak()
        else:
            sys.exit("[停止] 当前是 DeepSeek 高峰时段；加 --wait-offpeak 等待或 --allow-peak 强制")
    if args.step == "questions":
        gen_questions(run_dir, PLANS[args.plan])
    else:
        gen_samples(run_dir, args.workers, args.limit)


if __name__ == "__main__":
    main()

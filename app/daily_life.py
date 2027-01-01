"""12-27：她的日常档案（data/阮梅日常.md），用户可以直接改。

「一向如此」只在日常话题给；「近来手边的事」按日期轮着取三件，他问起她在做什么才给，
说过的不再给，否则她句句都提。
问旧事或世界知识时给了，她会顺手往事实里添细节。「身世梗概」只在问到她本人、
又没有挑出旧事原句时给。文件缺了就什么都不给。
"""
import datetime
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = os.path.join(ROOT, "data", "阮梅日常.md")
ALWAYS, LATELY, PAST = "一向如此", "近来手边的事", "身世梗概"
_SOURCE_RE = re.compile(r"\s*（(?:官方|自拟)[^（）]*）\s*$")


def load(path=None):
    """{heading: [line, ...]}; read each time so an edit works at once."""
    try:
        with open(path or FILE, encoding="utf-8-sig") as handle:
            text = handle.read()
    except (OSError, UnicodeError):
        return {}
    out, head = {}, ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("## "):
            head = line[3:].strip()
        elif head and line.startswith("- "):
            item = _SOURCE_RE.sub("", line[2:].strip())
            if item:
                out.setdefault(head, []).append(item)
    return out


def lately(items, today=None, count=3):
    """``count`` items spread over the list; they move on every day."""
    if len(items) <= count:
        return list(items)
    day = (today or datetime.date.today()).toordinal()
    return [items[(day + k * len(items) // count) % len(items)] for k in range(count)]


# 「你会骑车吗」「你平时几点睡」 is about her habits even when a story card came along.
_HABIT_RE = re.compile(r"(?:你|您)(?:自己|也|都|还|平时|平常|一般|通常|现在|最近|近来|出门)*"
                       r"(?:会(?!不会忘|忘)|能|喜欢|爱|养|吃|喝|睡|几点|怎么认|认路|迷过?路|做饭|做菜|照镜子|讨厌|怕|出门|有朋友|有没有朋友)")
# He asks what she is at, or wants her to talk: only then the things at hand.
_NOW_RE = re.compile(r"忙|干嘛|干什么|干啥|做什么|在做|在弄|打算|最近|近来|这两天|这几天|迷上|烦心|无聊|"
                     r"讲点|说点|讲讲|聊点|陪我(?:说|聊)|怎么不理|有什么(?:新鲜|好玩|开心)")


def wanted(turn_kind, about_her, anchored, cards, question="", own_past=False):
    """(daily, past) for this turn."""
    if anchored:
        return False, False
    if _HABIT_RE.search(str(question or "")) and not own_past:
        return True, False
    story = any(c.get("kind") == "story_para" for c in cards or ())
    world = turn_kind in ("lore", "false_premise") and not about_her
    return not story and not world, bool(about_her)


def open_talk(question):
    """He asks what she likes, does or is at: she may talk; 「生日是哪天」 is a plain fact."""
    q = str(question or "")
    return bool(_HABIT_RE.search(q) or _NOW_RE.search(q) or re.search(r"喜欢|觉得|怎么看|想不想|愿意|爱好|兴趣|擅长", q))


def _told(item, said):
    """She already spoke of it: four characters in a row are the same."""
    return any(item[i:i + 4] in said for i in range(len(item) - 3)
               if not re.search(r"[，。、；：]", item[i:i + 4]))


# Pairs of characters that say nothing about which thing is meant.
_PLAIN_PAIRS = set("有一 一只 一盒 一排 一罐 一盆 一出 没有 不知 知道 怎么 好看 看它 在看 在试 至今 哪条 有几 几张 自己 当年 舍不 不得 "
                   "快用 用完 别的 总比 还没 它开 等它 听到 的香 条路 不出 出了 打算 一半".split())
_POINTED_RE = re.compile(r"(?:[那这的]|[株盆盒盘根罐排枝条])([\u4e00-\u9fff])")


def pointed_at(items, question):
    """12-31：他问「那株蕨怎么样了」，那一项当天没轮到，她就说「蕨我没在养」。他提到的都给她。"""
    q = re.sub(r"[^\u4e00-\u9fff]", " ", str(question or ""))
    pairs = {q[i:i + 2] for i in range(len(q) - 1) if " " not in q[i:i + 2]} - _PLAIN_PAIRS
    single = {c for c in _POINTED_RE.findall(q) if c not in "一不有在是了着的个些只我你他她它事人样时天"}
    return [x for x in items if any(p in x for p in pairs) or any(c in x for c in single)]


def block(daily=True, past=False, question="", said="", today=None, path=None):
    """The prompt section, or '' without a file. ``said``: her earlier replies."""
    life = load(path)
    parts = []
    if daily and life.get(ALWAYS):
        parts.append("\n".join("- " + x for x in life[ALWAYS]))
    if daily and life.get(LATELY) and _NOW_RE.search(str(question or "")):
        fresh = [x for x in lately(life[LATELY], today) if not _told(x, str(said or ""))]
        if fresh:
            parts.append("近来手边：\n" + "\n".join("- " + x for x in fresh))
    asked = [x for x in pointed_at(life.get(LATELY) or [], question) if daily and not any(x in p for p in parts)]
    if asked:
        parts.append("他问到的这一样，你手边有：\n" + "\n".join("- " + x for x in asked))
    if past and life.get(PAST):
        parts.append("你的身世，他问到才说：\n" + "\n".join("- " + x for x in life[PAST]))
    return "【你的日常】\n" + "\n".join(parts) if parts else ""

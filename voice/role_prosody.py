"""Conservative role tone routing. This does not synthesize breath or alter pitch."""
import re

def role_emotion(text, requested=None):
    # Only the established role presets are routed. Other voice presets are untouched.
    if requested not in (None, '', 'calm', 'warm', 'wry'):
        return requested
    raw = str(text or '')
    content = re.sub(r'[《「“][^》」”]*[》」”]', '', raw)
    if '```' in raw or re.search(r'去世|葬礼|丧亲|痛苦|受伤|危险|自杀|报错|错误|失败|权限|删除|命令|代码|诊断', content):
        return 'calm'
    playful = re.search(r'(?:要什么|想要什么|给你一点|给你一个)奖励|逗你而已|和之前一样.{0,6}奖励', content)
    negated = re.search(r'不.{0,3}奖励|没有奖励', content)
    if requested == 'wry' and (not playful or negated):
        return 'calm'
    if playful and not negated:
        return 'wry'
    if requested == 'warm' or re.search(r'晚安|好好休息|陪你坐一会|给你留.{0,8}(?:糕点|茶)', content):
        return 'warm'
    return 'calm'

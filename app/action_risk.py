"""How risky one tool call is, following the user's own list (2026-12-22).

normal     runs without asking in 「重要的审批」 mode
important  asks there: private data, deleting/overwriting files, installing,
           unknown commands, the phone, forgetting memories, files outside the
           working directory, closing programs or pressing keys
extreme    always asks and needs the safe word, even in 「不审批」 mode:
           messages/publishing to others, permanent deletion
forbidden  refused in every mode, no safe word helps: payments, reading or
           typing passwords and keys, touching the approval mechanism itself

Commands are judged by their text and by the scripts they name.  A program that
hides what it does cannot be recognised here.
"""
import os
import re

from office_tools import ensure_ext

NORMAL, IMPORTANT, EXTREME, FORBIDDEN = 'normal', 'important', 'extreme', 'forbidden'

_SELF_RE = re.compile(r'permissions\.local|agent_permissions|action_risk|/api/(?:approve|permissions)', re.I)

PAY_REASON = '涉及付款'
SECRET_REASON = '涉及密码或密钥'
# 密码学 and the like are coursework, not credentials.
_SECRET_WORDS = r'密码(?!学|算法|体制|技术|分析)|口令|密钥(?!交换|生成|分发|管理|协商)|验证码'
_SECRET_STORES = (r'model-api\.local|\bid_(?:rsa|dsa|ecdsa|ed25519)\b|[\\/]login data\b|[\\/]cookies\b'
                  r'|\bcmdkey\b|\bvaultcmd\b|key\s*=\s*clear|cryptunprotectdata|protecteddata\]?::unprotect|mimikatz')
# A path whose content is a password, key or sign-in token.
_SECRET_RE = re.compile(
    _SECRET_WORDS + '|' + _SECRET_STORES + r'|\.(?:pem|pfx|p12|kdbx|ppk|key)$|(?:^|[\\/])\.env(?:\.|$)'
    r'|(?:^|[\\/_.\-\s])(?:credentials?|passwords?|passwd|secrets?|tokens?|api[_-]?keys?)(?=[._\-\s]|$)', re.I)
# The same thing inside a command or script, where bare "token" or "password"
# is usually only an option or variable name.
_SECRET_CMD_RE = re.compile(
    _SECRET_WORDS + '|' + _SECRET_STORES + r'|\.(?:pem|pfx|p12|kdbx|ppk)\b|(?<![\w.)\]])\.env\b(?!\s*[(=])'
    r'|\b(?:credentials?|passwords?|passwd|secrets?|tokens?|api[_-]?keys?)\.(?:txt|json|ya?ml|ini|cfg|toml|csv|xlsx?|docx?|md|db|dat)\b'
    r'|(?:%|\$env:|getenv\s*\(\s*[\'"]|environ\W{1,8}(?:get\W{1,4})?)\w*(?:password|passwd|secret|token|api_?key)', re.I)
_ACCOUNT_RE = re.compile(r'账号|(?:^|[\\/_.\-\s])env(?=[._\-\s]|$)', re.I)
# Windows in which a key press could enter a password or pay.
_SECRET_WINDOW_RE = re.compile(_SECRET_WORDS + r'|登录|登陆|凭据|windows 安全|\b(?:log ?in|sign ?in|password|credential|windows security|bitwarden|1password|keepass\w*)\b', re.I)
_CHAT_RE = re.compile(
    r'wechat files|xwechat_files|tencent files|msgattach|[\\/]user data(?:[\\/]|$)|[\\/]history(?:$|[\\/.])'
    r'|聊天记录|浏览记录', re.I)
_PERSONAL_DIRS = ('desktop', 'documents', 'pictures', 'downloads', 'videos', 'music', 'onedrive',
                  '桌面', '文档', '图片', '下载', '视频', '音乐')

_SHELL_DELETE_RE = re.compile(
    r'(?<![\w\-./\\])(?:del|erase|rd|rmdir|rm|ri|unlink|shred|sdelete(?:64)?)(?:\.exe)?(?=\s|$)'
    r'|remove-item|clear-recyclebin|clear-content|format-volume|clear-disk|\bformat(?:\.com)?\s+[a-z]:|diskpart|mkfs'
    r'|cipher\s+/w|vssadmin\s+delete|robocopy\b.*/(?:mir|purge|move|mov)\b|\bfind\b.*\s-delete\b'
    r'|git\s+clean|git\s+reset\s+--hard|io\.(?:file|directory)\]::delete'
    # The Delete method of any object, the registry, WMI, and short aliases
    # (those only where a command starts, they are ordinary words elsewhere).
    r'|(?:\.|::)\s*[\'"]?delete(?:subkey(?:tree)?|value|key|file|directory|folder)?[\'"]?\s*\('
    r'|(?:foreach-object|%|\bforeach)\s+(?:-m\w*[\s:]+)?[\'"]?delete\b|-methodname[\s:]+[\'"]?delete\b'
    r'|\breg(?:\.exe)?[\'"]?\s+delete\b|clear-item|remove-(?:ciminstance|wmiobject|partition)|\bwmic\b.*\sdelete\b'
    r'|(?:^|[|;&{(\n])\s*(?:rp|clp|cli|clc)(?=\s)'
    r'|\brclone(?:\.exe)?\s[^|;&\n]*?\b(?:delete|deletefile|purge)\s|\b(?:aws\s+s3|gsutil|azcopy)\s[^|;&\n]*?\b(?:rm|rb|remove)\s', re.I | re.S)
_CODE_DELETE_RE = re.compile(
    r'os\.(?:remove|unlink|rmdir|removedirs)|shutil\.rmtree|\.unlink\s*\(|\.rmdir\s*\(|rimraf'
    r'|(?:unlink|rm|rmdir)(?:sync)?\s*\(|deletefile|deletefolder'
    r'|\bdelete(?:key(?:ex)?|value|subkey(?:tree)?)\s*\(', re.I)
_SEND_RE = re.compile(
    r'send-mailmessage|smtplib|\bsmtp\b|sendmail|mailto:|webhook'
    # PowerShell accepts -Me, -Met ... and -Method:Post; curl and wget are aliases there.
    r'|(?:invoke-webrequest|invoke-restmethod|\b(?:iwr|irm|curl|wget)\b).*\s-(?:me[a-z]*|custommethod|cu[a-z]*)[\s:]+[\'"]?(?:post|put|patch|delete)\b'
    r'|(?:invoke-webrequest|invoke-restmethod|\b(?:iwr|irm|curl|wget)\b).*\s-(?:inf[a-z]*|form)[\s:]'
    r'|\bwget(?:\.exe)?\b.*\s--(?:post-(?:data|file)|body-(?:data|file)|method[\s=]+[\'"]?(?:post|put|patch|delete))'
    r'|\.\s*[\'"]?upload(?:string|file|data|values)(?:taskasync|async)?[\'"]?\s*\(|(?<!:)\.openwrite(?:taskasync|async)?\s*\(\s*[\'"]?(?:http|ftp|\$u)'
    r'|start-bitstransfer\b[^;|]*?\s-(?:t[a-z]*[\s:]+[\'"]?upload|d[a-z]*[\s:]+[\'"]?https?:)|\bbitsadmin\b.*/upload'
    r'|\.(?:post|put|patch|delete)(?:asjson)?async\s*\(|httpmethod\]?(?:::|\.)\s*(?:post|put|patch|delete)\b|smtpclient|net\.mail\b'
    r'|\.(?:open|request)\s*\(\s*[\'"](?:post|put|patch|delete)\b|\b(?:pscp|psftp)(?:\.exe)?\s'
    r'|(?:requests|httpx|session|axios)\.(?:post|put|patch|delete)\s*\(|method\s*[=:]\s*[\'"](?:post|put|patch|delete)'
    r'|urlopen\s*\([^)]*data\s*=|git\s+push|(?:npm|yarn|pnpm)\s+publish|twine\s+upload'
    r'|\bgh\s+(?:pr|issue|release|repo|gist|api)\s+(?!list|view|status|diff)|\b(?:scp|sftp|rsync|ftp)(?:\.exe)?\s', re.I | re.S)
# curl flags are case sensitive: -f means fail, -F uploads a form.
_CURL_SEND_RE = re.compile(
    r'\bcurl(?:\.exe)?\b.*\s(?:-[a-zA-Z]*[dFT]|--data\S*|--form\S*|--json|--upload-file|(?:-X|--request)[\s=]*[\'"]?(?:POST|PUT|PATCH|DELETE))(?=[\s=\'"]|$)', re.S)
_ARG = r'(?:"[^"]*"|\'[^\']*\'|[^\s"\'|;&]+)'
# Cloud copy tools: only when the last place named is the remote one (a drive is one letter).
_CLOUD_SEND_RE = re.compile(
    r'\brclone(?:\.exe)?\s[^|;&\n]*?\b(?:copy|copyto|sync|bisync|move|moveto)\s+(?:-\S+\s+)*' + _ARG + r'\s+(?:-\S+\s+)*["\']?[\w-]{2,}:'
    r'|\brclone(?:\.exe)?\s[^|;&\n]*?\brcat\s|\baws\s+s3\s+(?:cp|mv|sync)\s+(?:--\S+\s+)*' + _ARG + r'\s+(?:--\S+\s+)*["\']?s3://'
    r'|\bgsutil\s[^|;&\n]*?\b(?:cp|mv|rsync)\s+(?:-\S+\s+)*' + _ARG + r'\s+["\']?gs://|\bazcopy(?:\.exe)?\s+(?:copy|cp|sync)\s+["\']?(?!https?:)' + _ARG + r'\s+["\']?https?:', re.I)
# Only a whole command that shows one help page; anything after it is judged as usual.
_HELP_RE = re.compile(r'\s*(?:get-help|help|man)\s+[\w-]+(?:[ \t]+-(?:full|detailed|examples|online))?\s*', re.I)
_PAY_RE = re.compile(r'付款|支付|转账|下单|收银台|alipay|wxpay|paypal', re.I)
_HIDDEN_RE = re.compile(r'\s-e(?:nc|ncodedcommand|c)?\s+[A-Za-z0-9+/=]{16,}|frombase64string|b64decode|certutil\b.*-decode', re.I | re.S)
_SCRIPT_RE = re.compile(r'"([^"]+\.(?:py|pyw|ps1|bat|cmd|js|mjs|cjs|vbs|sh))"|\'([^\']+\.(?:py|pyw|ps1|bat|cmd|js|mjs|cjs|vbs|sh))\''
                        r'|([^\s"\'|&;<>]+\.(?:py|pyw|ps1|bat|cmd|js|mjs|cjs|vbs|sh))(?=$|[\s"\'|&;<>])', re.I)
_CODE_EXT = ('.py', '.pyw', '.js', '.mjs', '.cjs', '.vbs')

_PHONE_EXTREME_RE = re.compile(
    r'\brm\b|\bpm\s+(?:uninstall|clear)|\bcontent\s+(?:delete|insert|update)|sendto|action\.(?:send|call)'
    r'|\bservice\s+call\b|\binput\b|wipe|factory|\bformat\b|mkfs', re.I)
# Enter can send, submit or pay in any window whose purpose is unknown.
_ENTER_SAFE_RE = re.compile(r'qq\s*音乐|qqmusic|剪映|jianying|记事本|notepad|word|excel|powerpoint|wps|计算器|calculator|播放器|资源管理器', re.I)

_OUTPUT_EXT = {'make_docx': '.docx', 'make_report': '.docx', 'make_pptx': '.pptx', 'make_xlsx': '.xlsx', 'make_dayplan': '.xlsx'}


def _refused(text):
    """Why this command or script text is refused outright, or ''."""
    if _SELF_RE.search(text):
        return '不能改动审批设置'
    if _PAY_RE.search(text):
        return PAY_REASON
    return SECRET_REASON if _SECRET_CMD_RE.search(text) else ''


def window_refused(title):
    """Why no key may be pressed in a window with this title, or ''."""
    title = str(title or '')
    if _PAY_RE.search(title):
        return PAY_REASON
    return SECRET_REASON if _SECRET_WINDOW_RE.search(title) else ''


def _scripts(text, workdir):
    for match in _SCRIPT_RE.finditer(text):
        path = os.path.join(workdir, next(g for g in match.groups() if g))
        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as handle:
                yield path, handle.read(400_000)
        except OSError:
            continue


def _extreme(text, code=False):
    if not code and _HELP_RE.fullmatch(text):
        return ''
    if not code and re.search('[`^]', text):
        # ` and ^ only escape or continue a line: Remove`-Item, r^d.
        plain = _extreme(re.sub('[`^]', '', re.sub(r'[`^]\r?\n', ' ', text)))
        if plain:
            return plain
        text = re.sub('[`^]', ' ', text)
    # `del x` and `rm` are ordinary words in code; look for the calls.
    if _CODE_DELETE_RE.search(text) or (not code and _SHELL_DELETE_RE.search(text)):
        return '永久删除，不进回收站'
    if _SEND_RE.search(text) or _CURL_SEND_RE.search(text) or not code and _CLOUD_SEND_RE.search(text):
        return '向外发送或发布内容'
    if not code and _HIDDEN_RE.search(text):
        return '命令内容被编码过，看不出会做什么'
    return ''


def _command_risk(command, workdir):
    text = str(command or '')
    scripts = list(_scripts(text, workdir))
    # Refusals first: nothing else in the command may turn one into a question.
    for where, body in [('', text)] + [('脚本：', body) for _, body in scripts]:
        reason = _refused(body)
        if reason:
            return FORBIDDEN, where + reason
    reason = _extreme(text)
    if reason:
        return EXTREME, reason
    for path, body in scripts:
        reason = _extreme(body, os.path.splitext(path)[1].lower() in _CODE_EXT)
        if reason:
            return EXTREME, '脚本：' + reason
    return None


def _strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str):
        yield value


def _private(path):
    if _ACCOUNT_RE.search(path):
        return '涉及隐私：账号信息'
    if _CHAT_RE.search(path):
        return '涉及隐私：聊天或浏览记录'
    return ''


def _personal(path):
    home = os.path.realpath(os.path.expanduser('~'))
    try:
        parts = os.path.relpath(path, home).lower().split(os.sep)
    except ValueError:
        return False
    return parts[0] in _PERSONAL_DIRS


def _paths(name, args):
    """[(path as given, is it written to)] for one call."""
    out = []
    if name == 'edit_video':
        out += [(p.strip(), False) for p in re.split(r'[|;]', str(args.get('input') or '')) if p.strip()]
        target = str(args.get('output') or '').strip()
        if target:
            action = str(args.get('action') or '').strip().lower()
            if action == 'to_gif':
                target = ensure_ext(target, '.gif')
            elif action == 'extract_audio':
                target += '' if os.path.splitext(target)[1] else '.m4a'
            else:
                target = ensure_ext(target, '.mp4')
            out.append((target, True))
        return out
    if name == 'beat_video':
        given = args.get('materials') if isinstance(args.get('materials'), list) else [args.get('materials')]
        return [(str(p), False) for p in given + [args.get('music')] if p]
    if name in _OUTPUT_EXT:
        target = str(args.get('path') or ('日常规划.xlsx' if name == 'make_dayplan' else '')).strip()
        return [(ensure_ext(target, _OUTPUT_EXT[name]), True)] if target else []
    for key in ('path', 'output', 'output_path'):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            out.append((value, name == 'write_file' or key != 'path'))
    return out


def assess(name, args, workdir, high_risk_command):
    """(level, reason shown to the user) for one tool call."""
    args = args if isinstance(args, dict) else {}
    if name == 'run_cmd':
        risk = _command_risk(args.get('command'), workdir)
        if risk:
            return risk
        return (IMPORTANT, '陌生命令') if high_risk_command(args.get('command')) else (NORMAL, '')
    located = _paths(name, args)
    if any(_SELF_RE.search(path) for path, _ in located):
        return FORBIDDEN, '不能改动审批设置'
    if name == 'write_file' and os.path.splitext(str(args.get('path') or ''))[1].lower() in (
            '.py', '.pyw', '.ps1', '.bat', '.cmd', '.js', '.mjs', '.cjs', '.vbs', '.sh') \
            and _SELF_RE.search(str(args.get('content') or '')):
        return FORBIDDEN, '不能改动审批设置'
    # Deleting such a file reveals nothing, so that stays an ordinary question.
    if name != 'delete_file' and any(_SECRET_RE.search(text) for path, _ in located
                                     for text in (path, os.path.realpath(os.path.join(workdir, path)))):
        return FORBIDDEN, SECRET_REASON

    if name in ('android', 'phone', 'adb'):
        action = str(args.get('action') or '').strip().lower()
        if action in ('devices', 'status', 'list'):
            return NORMAL, ''
        for text in _strings(args):
            if _PAY_RE.search(text):
                return FORBIDDEN, PAY_REASON
            if _SECRET_RE.search(text) or _SECRET_CMD_RE.search(text):
                return FORBIDDEN, SECRET_REASON
            if action == 'shell' and re.search(r'\binput\b.*\btext\b', text, re.I | re.S):
                return FORBIDDEN, '在手机上代你输入文字，分不清是不是密码'
        if action == 'shell' and any(_PHONE_EXTREME_RE.search(s) for s in _strings(args)):
            return EXTREME, '在手机上删除、发送或点按'
        return IMPORTANT, '操作手机' + ('（屏幕内容可能涉及隐私）' if action == 'screenshot' else '')

    if name == 'app':
        action = str(args.get('action') or '').strip().lower()
        if action in ('press', 'keys', '按键'):
            keys = str(args.get('keys') or '').lower().split()
            window = '%s %s' % (args.get('title') or '', args.get('name') or '')
            refused = window_refused(window)
            if refused:
                return FORBIDDEN, refused
            if sum(len(k) == 1 and k.isalnum() for k in keys) >= 4:
                return FORBIDDEN, '逐个按字母或数字，分不清是不是在输密码'
            if 'shift+delete' in keys:
                return EXTREME, '永久删除，不进回收站'
            sends = any('enter' in k.split('+') or k == 'alt+s' for k in keys)
            if sends and not _ENTER_SAFE_RE.search(window):
                return EXTREME, '在这个窗口按回车可能会发送或提交内容'
            return IMPORTANT, '替你按键'
        if action in ('close', '关闭'):
            return IMPORTANT, '关闭程序，没保存的内容可能丢失'
        return NORMAL, ''

    if name == 'install_app':
        if str(args.get('action') or 'search').strip().lower() == 'search':
            return NORMAL, ''
        return IMPORTANT, '安装软件'
    if name == 'forget':
        return IMPORTANT, '删除记忆'
    if name == 'delete_file':
        return IMPORTANT, '删除文件（移到回收站）'

    if name == 'beat_video':
        return IMPORTANT, '读取你给的素材，并在剪映里新建一个工程（不动已有的工程）'
    root = os.path.realpath(workdir)
    for given, written in located:
        path = os.path.realpath(os.path.join(workdir, given))
        private = '' if written else _private(path)
        if private:
            return IMPORTANT, private
        if written and os.path.exists(path):
            return IMPORTANT, '覆盖已有文件'
        try:
            outside = os.path.normcase(os.path.commonpath([path, root])) != os.path.normcase(root)
        except ValueError:
            outside = True
        if outside:
            if written:
                return IMPORTANT, '在工作目录以外新建文件'
            return IMPORTANT, '涉及隐私：你的个人文件' if _personal(path) else '读取工作目录以外的内容'
    return NORMAL, ''

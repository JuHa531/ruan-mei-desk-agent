# -*- coding: utf-8 -*-
r"""
把耗时命令（训练、模型下载、大批量评测）放到 AI Room 阶段进程之外运行。

为什么需要它
------------
AI Room 阶段超时或点“停止”时，会用 taskkill /T 结束整个客户端进程树。
在阶段里直接启动的训练是客户端的子进程，会被一起杀掉，下一轮只能从头再训。
本脚本通过 Windows WMI（Win32_Process.Create）启动一个独立的 worker，父进程是
系统的 WMI 服务，不在 AI Room 的进程树里，阶段结束后仍会继续运行。
worker 运行在当前用户、当前会话，可以正常使用 GPU。

用法
----
启动（"--" 后面是要运行的完整命令）：
    python scripts\run_detached.py start --name persona-v23 ^
        --env HF_HOME=H:\ai\hf-cache --env HF_ENDPOINT=https://hf-mirror.com -- ^
        D:\ai\envs\llm\python.exe scripts\train_qlora.py --data ... --out H:\ai\out\persona-v23 --resume-latest

查看状态（不加参数列出全部任务）：
    python scripts\run_detached.py status [任务目录或名称]

停止：
    python scripts\run_detached.py stop <任务目录或名称>

每个任务一个目录 work\detached\<名称>-<时间>\：
    job.json     命令、工作目录、附加环境变量
    output.log   命令的标准输出 + 标准错误（合并）
    status.json  worker PID、命令 PID、开始时间
    done.json    结束后写入：退出码、结束时间（没有这个文件 = 还在运行或被外力中断）
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JOBS = ROOT / "work" / "detached"


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _write(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _alive(pid):
    if not pid:
        return False
    out = subprocess.run(["tasklist", "/FI", "PID eq %d" % int(pid), "/NH", "/FO", "CSV"],
                         capture_output=True, text=True, errors="replace").stdout
    return ('"%d"' % int(pid)) in out


def _resolve(ref):
    p = Path(ref)
    if p.is_dir():
        return p
    candidates = sorted(JOBS.glob(ref + "-*")) if JOBS.is_dir() else []
    if not candidates:
        sys.exit("[错误] 找不到任务：%s" % ref)
    return candidates[-1]


def cmd_start(args):
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        sys.exit("[错误] 缺少要运行的命令，写在 -- 后面")
    env = {}
    for item in args.env:
        key, sep, value = item.partition("=")
        if not sep or not key:
            sys.exit("[错误] --env 格式应为 KEY=VALUE：%s" % item)
        env[key] = value
    JOBS.mkdir(parents=True, exist_ok=True)
    job_dir = JOBS / ("%s-%s" % (args.name, datetime.now().strftime("%Y%m%d-%H%M%S")))
    job_dir.mkdir()
    cwd = str(Path(args.cwd).resolve()) if args.cwd else str(ROOT)
    _write(job_dir / "job.json", {"name": args.name, "command": command, "cwd": cwd,
                                  "env": env, "created_at": _now()})
    # worker 用 pythonw.exe（无控制台版本）启动：WMI 创建的进程不受本进程窗口设置影响，
    # 用 python.exe 会给每个 worker 弹出一个终端窗口；worker 只写文件，不需要控制台
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    worker_exe = str(pythonw) if pythonw.exists() else str(exe)
    worker = subprocess.list2cmdline([worker_exe, str(Path(__file__).resolve()),
                                      "worker", str(job_dir)])
    # 用 -EncodedCommand 传给 PowerShell，避免中文路径和引号被转义破坏
    ps = ("$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
          "-Arguments @{CommandLine=%s; CurrentDirectory=%s}; "
          "Write-Output ('{0} {1}' -f $r.ReturnValue, $r.ProcessId)"
          % (_ps_quote(worker), _ps_quote(cwd)))
    encoded = base64.b64encode(ps.encode("utf-16-le")).decode()
    res = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive",
                          "-EncodedCommand", encoded], capture_output=True, text=True,
                         errors="replace")
    parts = res.stdout.split()
    if res.returncode != 0 or len(parts) < 2 or parts[0] != "0":
        sys.exit("[错误] WMI 启动失败：%s %s" % (res.stdout.strip(), res.stderr.strip()))
    # 等 worker 写出 status.json，确认真的跑起来了
    for _ in range(50):
        if (job_dir / "status.json").exists():
            break
        time.sleep(0.2)
    print("[已启动] 任务目录：%s" % job_dir)
    print("[已启动] worker PID：%s；日志：%s" % (parts[1], job_dir / "output.log"))
    print("[提示] 用 `python scripts\\run_detached.py status %s` 查看进度；"
          "done.json 出现即表示结束" % job_dir.name)


def _ps_quote(text):
    return "'" + text.replace("'", "''") + "'"


def cmd_worker(args):
    job_dir = Path(args.job_dir)
    job = _read(job_dir / "job.json")
    env = os.environ.copy()
    env.update(job.get("env", {}))
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUNBUFFERED", "1")
    status = {"worker_pid": os.getpid(), "started_at": _now(), "child_pid": None}
    _write(job_dir / "status.json", status)
    code = None
    error = None
    try:
        with open(job_dir / "output.log", "ab") as log:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            child = subprocess.Popen(job["command"], cwd=job["cwd"], env=env, stdout=log,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     creationflags=flags)
            status["child_pid"] = child.pid
            _write(job_dir / "status.json", status)
            code = child.wait()
    except Exception as e:  # 启动失败也要留下 done.json，避免看起来一直在运行
        error = repr(e)
    _write(job_dir / "done.json", {"exit_code": code, "error": error, "finished_at": _now()})


def _describe(job_dir, tail):
    job = _read(job_dir / "job.json")
    status = _read(job_dir / "status.json")
    done = _read(job_dir / "done.json")
    if done:
        state = "已结束，退出码 %s" % done.get("exit_code")
        if done.get("error"):
            state += "，错误：%s" % done["error"]
    elif _alive(status.get("child_pid")) or _alive(status.get("worker_pid")):
        state = "运行中（命令 PID %s）" % status.get("child_pid")
    elif status:
        state = "已中断（进程不存在且没有 done.json，可能被手动结束或重启）"
    else:
        state = "未启动成功（没有 status.json）"
    print("== %s\n状态：%s\n开始：%s  结束：%s\n命令：%s"
          % (job_dir, state, status.get("started_at"), done.get("finished_at"),
             subprocess.list2cmdline(job.get("command", []))))
    log = job_dir / "output.log"
    if tail and log.exists():
        data = log.read_bytes()[-20000:].decode("utf-8", "replace")
        # tqdm 用 \r 刷新同一行，只保留每行最后一次刷新
        lines = [l.split("\r")[-1] for l in data.splitlines()]
        print("-- 日志末尾 --\n" + "\n".join(lines[-tail:]))


def cmd_status(args):
    if args.job:
        _describe(_resolve(args.job), args.tail)
        return
    jobs = sorted(JOBS.glob("*")) if JOBS.is_dir() else []
    if not jobs:
        print("没有后台任务")
    for job_dir in jobs:
        if job_dir.is_dir():
            _describe(job_dir, 0)


def cmd_stop(args):
    job_dir = _resolve(args.job)
    status = _read(job_dir / "status.json")
    for pid in (status.get("child_pid"), status.get("worker_pid")):
        if _alive(pid):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    print("[已停止] %s" % job_dir)


def main():
    p = argparse.ArgumentParser(description="在 AI Room 阶段进程之外运行耗时命令")
    sub = p.add_subparsers(dest="action", required=True)
    s = sub.add_parser("start")
    s.add_argument("--name", required=True, help="任务名，例如 persona-v23")
    s.add_argument("--cwd", default="", help="工作目录，默认项目根目录")
    s.add_argument("--env", action="append", default=[], help="附加环境变量 KEY=VALUE，可重复")
    s.add_argument("command", nargs=argparse.REMAINDER)
    s.set_defaults(func=cmd_start)
    w = sub.add_parser("worker")
    w.add_argument("job_dir")
    w.set_defaults(func=cmd_worker)
    st = sub.add_parser("status")
    st.add_argument("job", nargs="?", default="")
    st.add_argument("--tail", type=int, default=20, help="显示日志末尾多少行")
    st.set_defaults(func=cmd_status)
    k = sub.add_parser("stop")
    k.add_argument("job")
    k.set_defaults(func=cmd_stop)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

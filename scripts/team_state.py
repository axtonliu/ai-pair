#!/usr/bin/env python3
"""Agent Teams 状态落盘：init/update/show 持久化团队轮次、阶段、审查队列。

Agent Teams 模式无任何原生落盘，会话压缩/中断即丢进度。本模块把团队状态
原子写入目标项目目录下的 .ai-pair/team-state.json，新会话可先 show 读取
状态再按 phase 续跑。仅标准库；核心构造/更新为纯函数。参数面见 --help。
"""

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

STATE_VERSION = 1
TEAM_TYPES = ("dev", "content", "debate")
REVIEW_STATUSES = ("pending", "running", "done", "failed")
SET_KEYS = ("team_type", "round", "phase")


class StateError(Exception):
    """状态文件相关错误（不存在、已存在、损坏、非法参数）。"""


def _now():
    return datetime.now().isoformat(timespec="seconds")


def new_state(team_type, phase="created", round_=0):
    """构造初始状态字典。"""
    if team_type not in TEAM_TYPES:
        raise StateError(f"非法 team_type: {team_type}（可选 {'/'.join(TEAM_TYPES)}）")
    return {
        "version": STATE_VERSION,
        "team_type": team_type,
        "round": round_,
        "phase": phase,
        "tasks": [],
        "reviews": [],
        "history": [],
        "updated_at": _now(),
    }


def apply_set(state, key, value):
    """设置顶层标量字段（team_type/round/phase；round 转 int）。"""
    if key not in SET_KEYS:
        raise StateError(f"不支持的字段: {key}（只能设 {'/'.join(SET_KEYS)}）")
    if key == "round":
        try:
            value = int(value)
        except ValueError:
            raise StateError(f"round 必须是整数: {value!r}")
    if key == "team_type" and value not in TEAM_TYPES:
        raise StateError(f"非法 team_type: {value}（可选 {'/'.join(TEAM_TYPES)}）")
    state[key] = value
    return state


def add_task(state, task_id, desc, status="pending"):
    """追加任务；同 id 已存在则报错。"""
    if any(t["id"] == task_id for t in state["tasks"]):
        raise StateError(f"任务已存在: {task_id}")
    state["tasks"].append({"id": task_id, "desc": desc, "status": status})
    return state


def set_task(state, task_id, status):
    """更新已存在任务的状态；不存在则报错。"""
    for t in state["tasks"]:
        if t["id"] == task_id:
            t["status"] = status
            return state
    raise StateError(f"任务不存在: {task_id}")


def add_review(state, reviewer, status="pending", findings_file=None):
    """登记审查槽；同 reviewer 已登记则报错。"""
    if status not in REVIEW_STATUSES:
        raise StateError(f"非法审查状态: {status}（可选 {'/'.join(REVIEW_STATUSES)}）")
    if any(r["reviewer"] == reviewer for r in state["reviews"]):
        raise StateError(f"审查者已登记: {reviewer}")
    state["reviews"].append({"reviewer": reviewer, "status": status, "findings_file": findings_file})
    return state


def set_review(state, reviewer, status=None, findings_file=None):
    """更新已登记审查槽的状态/findings_file；未登记则报错。"""
    if status is not None and status not in REVIEW_STATUSES:
        raise StateError(f"非法审查状态: {status}（可选 {'/'.join(REVIEW_STATUSES)}）")
    for r in state["reviews"]:
        if r["reviewer"] == reviewer:
            if status is not None:
                r["status"] = status
            if findings_file is not None:
                r["findings_file"] = findings_file
            return state
    raise StateError(f"审查者未登记: {reviewer}（先用 --add-review）")


def log_event(state, event):
    """追加一条带时间戳的历史事件。"""
    state["history"].append({"ts": _now(), "event": event})
    return state


def render_show(state):
    """人类可读地渲染当前轮次/阶段/未完成项。"""
    lines = [
        f"团队类型: {state.get('team_type', '?')}",
        f"当前轮次: {state.get('round', '?')}",
        f"当前阶段: {state.get('phase', '?')}",
        f"更新时间: {state.get('updated_at', '?')}",
    ]
    tasks = state.get("tasks", [])
    open_tasks = [t for t in tasks if t.get("status") != "done"]
    lines.append(f"\n任务（共 {len(tasks)}，未完成 {len(open_tasks)}）:")
    for t in tasks:
        mark = "✓" if t.get("status") == "done" else "·"
        lines.append(f"  {mark} [{t.get('status')}] {t.get('id')}: {t.get('desc')}")
    reviews = state.get("reviews", [])
    open_reviews = [r for r in reviews if r.get("status") not in ("done", "failed")]
    lines.append(f"\n审查（共 {len(reviews)}，进行中 {len(open_reviews)}）:")
    for r in reviews:
        lines.append(f"  [{r.get('status')}] {r.get('reviewer')} → {r.get('findings_file') or '-'}")
    history = state.get("history", [])
    if history:
        lines.append("\n最近事件:")
        lines.extend(f"  {h.get('ts')}  {h.get('event')}" for h in history[-5:])
    return "\n".join(lines)


def load_state(path):
    """读取状态文件；不存在或 JSON 损坏时抛 StateError（附修复指引）。"""
    p = Path(path)
    if not p.exists():
        raise StateError(f"状态文件不存在: {path}（先用 init 创建）")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise StateError(
            f"状态文件损坏（非法 JSON）: {path}\n"
            f"  解析错误: {e}\n"
            f"  修复建议: 手动修正该 JSON，或删除后重新 init（会丢历史）。"
        ) from e


def atomic_write(path, state):
    """原子写：临时文件 + os.replace，模拟中断也不会留半个文件。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(state, indent=2, ensure_ascii=False) + "\n"
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".team-state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, str(p))
    except BaseException:
        try:  # 失败时清理临时文件，绝不在目标路径留半个文件
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _split_pair(raw, parts=2):
    """把 'A::B'（或 A::B::C）拆成固定段数，段数不足则报错。"""
    bits = raw.split("::", parts - 1)
    if len(bits) < parts:
        raise StateError(f"格式应为 {'::'.join(['X'] * parts)}，收到: {raw!r}")
    return bits


def cmd_init(args):
    if Path(args.state_file).exists() and not args.force:
        raise StateError(f"状态文件已存在（用 --force 覆盖）: {args.state_file}")
    state = new_state(args.team_type, phase=args.phase, round_=args.round)
    log_event(state, f"init team_type={args.team_type} phase={args.phase}")
    atomic_write(args.state_file, state)
    print(f"已创建团队状态: {args.state_file}")
    print(render_show(state))


def cmd_update(args):
    state = load_state(args.state_file)
    changed = False
    for pair in args.set or []:
        if "=" not in pair:
            raise StateError(f"--set 格式应为 key=value，收到: {pair!r}")
        key, value = pair.split("=", 1)
        apply_set(state, key, value)
        changed = True
    for raw in args.add_task or []:
        add_task(state, *_split_pair(raw))
        changed = True
    for raw in args.set_task or []:
        set_task(state, *_split_pair(raw))
        changed = True
    for reviewer in args.add_review or []:
        add_review(state, reviewer)
        changed = True
    for raw in args.set_review or []:
        bits = raw.split("::", 2)
        status = bits[1] if len(bits) > 1 and bits[1] else None
        findings_file = bits[2] if len(bits) > 2 and bits[2] else None
        set_review(state, bits[0], status=status, findings_file=findings_file)
        changed = True
    for event in args.log_event or []:
        log_event(state, event)
        changed = True
    if not changed:
        raise StateError(
            "update 未指定任何修改"
            "（--set/--add-task/--set-task/--add-review/--set-review/--log-event）"
        )
    state["updated_at"] = _now()
    atomic_write(args.state_file, state)
    print(f"已更新团队状态: {args.state_file}")
    print(render_show(state))


def cmd_show(args):
    print(render_show(load_state(args.state_file)))


def build_parser():
    parser = argparse.ArgumentParser(description="Agent Teams 状态落盘（init/update/show）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="创建团队状态文件")
    p_init.add_argument("--state-file", required=True, help="状态文件路径（约定 <项目>/.ai-pair/team-state.json）")
    p_init.add_argument("--team-type", required=True, choices=TEAM_TYPES)
    p_init.add_argument("--phase", default="created", help="初始阶段")
    p_init.add_argument("--round", type=int, default=0, help="初始轮次")
    p_init.add_argument("--force", action="store_true", help="已存在时覆盖")
    p_init.set_defaults(func=cmd_init)

    p_update = sub.add_parser("update", help="增量更新状态")
    p_update.add_argument("--state-file", required=True)
    p_update.add_argument("--set", action="append", metavar="KEY=VALUE", help="设 team_type/round/phase")
    p_update.add_argument("--add-task", action="append", metavar="ID::DESC")
    p_update.add_argument("--set-task", action="append", metavar="ID::STATUS")
    p_update.add_argument("--add-review", action="append", metavar="REVIEWER")
    p_update.add_argument("--set-review", action="append", metavar="REVIEWER::STATUS[::FILE]")
    p_update.add_argument("--log-event", action="append", metavar="TEXT")
    p_update.set_defaults(func=cmd_update)

    p_show = sub.add_parser("show", help="打印当前状态")
    p_show.add_argument("--state-file", required=True)
    p_show.set_defaults(func=cmd_show)

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except StateError as e:
        print(f"错误: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Example: ask about a Linux PC. Checks run; changes only print the command they would use.

    export HARNESS_URL=http://127.0.0.1:8080/v1 HARNESS_MODEL=your-model
    python examples/linux_tools.py
"""
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from small_model_harness import Action, ChatClient, Clarify, ModelError, Router, Session

UNIT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_@.:+-]{0,120}")


def sh(*args):
    """Argument lists only. No text ever reaches a shell."""
    done = subprocess.run(args, capture_output=True, text=True, timeout=20)
    lines = (done.stdout or done.stderr).strip().splitlines()
    return "\n".join(lines[:25])


def unit(name):
    if not UNIT.fullmatch(name):
        raise ValueError("That is not a valid service name.")
    return name


def preview(verb):
    return lambda name: f"Would run: systemctl {verb} {unit(name)}"


ACTIONS = [
    Action("memory", "ram_usage_by_process", r"ram|memory|swap",
           lambda: sh("ps", "-eo", "pid,comm,rss,%mem", "--sort=-rss")),
    Action("cpu", "cpu_load", r"cpu|processor|load|busy|cores?",
           lambda: sh("ps", "-eo", "pid,comm,%cpu", "--sort=-pcpu")),
    Action("disk", "free_disk_space", r"disks?|storage|drives?|space|filesystems?",
           lambda: sh("df", "-h", "-x", "tmpfs", "-x", "devtmpfs")),
    Action("uptime", "uptime_since_boot", r"uptime|boot(?:ed)?|reboot(?:ed)?|how long", lambda: sh("uptime")),
    Action("ports", "listening_network_ports", r"ports?|listening|sockets?", lambda: sh("ss", "-lntu")),
    Action("failed", "list_failed_services", r"fail(?:ed|ing|ures?)|broken|crashed",
           lambda: sh("systemctl", "--failed", "--no-pager"), lists="service"),
    Action("services", "list_running_services", r"services|daemons|units",
           lambda: sh("systemctl", "list-units", "--type=service", "--state=running", "--no-pager"), lists="service"),
    Action("logs", "service_journal_logs",
           r"logs?|logged|logging|journal|messages?|output|entries|errors?|why|crash(?:ed|es|ing)?|printed|writing",
           lambda n: sh("journalctl", "-u", unit(n), "-n", "20", "--no-pager"), target="service"),
    Action("status", "service_status",
           r"status|state|running|active|alive|up|down|working|stopped|online|offline|enabled",
           lambda n: sh("systemctl", "status", "--no-pager", unit(n)), target="service", default=True),
    Action("process", "find_process", r"process(?:es)?|pids?|instances?",
           lambda n: sh("pgrep", "-a", "--", unit(n)), target="process"),
    Action("start", "start_service", r"start|launch|bring up|turn on|turn .+ on", preview("start"), "service", True),
    Action("stop", "stop_service", r"stop|halt|shut down|turn off|turn .+ off", preview("stop"), "service", True),
    Action("restart", "restart_service", r"restart|bounce", preview("restart"), "service", True),
    Action("enable", "enable_service_at_boot", r"enable", preview("enable"), "service", True),
    Action("disable", "disable_service_at_boot", r"disable", preview("disable"), "service", True),
]


def confirm(step):
    return input(f"{step[0]} {step[1]}? [y/N] ").strip().lower() in ("y", "yes")


def main():
    llm = ChatClient()
    chat = lambda text: llm([
        {"role": "system", "content": "Answer briefly. You cannot run anything or see this computer."},
        {"role": "user", "content": text}])
    session = Session(Router(ACTIONS, llm), confirm, chat)
    print("Ask about this PC. Empty line to quit.")
    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            break
        try:
            for (action, target), result in session.handle(text):
                print(f"[{' '.join(filter(None, (action, target)))}]\n{result}")
        except (Clarify, ModelError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
            print(exc)


if __name__ == "__main__":
    main()

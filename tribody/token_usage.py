"""Opt-in local counters. Never return prompts, file names, session IDs or headers."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from .activity import _field, _varint, _open_readonly, discover_activity_dirs, classify_model_family
from .config import ROLE_IDS

FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens")
MODEL = re.compile(r"[a-zA-Z0-9._ -]{1,72}")


def _counter(value):
    return value if type(value) is int and 0 <= value < 2**53 else None


def summarize(rows):
    groups = {}
    for row in rows:
        key = row["role"], row["model"]
        group = groups.setdefault(key, dict.fromkeys(FIELDS))
        inp, cached, out, thinking, total = (_counter(row.get(k)) for k in FIELDS)
        if inp is None or (cached or 0) > inp:
            cached = None
        if out is None or (thinking or 0) > out:
            thinking = None
        if total is not None and total < (inp or 0) + (out or 0):
            total = None
        for k, v in zip(FIELDS, (inp, cached, out, thinking, total)):
            if v is not None:
                group[k] = (group[k] or 0) + v
        group["samples"] = group.get("samples", 0) + 1
        if cached is not None and inp:
            group["comparable"] = group.get("comparable", 0) + inp
            group["coverage"] = group.get("coverage", 0) + 1
    result = []
    for (role, model), g in sorted(groups.items()):
        base = g.pop("comparable", 0)
        g.setdefault("coverage", 0)
        result.append(dict(role=role, model=model, **g, comparable_input=base,
                           cache_hit_pct=round(100 * g["cached_input_tokens"] / base, 2) if base else None))
    return result


def _codex(path):
    model = "Codex"
    last = None
    with path.open("rb") as stream:
        for line in stream:
            if b'"token_count"' not in line and b'"turn_context"' not in line:
                continue
            try:
                event = json.loads(line)
                p = event["payload"]
                if event["type"] == "turn_context":
                    name = p.get("model", "")
                    model = name if MODEL.fullmatch(name) else "Codex"
                    continue
                if event["type"] != "event_msg" or p.get("type") != "token_count":
                    continue
                info = p["info"]
                usage = info["last_token_usage"]
                total = info["total_token_usage"]["total_tokens"]
                if total == last or not _counter(total) or not _counter(usage.get("total_tokens")):
                    continue
                stamp = dt.datetime.fromisoformat(event["timestamp"]).astimezone()
                last = total
                data = {k: _counter(usage.get(k)) for k in FIELDS}
                yield (stamp, total, model), dict(day=stamp.date(), role="executor", model=model, **data)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                continue


def _tags(read, span):
    """Read protobuf tags and integers only. Skip all length-delimited bodies by offset."""
    pos, end = span
    fields = {}
    for _ in range(4096):
        if pos >= end:
            return fields
        tag, pos = _varint(read, pos, end)
        k, wire = divmod(tag, 8)
        if wire == 0:
            fields[k], pos = _varint(read, pos, end)
        elif wire == 2:
            n, pos = _varint(read, pos, end)
            if pos + n > end:
                raise ValueError("Truncated metadata")
            fields[k] = (pos, pos+n)
            pos += n
        elif wire in (1, 5):
            pos += 8 if wire == 1 else 4
        else:
            raise ValueError("Unsupported metadata")
    raise ValueError("Oversized metadata")


def _generation(db, blob):
    def read(offset, size):
        blob.seek(offset)
        return blob.read(size)

    root = _tags(read, (0, len(blob)))
    chat = _tags(read, root[1])
    # ChatModelMetadata.usage -> ModelUsageStats. No message payloads are needed.
    stats = _tags(read, chat[4])
    start, end = chat[19]
    if not 0 < end - start <= 72:
        return
    name = read(start, end-start)
    role = {"gemini": "hub", "claude": "advisor"}.get(classify_model_family(name))
    if not role or not MODEL.fullmatch(name.decode("ascii")):
        return
    idx, _ = _varint(read, *root[2])
    step = db.execute("SELECT substr(metadata,1,128) FROM steps WHERE idx=?", (idx,)).fetchone()
    if not step or not step[0]:
        return
    prefix = step[0]
    get = lambda i, n: prefix[i:i+n]
    stamp = _field(get, _field(get, (0, len(prefix)), 1), 1)
    day = dt.datetime.fromtimestamp(stamp).date()
    # This format reports uncached input, cache writes and cache reads separately.
    inp = stats.get(2, 0) + stats.get(4, 0) + stats.get(5, 0)
    out = stats.get(3, 0)
    if not _counter(inp + out):
        return
    return dict(day=day, role=role, model=name.decode("ascii"), input_tokens=inp,
                cached_input_tokens=stats.get(5, 0), output_tokens=out,
                reasoning_output_tokens=stats.get(9), total_tokens=inp+out)


def _agy(path):
    with closing(_open_readonly(path)) as db:
        db.execute("BEGIN")
        for rowid, idx in db.execute("SELECT rowid,idx FROM gen_metadata"):
            try:
                with db.blobopen("gen_metadata", "data", rowid, readonly=True) as blob:
                    row = _generation(db, blob)
                if row:
                    yield (path.stem, idx), row
            except (TypeError, KeyError, ValueError, OverflowError, OSError, sqlite3.Error):
                continue


class TokenMonitor:
    def __init__(self):
        self.lock = threading.Lock()
        self.cache = {}
        self.next_scan = 0
        self.rows = []

    def scan(self, today):
        minimum = (today - dt.timedelta(days=89)).strftime("%Y-%m-%d")
        root = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")/"sessions"
        sources = [(root.rglob("*.jsonl"), _codex)]
        sources.extend(((d/"conversations").glob("*.db"), _agy) for d in discover_activity_dirs())
        current, counters = {}, {}
        for files, parser in sources:
            for path in files:
                try:
                    stat = path.stat()
                    if path.is_symlink() or dt.date.fromtimestamp(stat.st_mtime).isoformat() < minimum:
                        continue
                    wal = Path(str(path)+"-wal")
                    stamp = stat.st_mtime_ns, stat.st_size, wal.stat().st_mtime_ns if wal.exists() else 0
                    old = self.cache.get(path)
                    items = old[1] if old and old[0] == stamp else list(parser(path))
                    current[path] = (stamp, items)
                    counters.update(items)
                except (sqlite3.Error, OSError, ValueError):
                    continue
        self.cache = current
        self.rows = list(counters.values())

    def report(self, days, manual):
        today = dt.date.today()
        with self.lock:
            if time.monotonic() >= self.next_scan:
                self.scan(today)
                self.next_scan = time.monotonic() + 60
            return report(self.rows, today, days, manual)


def report(records, today, days, manual):
    dates = [today-dt.timedelta(days=i) for i in reversed(range(days))]
    by_day = {d: dict.fromkeys(ROLE_IDS, 0) for d in dates}
    rows = [r for r in records if r["day"] in by_day]
    if not rows:
        return dict(manual, models=[], source="manual")
    for r in rows:
        by_day[r["day"]][r["role"]] += r["total_tokens"]
    totals = {k: sum(v[k] for v in by_day.values()) for k in ROLE_IDS}
    total = sum(totals.values())
    shares = {k: v/max(total, 1) for k, v in totals.items()}
    series = [dict(date=d.isoformat(), label=d.strftime("%m/%d"), total=sum(v.values()), **v)
              for d, v in by_day.items()]
    return dict(days=days, series=series, totals=dict(total=total, **totals), shares=shares,
                models=summarize(rows), source="local", is_demo=False)

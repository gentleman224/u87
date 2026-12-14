"""Local queue and review state machine. HTTP requests never start processes."""
from __future__ import annotations

import re
import uuid

from .config import load_config
from .store import utc_now
from contextlib import nullcontext
from .strategy import Conflict, availability, digest, effective, route, save_strategy


def field(body, key, limit=256):
    value = body.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > limit or "\0" in value:
        raise ValueError("invalid " + key)
    return value.strip()


class Scheduler:
    def __init__(self, store, monitor=None):
        self.monitor = monitor
        self.store = store

    def post(self, path, body):
        preview = path == "/api/scheduler/route" or (
            path == "/api/scheduler/dispatch" and body.get("confirm") is not True)
        with nullcontext() if preview else self.store.writer():
            if path == "/api/strategy":
                return save_strategy(self.store, body)
            if path == "/api/scheduler/route":
                return route(self.store, body, self.monitor)
            if path == "/api/scheduler/dispatch":
                return self.dispatch(body)
            task = next((t for t in self.store.get_tasks() if t["task_id"] == body.get("task_id")), None)
            if not task:
                raise ValueError("unknown task_id")
            if path == "/api/reviews":
                return self.review(task, body)
            if not task.get("workflow"):
                raise Conflict("unmanaged_task")
            if path == "/api/reviews/verdict":
                return self.verdict(task, body)
            if path == "/api/scheduler/claim":
                return self.claim(task, body)
            if path == "/api/scheduler/finish":
                return self.finish(task, body)
            raise ValueError("unknown action")

    def dispatch(self, body):
        plan = route(self.store, body, self.monitor)
        if body.get("confirm") is not True:
            return dict(ok=True, dry_run=True, route=plan)
        title = field(body, "title", 4096)
        project = field({"project": body.get("project", "default")}, "project")
        if plan["route_id"] != body.get("route_id"):
            raise Conflict("preview_required")
        if plan["blocked"]:
            raise Conflict("manual_decision_required")
        request_id = field(body, "request_id", 128)
        for task in self.store.get_tasks():
            previous = task.get("workflow", {})
            if previous.get("request_id") == request_id:
                if previous["route_id"] != plan["route_id"]:
                    raise Conflict("request_id_reused")
                return dict(ok=True, duplicate=True, task=task)
        policy = effective(self.store.get_config(), project)
        if digest(policy) != plan["revision"]:
            raise Conflict("strategy_changed")
        flow = dict(plan, request_id=request_id, state="queued", rules=policy["mutual_review"], reviews=[])
        owner = plan["primary"]
        task = self.store.create_task(title, owner, project, track=plan["track"], status="queued",
                                      stage="intake", progress=0, workflow=flow)
        source = "executor" if owner == "hub" else "hub"
        self.store.record_dispatch(source, owner, title[:90], status="queued", task_id=task["task_id"])
        return dict(ok=True, dry_run=False, task=task)

    def transition(self, task, state, **updates):
        task["workflow"]["state"] = state
        return self.store.update_task(task["task_id"], workflow=task["workflow"], **updates)

    def claim(self, task, body):
        flow = task["workflow"]
        reviewing = flow["state"] == "review"
        if not reviewing and flow["state"] not in ("queued", "rework", "failed"):
            raise Conflict("not_claimable")
        role = flow["reviewer"] if reviewing else task["owner"]
        if role not in ("hub", "executor") or body.get("role") != role:
            raise Conflict("role_unavailable")
        config = load_config(self.store.data_dir, strict=True)
        capacity = availability(self.store, config, self.monitor)[role]
        if capacity["activity"] == "running":
            raise Conflict("role_busy")
        if capacity["state"] in ("low", "blocked"):
            raise Conflict("quota_low")
        workspace = body.get("workspace_id")
        if workspace is not None:
            if not isinstance(workspace, str) or not re.fullmatch("[a-f0-9]{64}", workspace):
                raise ValueError("invalid workspace_id")
            if flow.get("workspace_id") not in (None, workspace):
                raise Conflict("workspace_changed")
            for other in self.store.get_tasks():
                active = other.get("workflow", {})
                if active.get("workspace_id") == workspace and active.get("state") in ("running", "auditing"):
                    raise Conflict("workspace_busy")
        elif flow.get("workspace_id"):
            raise Conflict("workspace_required")
        model = field({"model": body.get("cli_model", "cli-default")}, "model")
        job = dict(cli_model=model, task_id=task["task_id"], role=role, title=task["title"], project=task["project"],
                   reviewing=reviewing, model=flow["models"][role], round=task["rework_count"],
                   snapshot=flow.get("receipt_hash") if reviewing else None,
                   brief=flow.get("brief", ""), feedback=flow.get("feedback", ""))
        for key in ("intent", "non_goals", "acceptance_criteria"):
            if key in flow:
                job[key] = flow[key]
        job.update(author=task["owner"], reviewer=flow.get("reviewer"), previous_run=flow.get("run"),
                   rework_limit=flow["rules"]["rework_stop_limit"])
        ticket = digest([job, workspace])
        if not body.get("ticket"):
            return dict(ok=True, job=job, ticket=ticket)
        if body["ticket"] != ticket:
            raise Conflict("preview_required")
        run = "RUN-" + uuid.uuid4().hex
        flow.update(workspace_id=workspace, run=run, runner=role, cli_model=model, started_at=utc_now())
        self.transition(task, "auditing" if reviewing else "running", status="review" if reviewing else "in_progress",
                        stage="review" if reviewing else "execute", progress=88 if reviewing else 30)
        self.store.upsert_session(run, role, task["title"][:48], task_id=task["task_id"])
        self.store.record_dispatch("executor" if role == "hub" else "hub", role, task["title"][:90],
                                   kind="review" if reviewing else "dispatch", task_id=task["task_id"])
        return dict(ok=True, job=job, run=run)

    def finish(self, task, body):
        flow = task["workflow"]
        if flow["state"] not in ("running", "auditing") or flow["run"] != body.get("run"):
            raise Conflict("stale_run")
        review = flow["state"] == "auditing"
        failed = body.get("success") is not True
        if failed:
            result = dict(ok=True, task=self.transition(task, "review" if review else "failed",
                                                        status="review" if review else "blocked"))
        elif review:
            result = self.verdict(task, dict(body, reviewer_role=flow["runner"],
                                            review_id=flow["reviews"][-1]["review_id"]), worker=True)
        else:
            limit = flow["rules"]["advisor_brief_max_kb"] * 1024 if flow["reviewer"] == "advisor" else 3072
            flow["brief"] = field(body, "brief", 3072).encode()[:limit].decode(errors="ignore").strip()
            receipt = field(body, "receipt_hash")
            if not re.fullmatch("sha256:[a-f0-9]{64}", receipt):
                raise ValueError("invalid receipt_hash")
            flow["receipt_hash"] = receipt
            if flow["reviewer"] and flow["reviewer"] != "advisor":
                result = self.review(task, dict(body, author_role=task["owner"], reviewer_role=flow["reviewer"]),
                                     worker=True)
            else:
                result = dict(ok=True, task=self.transition(task, "awaiting_confirmation", status="review"))
        self.store.upsert_session(flow["run"], flow["runner"], task["title"][:48],
                                  status="failed" if failed else "completed", task_id=task["task_id"])
        return result

    def review(self, task, body, worker=False):
        config = self.store.get_config()
        rules = effective(config)["mutual_review"]
        flow = task.setdefault("workflow", dict(state="external", reviews=[], rules=rules,
                                                models={r: v["model"] for r, v in config["roles"].items()}))
        rules = flow["rules"]
        author, reviewer = body.get("author_role"), body.get("reviewer_role")
        allowed = ("running",) if worker else ("external", "queued", "rework", "awaiting_confirmation")
        if task["status"] == "done" or flow["state"] not in allowed:
            raise Conflict("review_not_allowed")
        if author != task["owner"] or reviewer not in ("hub", "executor", "advisor") or author == reviewer:
            raise ValueError("independent reviewer required")
        if not flow.get("reviewer"):
            flow["models"][reviewer] = config["roles"][reviewer]["model"]
        if flow.get("reviewer") and flow["reviewer"] != reviewer:
            raise Conflict("wrong_reviewer")
        if body.get("review_type", "receipt_verify") != "receipt_verify":
            raise ValueError("invalid review_type")
        brief = field(body, "brief", rules["advisor_brief_max_kb"] * 1024 if reviewer == "advisor" else 3072)
        receipt = body.get("receipt_hash")
        if receipt is not None or rules["require_receipt_hash"]:
            if not isinstance(receipt, str) or not re.fullmatch("sha256:[a-f0-9]{64}", receipt):
                raise ValueError("invalid receipt_hash")
        if flow["state"] == "awaiting_confirmation" and (
                receipt != flow.get("receipt_hash") or brief != flow.get("brief")):
            raise Conflict("receipt_mismatch")
        review_id = uuid.uuid4().hex
        if reviewer == "advisor":
            from .routing import reserve_advisor_gate
            if body.get("confirm_advisor") is not True or availability(self.store, config)["advisor"]["state"] != "ready":
                raise Conflict("advisor_unavailable")
            gate = {"visual_aesthetic_design": "visual_or_tone", "architecture_planning": "major_plan_fork",
                    "rework_arbitration": "rework_arbitration"}.get(flow.get("domain"))
            if not gate or not reserve_advisor_gate(self.store, review_id, gate, task["task_id"])["allowed"]:
                raise Conflict("advisor_gate_denied")
        review = dict(review_id=review_id, author_role=author, reviewer_role=reviewer, brief=brief,
                      receipt_hash=receipt, at=utc_now(), verdict=None)
        flow.update(reviewer=reviewer, brief=brief, receipt_hash=receipt)
        flow["reviews"].append(review)
        saved = self.transition(task, "review", status="review")
        self.store.record_dispatch(author, reviewer, "Review requested", kind="review",
                                   task_id=task["task_id"], receipt_hash=receipt)
        return dict(ok=True, task=saved, review=review)

    def verdict(self, task, body, worker=False):
        flow = task["workflow"]
        if flow["state"] == "awaiting_confirmation" and not flow["reviewer"] and not worker:
            if body.get("receipt_hash") != flow["receipt_hash"] or body.get("verdict") != "approved":
                raise Conflict("confirm_receipt_required")
            flow["confirmation"] = dict(at=utc_now(), feedback=field(body, "feedback", 3072))
            return dict(ok=True, task=self.transition(task, "approved", status="done"))
        if flow["state"] != ("auditing" if worker else "review"):
            raise Conflict("no_pending_review")
        review = flow["reviews"][-1]
        if body.get("review_id") != review["review_id"] or body.get("reviewer_role") != review["reviewer_role"]:
            raise Conflict("wrong_review")
        verdict = body.get("verdict")
        if verdict not in ("approved", "changes_requested", "escalate_advisor"):
            raise ValueError("invalid verdict")
        feedback = field(body, "feedback", 3072)
        checks = body.get("checks") if worker else None
        if checks is not None:
            if (not isinstance(checks, dict) or set(checks) != {"count", "passed"}
                    or type(checks["count"]) is not int or checks["count"] < 1
                    or type(checks["passed"]) is not bool or not review.get("receipt_hash")
                    or (not checks["passed"] and verdict != "changes_requested")):
                raise ValueError("invalid test evidence")
            review["checks"] = checks
        review.update(verdict=verdict, feedback=feedback, decided_at=utc_now())
        flow["feedback"] = feedback
        count = task["rework_count"] + int(verdict == "changes_requested")
        if verdict == "approved":
            state, status = "approved", "done"
        elif verdict == "escalate_advisor" or count >= flow["rules"]["rework_stop_limit"]:
            state, status = "arbitration", "blocked"
        else:
            state, status = "rework", "in_progress"
        saved = self.transition(task, state, status=status, rework_count=count,
                                receipt_verified=checks["passed"] if checks is not None else None)
        self.store.record_dispatch(review["reviewer_role"], task["owner"], verdict,
                                   kind="rework" if state == "rework" else "review",
                                   status="active" if state == "rework" else state, task_id=task["task_id"])
        if state == "arbitration":
            self.store.create_decision(question=f"{task['task_id']} · Review stopped. Request advisor arbitration?",
                                       options=["manual", "advisor"], task_id=task["task_id"])
        return dict(ok=True, task=saved, review=review)

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from tribody.orbit import project_orbit
from tribody.token_usage import _codex, _generation, report, summarize
from tribody.store import utc_now


class ObservatoryTests(unittest.TestCase):
    def test_session_ends_but_workflow_and_direction_survive(self):
        flow = dict(state="running", coordinator_role="hub", reviewer="advisor", run="RUN-a")
        task = dict(task_id="a", owner="executor", status="in_progress", workflow=flow)
        session = dict(session_id="RUN-a", status="running", task_id="a", role="executor", updated_at=utc_now())
        event = dict(source="hub", target="executor", status="active", at=utc_now(), task_id="a")
        snap = dict(tasks=[task], sessions=[session], dispatches=[event])
        self.assertTrue(project_orbit(snap)["nodes"][1]["active"])
        session["status"] = "completed"
        flow["state"] = "review"
        snap["dispatches"] = [{}]*25 + [event]
        chart = project_orbit(json.loads(json.dumps(snap)))
        self.assertFalse(chart["nodes"][1]["active"])
        self.assertEqual(len(chart["links"]), 2)
        self.assertTrue(chart["links"][1]["previous"])
        self.assertFalse(chart["links"][1]["active"])
        self.assertEqual(chart["links"][0]["target"], "advisor")
        self.assertEqual(chart["links"][0]["source"], "executor")
        task["rework_count"] = 1
        flow["state"] = "rework"
        chart = project_orbit(snap)
        self.assertEqual(chart["links"][0]["source"], "advisor")
        self.assertEqual(chart["links"][0]["round"], 2)
        for state in ("paused", "arbitration", "failed"):
            flow["state"] = state
            self.assertFalse(project_orbit(snap)["links"][0]["active"])
        snap["dispatches"] = [event]
        for state in ("approved", "canceled"):
            flow["state"] = state
            self.assertEqual(project_orbit(snap)["links"], [])

    def test_dual_quota_and_metadata_not_running(self):
        wins = [{"window_label":"5h","remaining_pct":0},{"window_label":"7d","remaining_pct":49}]
        snap = dict(config={"collectors":{"codex_sessions":{"enabled":True}}}, codex_activity="recent",
                    antigravity={"roles":{"advisor":"claude"},"activity_status":"ok"},
                    quotas={"advisor":dict(source="agy_usage",windows=wins)})
        nodes = project_orbit(snap)["nodes"]
        self.assertEqual(nodes[2]["windows"], wins)
        self.assertEqual(nodes[1]["activity"], "recent")
        self.assertFalse(nodes[1]["active"])
        self.assertEqual(nodes[2]["activity"], "idle")

    def test_weighted_rates_unknown_and_date_range(self):
        day = dt.date.today()
        rows = [dict(day=day, model="x", role="executor", input_tokens=i, output_tokens=3,
                     total_tokens=i+3, cached_input_tokens=c) for i,c in [(100,50),(900,900),(100,None)]]
        result = summarize(rows)[0]
        self.assertEqual(result["cache_hit_pct"],95)
        self.assertEqual(result["coverage"],2)
        self.assertEqual(result["total_tokens"],1109)
        self.assertIsNone(summarize(rows[-1:])[0]["cache_hit_pct"])
        rows[-1]["day"] = day-dt.timedelta(days=7)
        self.assertEqual(report(rows,day,7,{})["totals"]["total"],1006)

    def test_usage_skips_repeated_counters_and_ignores_content(self):
        data = dict(type="event_msg", timestamp=utc_now(), payload=dict(type="token_count",info=dict(
            total_token_usage={"total_tokens":123},last_token_usage={"total_tokens":123,"input_tokens":100,
            "cached_input_tokens":65,"output_tokens":23,"secret":"private"})))
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"session.jsonl"
            p.write_text((json.dumps(data)+"\n")*2+'{"type":"token_count"',encoding="utf8")
            rows=list(_codex(p))
            self.assertEqual(len(rows),1)
            self.assertNotIn("private",str(rows))

    def test_generation_reads_only_numeric_usage_and_model(self):
        import io
        def var(n):
            return bytes([n]) if n<128 else bytes([128+n%128])+var(n//128)
        def block(k, data):
            return var(k*8+2)+var(len(data))+data
        class DB:
            def execute(self,*args):
                return self
            def fetchone(self):
                return (block(1,b"\x08"+var(1800000000)),)
        stats=b"\x10\x05\x18\x09\x20\x02\x28\x10"
        chat=block(1,b'private'*2000)+block(4,stats)+block(19,b'claude-opus-5-5-high')
        blob=io.BytesIO(block(1,chat)+block(2,b"\x03"))
        data=blob.getvalue()
        class Blob(io.BytesIO):
            def __len__(self):
                return len(data)
            def read(self,n):
                part=super().read(n)
                if b'private' in part:
                    raise AssertionError("prompt accessed")
                return part
        row=_generation(DB(),Blob(data))
        self.assertEqual(row["input_tokens"],23)
        self.assertEqual(row["total_tokens"],32)
        self.assertEqual(row["cached_input_tokens"],16)

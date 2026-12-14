"""Tests for Phase 7: templates, transfer, versions, access, limits, env, calendar, SDK."""
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from app.automation.platform import (AccessStore, Environment, ExecutionLimits,
                                     VersionStore, WorkflowPlatform, calendar, templates,
                                     transfer)
from app.automation.sdk import PluginCatalog, load_plugin, scaffold, validate_manifest
from app.services import flows
from app.services.workspace import Workspace


def schedule_flow(mode="Daily", **config):
    return {"id": "wf_cal", "name": "Clock", "status": "active", "nodes": [
        {"id": "clock", "type": "schedule", "name": "Clock",
         "config": {"mode": mode, **config}}], "edges": [], "links": {"agent_id": ""}}


class TemplateTests(unittest.TestCase):
    def test_every_template_builds_a_valid_workflow(self):
        for item in templates.list_templates():
            flow = templates.build(item["id"], f"{item['name']} test")
            self.assertEqual(flow["format"], flows.FLOW_FORMAT)
            self.assertEqual(flow["template"], item["id"])
            self.assertTrue(flow["nodes"])
            self.assertEqual(len({n["id"] for n in flow["nodes"]}), len(flow["nodes"]))

    def test_a_template_has_its_trigger_and_its_settings(self):
        flow = templates.build("daily-summary", "Summary")
        self.assertEqual(flow["trigger"], "schedule")
        clock = flow["nodes"][0]
        self.assertEqual(clock["type"], "schedule")
        self.assertEqual(clock["config"]["times"], ["09:00"])
        self.assertTrue(clock["trigger"])

    def test_a_loop_template_makes_one_email_step(self):
        flow = templates.build("new-employee")
        types = [n["type"] for n in flow["nodes"]]
        self.assertEqual(types.count("email_send"), 1)
        self.assertIn("loop", types)
        loop = next(n for n in flow["nodes"] if n["type"] == "loop")
        self.assertEqual(loop["config"]["source"], "{{rows}}")


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.flow = templates.build("webhook-alert", "Alerts")

    def test_an_export_imports_with_new_ids(self):
        data = transfer.from_json(transfer.to_json([self.flow]))
        self.assertEqual(len(data), 1)
        copy = data[0]
        self.assertNotEqual(copy["id"], self.flow["id"])
        self.assertNotIn(copy["nodes"][0]["id"], [n["id"] for n in self.flow["nodes"]])
        self.assertIn("(copy)", copy["name"])
        self.assertEqual(len(copy["edges"]), len(self.flow["edges"]))

    def test_an_imported_edge_points_at_an_imported_node(self):
        copy = transfer.duplicate(self.flow)
        ids = {n["id"] for n in copy["nodes"]}
        for edge in copy["edges"]:
            self.assertIn(edge["from"], ids)
            self.assertIn(edge["to"], ids)

    def test_a_wrong_file_is_refused(self):
        with self.assertRaises(transfer.TransferError):
            transfer.import_bundle({"format": "something.else"})
        with self.assertRaises(transfer.TransferError):
            transfer.from_json("not json")


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.flow = templates.build("daily-summary", "Versioned")

    def test_two_saves_make_two_versions_newest_first(self):
        store = VersionStore(None)
        store.record("versioned", self.flow)
        two = flows_with_extra(self.flow)
        store.record("versioned", two)
        history = store.history(self.flow["id"])
        self.assertEqual([v["number"] for v in history], [2, 1])
        self.assertEqual(store.restore(history[0]["id"])["nodes"][-1]["name"], "Extra")

    def test_a_version_can_be_compared(self):
        store = VersionStore(None)
        first = store.record("versioned", self.flow)
        change = flows_with_extra(self.flow)
        change["nodes"][0]["name"] = "Renamed clock"
        diff = store.compare(first["id"], change)
        self.assertIn("Extra", diff["added"])
        self.assertTrue(diff["renamed"])

    def test_restoring_gives_the_saved_copy(self):
        store = VersionStore(None)
        first = store.record("versioned", self.flow)
        restored = store.restore(first["id"])
        self.assertEqual(len(restored["nodes"]), len(self.flow["nodes"]))
        restored["nodes"][0]["name"] = "Changed"
        self.assertNotEqual(store.restore(first["id"])["nodes"][0]["name"], "Changed")


def flows_with_extra(flow):
    import copy
    item = copy.deepcopy(flow)
    item["nodes"].append({"id": "extra", "type": "task", "name": "Extra",
                          "config": {}, "x": 0, "y": 0, "connections": {"in": [], "out": []}})
    return item


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.access = AccessStore(None)

    def test_a_runner_can_run_but_not_edit(self):
        person = self.access.add_member("Tariro", "t@example.com")
        self.access.share("wf_1", person["id"], "runner")
        self.assertTrue(self.access.can("wf_1", person["id"], "run"))
        self.assertFalse(self.access.can("wf_1", person["id"], "edit"))

    def test_an_editor_can_edit(self):
        person = self.access.add_member("Editor", "e@example.com", "editor")
        self.access.share("wf_2", person["id"], "editor")
        self.assertTrue(self.access.can("wf_2", person["id"], "edit"))
        self.assertFalse(self.access.can("wf_2", person["id"], "delete"))

    def test_sharing_lists_the_person(self):
        person = self.access.add_member("Ana", "a@example.com")
        self.access.share("wf_3", person["id"], "viewer")
        shared = self.access.shared_with("wf_3")
        self.assertEqual(shared[0]["name"], "Ana")
        self.access.unshare("wf_3", person["id"])
        self.assertEqual(self.access.shared_with("wf_3"), [])


class FakeHistory:
    def __init__(self, runs_today=0):
        self.runs_today = runs_today

    def list_runs(self, **_):
        today = date.today().isoformat()
        return [{"started": f"{today}T09:00:00+00:00"} for _ in range(self.runs_today)]


class LimitTests(unittest.TestCase):
    def test_a_daily_limit_stops_the_next_run(self):
        limits = ExecutionLimits(None)
        self.assertEqual(limits.allowed(FakeHistory(0), "wf_l"), (True, ""))
        limits.set_limit("wf_l", 2)
        self.assertEqual(limits.allowed(FakeHistory(2), "wf_l")[0], False)
        ok, note = limits.allowed(FakeHistory(1), "wf_l")
        self.assertTrue(ok)
        self.assertIn("1 run", note)

    def test_no_limit_means_always_allowed(self):
        limits = ExecutionLimits(None)
        self.assertEqual(limits.limit("wf_none"), 0)
        self.assertTrue(limits.allowed(FakeHistory(99), "wf_none")[0])


class EnvironmentTests(unittest.TestCase):
    def test_a_variable_is_used_in_a_setting(self):
        env = Environment(None)
        env.set("API_URL", "https://api.example.com")
        self.assertEqual(env.get("API_URL"), "https://api.example.com")
        self.assertEqual(env.resolve("{{env.API_URL}}/orders"),
                         "https://api.example.com/orders")
        self.assertEqual(env.missing("{{env.API_URL}} {{env.NOPE}}"), ["NOPE"])

    def test_a_secret_is_hidden_in_the_list_but_used_in_a_run(self):
        env = Environment(None)
        env.set("TOKEN", "s3cret", secret=True)
        self.assertEqual(env.all()[0]["value"], "••••")
        self.assertEqual(env.get("TOKEN"), "s3cret")
        self.assertEqual(env.run_values()["TOKEN"], "s3cret")

    def test_a_bad_name_is_refused(self):
        with self.assertRaises(Exception):
            Environment(None).set("2 bad name", "x")


class CalendarTests(unittest.TestCase):
    def test_a_daily_schedule_shows_tomorrow(self):
        now = datetime(2026, 12, 11, 10, 0)
        found = calendar.events([schedule_flow(mode="Daily", times=["09:00"])],
                                now, days=4)
        self.assertEqual(len(found), 3)
        self.assertEqual(found[0]["when"], "2026-12-12T09:00")

    def test_a_weekly_schedule_skips_other_days(self):
        now = datetime(2026, 12, 11, 10, 0)          # Friday
        found = calendar.events([schedule_flow(mode="Weekly", days=["Mon"],
                                               times=["08:00"])], now, days=7)
        self.assertEqual([e["when"] for e in found], ["2026-12-14T08:00"])

    def test_the_month_grid_has_the_events(self):
        grid = calendar.month([schedule_flow(mode="Daily", times=["09:00"])],
                              2027, 1, start=datetime(2027, 1, 1, 8, 0))
        self.assertEqual(grid["month_name"], "January")
        self.assertTrue(any(day["events"] for week in grid["grid"] for day in week))
        self.assertTrue(all(len(week) == 7 for week in grid["grid"]))

    def test_a_paused_workflow_is_marked_not_active(self):
        flow = schedule_flow(mode="Daily", times=["10:00"])
        flow["status"] = "paused"
        found = calendar.events([flow], datetime(2026, 12, 11, 9, 0), days=1)
        self.assertFalse(found[0]["active"])


class SdkTests(unittest.TestCase):
    def test_a_manifest_with_no_id_is_refused(self):
        problems = validate_manifest({"name": "No id", "version": "1"})
        self.assertTrue(any("id" in p for p in problems))

    def test_the_scaffold_makes_a_plugin_that_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            target = scaffold(Path(folder) / "acme", "acme", "Acme CRM")
            plugin = load_plugin(target)
            self.assertEqual(plugin.id, "acme")
            result = plugin.run("ping", {"message": "hello"})
            self.assertEqual(result["output"]["message"], "hello")

    def test_a_broken_plugin_does_not_stop_the_others(self):
        with tempfile.TemporaryDirectory() as folder:
            scaffold(Path(folder) / "good", "good", "Good", action_key="ping")
            bad = Path(folder) / "bad"
            bad.mkdir()
            (bad / "manifest.json").write_text(json.dumps({"name": "No id"}),
                                              encoding="utf-8")
            catalog = PluginCatalog().discover(folder)
            self.assertEqual([p.id for p in catalog.plugins], ["good"])
            self.assertTrue(catalog.problems)
            self.assertIn("good.ping", [a["key"] for a in catalog.actions()])


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = Workspace.create(self.tmp.name, "Test org", "strong-password")
        self.platform = WorkflowPlatform(self.workspace)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_template_is_saved_as_a_workflow_file(self):
        stem, flow = self.platform.create_from_template("webhook-alert", "Alerts")
        self.assertIn(stem, self.workspace.flow_stems())
        self.assertEqual(self.platform.flow(stem)["id"], flow["id"])

    def test_a_save_keeps_a_version_only_when_the_workflow_changed(self):
        stem, flow = self.platform.create_from_template("daily-summary", "Summary")
        self.platform.save(stem, flow, note="First")
        self.assertEqual(len(self.platform.version_history(stem)), 1)
        self.platform.save(stem, flow, note="Same content")
        self.assertEqual(len(self.platform.version_history(stem)), 1)
        flow["nodes"][0]["name"] = "A new name"
        self.platform.save(stem, flow, note="Changed")
        self.assertEqual(len(self.platform.version_history(stem)), 2)

    def test_a_workflow_can_be_duplicated_and_exported(self):
        stem, _ = self.platform.create_from_template("webhook-alert", "Alerts")
        new_stem, copy = self.platform.duplicate(stem)
        self.assertNotEqual(new_stem, stem)
        self.assertIn("(copy)", copy["name"])
        text = self.platform.export([stem, new_stem])
        imported = self.platform.import_text(text)
        self.assertEqual(len(imported), 2)

    def test_activation_and_limits_are_saved(self):
        stem, _ = self.platform.create_from_template("daily-summary", "Summary")
        self.platform.set_active(stem, True)
        self.assertTrue(self.platform.active(stem))
        self.assertEqual(self.platform.set_limit(stem, 5), 5)
        self.assertEqual(self.platform.limit(stem), 5)

    def test_a_version_can_be_restored_from_the_platform(self):
        stem, flow = self.platform.create_from_template("daily-summary", "Summary")
        self.platform.save(stem, flow)
        flow["nodes"][0]["name"] = "Renamed"
        self.platform.save(stem, flow)
        first = self.platform.version_history(stem)[-1]
        restored = self.platform.restore(stem, first["id"])
        self.assertNotEqual(restored["nodes"][0]["name"], "Renamed")

    def test_the_calendar_reads_the_saved_workflows(self):
        stem, flow = self.platform.create_from_template("daily-summary", "Summary")
        self.platform.set_active(stem, True)
        self.assertTrue(self.platform.schedule(days=2))


if __name__ == "__main__":
    unittest.main()

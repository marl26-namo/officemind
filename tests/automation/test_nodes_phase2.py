"""Tests for the Phase 2 node system (categories, I/O, logic, data and AI nodes)."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.automation import WorkflowExecutor, test_node
from app.automation.nodes.catalog import NODE_SPECS, spec_for
from app.automation.nodes.registry import BUILT_IN_NODES, default_registry
from app.data.integrations import CATALOG


def start(sample=None):
    return {"id": "start", "type": "manual", "name": "Start", "trigger": True, "x": 0,
            "config": {"sample": sample or []}}


def node(node_id, kind, config=None, name=None):
    return {"id": node_id, "type": kind, "name": name or kind, "config": config or {}}


def edge(src, dst, port=0):
    return {"id": f"e_{src}_{dst}_{port}", "from": src, "to": dst, "port": port}


def flow(nodes, edges=None, flow_id="wf_phase2"):
    return {"id": flow_id, "name": "Test", "nodes": nodes,
            "edges": edges or [edge("start", nodes[1]["id"])] if len(nodes) > 1 else [],
            "links": {"agent_id": ""}}


def run_one(kind, config, initial=None, **options):
    """Run one node with sample data through the public test operation."""
    graph = {"id": "wf_one", "name": "One", "nodes": [node("one", kind, config)],
             "edges": [], "links": {"agent_id": ""}}
    return test_node(graph, "one", initial or {}, **options)


class CatalogTests(unittest.TestCase):
    def test_every_phase2_node_is_registered(self):
        registry = default_registry()
        for kind in NODE_SPECS:
            self.assertIn(kind, [cls.type for cls in BUILT_IN_NODES], kind)
            self.assertNotEqual(type(registry.resolve(kind)).__name__, "LegacyNode", kind)

    def test_every_node_has_a_palette_entry_and_definition(self):
        for kind, spec in NODE_SPECS.items():
            self.assertIn(kind, CATALOG)
            self.assertTrue(spec.title and spec.description and spec.docs)
            self.assertTrue(spec.inputs and spec.outputs)

    def test_the_five_categories_are_in_the_palette(self):
        categories = {entry.category for entry in CATALOG.values()}
        for name in ("Triggers", "Actions", "Logic", "Data transformation", "AI"):
            self.assertIn(name, categories)
        for entry in CATALOG.values():
            self.assertIn(entry.category, ("Triggers", "Actions", "Logic",
                                           "Data transformation", "AI", "Integrations"))
            self.assertTrue(entry.core)

    def test_is_else_and_rejects_unknown(self):
        self.assertIsNone(spec_for("nope"))
        self.assertEqual(spec_for("switch").type, "switch")


class LogicTests(unittest.TestCase):
    def test_switch_takes_case_one(self):
        step = run_one("switch", {"value": "{{status}}", "cases": [{"value": "open"},
                                                                   {"value": "closed"}]},
                       {"status": "open"})
        self.assertEqual(step["status"], "success")
        self.assertEqual(step["port"], 0)

    def test_switch_falls_to_else(self):
        step = run_one("switch", {"value": "x", "cases": [{"value": "a"}, {"value": "b"}]})
        self.assertEqual(step["port"], 2)

    def test_merge_appends_lists(self):
        step = run_one("merge", {"mode": "Append lists", "save_as": "items"},
                       {"a": [1, 2], "b": [3]})
        self.assertEqual(step["output"]["items"], [1, 2, 3])

    def test_merge_fields(self):
        step = run_one("merge", {"mode": "Merge fields", "save_as": "items"},
                       {"a": {"x": 1}, "b": {"y": 2}})
        self.assertEqual(step["output"]["items"], {"x": 1, "y": 2})

    def test_filter_keeps_matching_items(self):
        step = run_one("filter", {"source": "{{rows}}", "combine": "AND",
                                  "rules": [{"left": "{{amount}}", "op": "greater than",
                                             "right": "10"}]},
                       {"rows": [{"amount": 5}, {"amount": 15}]})
        self.assertEqual(step["output"]["items"], [{"amount": 15}])

    def test_loop_changes_every_item(self):
        step = run_one("loop", {"source": "{{rows}}", "item_name": "item",
                                "operations": [{"field": "label", "value": "{{item.name}}!"}]},
                       {"rows": [{"name": "a"}, {"name": "b"}]})
        self.assertEqual(step["output"]["items"],
                         [{"name": "a", "label": "a!"}, {"name": "b", "label": "b!"}])

    def test_wait_does_not_sleep_in_a_test_run(self):
        step = run_one("wait", {"seconds": 120})
        self.assertEqual(step["status"], "success")
        self.assertIn("Test run", step["note"])

    def test_compare_saves_true_or_false(self):
        step = run_one("compare", {"left": "{{amount}}", "op": "greater than",
                                   "right": "10"}, {"amount": 12})
        self.assertTrue(step["output"]["comparison"])
        self.assertFalse(run_one("compare", {"left": "2", "op": "less than", "right": "1"})
                         ["output"]["comparison"])

    def test_stop_ends_the_run(self):
        result = WorkflowExecutor(flow([start(), node("stop", "stop",
                                                      {"status": "success"})])).run()
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(len(result["steps"]), 2)

    def test_an_unhandled_error_stops_the_run(self):
        result = WorkflowExecutor(flow([
            start(),
            node("bad", "convert_json", {"source": "{{not_json}}", "mode": "parse"}),
        ])).run({"not_json": "this is not json"})
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["node_status"]["bad"], "error")

    def test_continue_with_fallback_keeps_the_run_going(self):
        result = WorkflowExecutor(flow([
            start(),
            node("bad", "convert_json", {"source": "{{not_json}}", "mode": "parse",
                                         "on_error": "continue",
                                         "fallback": [{"name": "safe", "value": "yes"}]}),
            node("use", "set_variables", {"variables": [{"name": "value",
                                                         "value": "{{safe}}"}]}),
        ], [edge("start", "bad"), edge("bad", "use")])).run({"not_json": "nope"})
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["handled_errors"], 1)
        self.assertEqual(result["node_status"]["bad"], "error")
        self.assertEqual(result["steps"][-1]["output"]["value"], "yes")


class DataTests(unittest.TestCase):
    def test_set_variables_types_values(self):
        step = run_one("set_variables", {"variables": [
            {"name": "total", "value": "12"}, {"name": "ok", "value": "true"},
            {"name": "name", "value": "{{who}}"}]}, {"who": "Ann"})
        self.assertEqual(step["output"]["total"], 12)
        self.assertIs(step["output"]["ok"], True)
        self.assertEqual(step["output"]["name"], "Ann")

    def test_edit_fields_uses_the_chosen_type(self):
        step = run_one("edit_fields", {"fields": [
            {"name": "price", "type": "number", "value": "9.5"},
            {"name": "note", "type": "text", "value": "hi"}]})
        self.assertEqual(step["output"], {"price": 9.5, "note": "hi"})

    def test_map_data_renames_fields(self):
        step = run_one("map_data", {"source": "{{rows}}", "save_as": "mapped",
                                    "mapping": [{"from": "name", "to": "full_name"}]},
                       {"rows": [{"name": "Ann", "age": 3}]})
        self.assertEqual(step["output"]["mapped"], [{"full_name": "Ann"}])

    def test_convert_json_parses_and_writes_text(self):
        parsed = run_one("convert_json", {"source": '{"a": 1}', "mode": "parse"})
        self.assertEqual(parsed["output"]["data"], {"a": 1})
        dumped = run_one("convert_json", {"source": "{{rows}}", "mode": "dump"},
                         {"rows": [1, 2]})
        self.assertIn("1", dumped["output"]["data"])

    def test_convert_json_reports_bad_text(self):
        step = run_one("convert_json", {"source": "not json", "mode": "parse"})
        self.assertEqual(step["status"], "error")
        self.assertIn("not valid JSON", step["note"])

    def test_aggregate_sums_and_counts(self):
        summed = run_one("aggregate", {"source": "{{rows}}", "operation": "Sum",
                                       "field": "amount"}, {"rows": [{"amount": 2},
                                                                     {"amount": 3}]})
        self.assertEqual(summed["output"]["summary"], 5)
        counted = run_one("aggregate", {"source": "{{rows}}", "operation": "Count"},
                          {"rows": [1, 2, 3]})
        self.assertEqual(counted["output"]["summary"], 3)

    def test_split_data_makes_chunks(self):
        step = run_one("split_data", {"source": "{{rows}}", "mode": "chunks", "size": 2},
                       {"rows": [1, 2, 3]})
        self.assertEqual(step["output"]["items"], [[1, 2], [3]])

    def test_split_data_by_field(self):
        step = run_one("split_data", {"source": "{{rows}}", "mode": "field", "field": "team"},
                       {"rows": [{"team": "a"}, {"team": "b"}, {"team": "a"}]})
        self.assertEqual(len(step["output"]["items"]), 2)

    def test_date_time_formats_and_adds(self):
        formatted = run_one("date_time", {"source": "2026-12-11", "mode": "format",
                                          "format": "%d %b %Y"})
        self.assertEqual(formatted["output"]["date"]["text"], "11 Dec 2026")
        added = run_one("date_time", {"source": "2026-12-11", "mode": "add",
                                      "amount": 2, "unit": "days"})
        self.assertEqual(added["output"]["date"]["iso"][:10], "2026-12-13")

    def test_date_time_reports_a_bad_date(self):
        step = run_one("date_time", {"source": "yesterday", "mode": "format"})
        self.assertEqual(step["status"], "error")
        self.assertIn("not a date", step["note"])

    def test_text_actions(self):
        self.assertEqual(run_one("text", {"source": "  hi  ", "mode": "Trim"})
                         ["output"]["text"], "hi")
        self.assertEqual(run_one("text", {"source": "Hi", "mode": "Uppercase"})
                         ["output"]["text"], "HI")
        self.assertEqual(run_one("text", {"source": "a,b", "mode": "Split",
                                          "separator": ","})["output"]["text"], ["a", "b"])
        self.assertEqual(run_one("text", {"source": "Hello World", "mode": "Slug"})
                         ["output"]["text"], "hello-world")


class AITests(unittest.TestCase):
    def test_a_test_run_does_not_call_the_ai(self):
        for kind, config in (("ai_generate", {"prompt": "Hello"}),
                             ("ai_extract", {"text": "Ann", "fields": "name"}),
                             ("ai_classify", {"text": "urgent", "categories": "urgent, low"}),
                             ("ai_summarize", {"text": "Long text"})):
            step = run_one(kind, config)
            self.assertEqual(step["status"], "skipped", kind)
            self.assertIn("not called", step["note"], kind)

    def test_extraction_parses_a_json_answer(self):
        from app.automation.nodes.ai.nodes import AIExtractNode
        from app.automation.nodes.base import NodeResult
        from app.automation import ExecutionContext

        class Runtime:
            dry_run = False
            workspace = None

        item = AIExtractNode()
        item._ask = lambda *a, **k: '```json\n{"name": "Ann", "amount": 5}\n```'
        result = item.execute({}, {"text": "Ann paid 5", "fields": "name, amount"},
                              ExecutionContext({"text": "Ann paid 5"}), Runtime())
        self.assertIsInstance(result, NodeResult)
        self.assertEqual(result.output["extracted"]["name"], "Ann")

    def test_classification_rejects_an_unknown_label(self):
        from app.automation.nodes.ai.nodes import AIClassifyNode
        from app.automation import ExecutionContext

        class Runtime:
            dry_run = False
            workspace = None

        item = AIClassifyNode()
        item._ask = lambda *a, **k: "purple"
        with self.assertRaises(ValueError):
            item.execute({}, {"text": "x", "categories": "red, blue"},
                         ExecutionContext({"text": "x"}), Runtime())


class TriggerTests(unittest.TestCase):
    def test_database_event_trigger_reads_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "events.db"
            connection = sqlite3.connect(path)
            connection.execute("CREATE TABLE changes (id INTEGER, name TEXT)")
            connection.execute("INSERT INTO changes VALUES (1, 'new order')")
            connection.commit()
            connection.close()
            step = run_one("db_event", {"database": str(path), "query":
                                        "SELECT * FROM changes", "save_as": "rows"})
            self.assertEqual(step["status"], "success")
            self.assertEqual(step["output"]["rows"][0]["name"], "new order")

    def test_database_event_trigger_skips_when_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "events.db"
            connection = sqlite3.connect(path)
            connection.execute("CREATE TABLE changes (id INTEGER)")
            connection.commit()
            connection.close()
            step = run_one("db_event", {"database": str(path), "query":
                                        "SELECT * FROM changes"})
            self.assertEqual(step["status"], "skipped")

    def test_database_event_trigger_refuses_a_write_query(self):
        step = run_one("db_event", {"database": "nowhere.db", "query": "DELETE FROM rows"})
        self.assertEqual(step["status"], "error")

    def test_email_trigger_is_a_trigger_with_a_mailbox_profile(self):
        self.assertEqual(CATALOG["email_trigger"].trigger, True)
        self.assertEqual(CATALOG["db_event"].trigger, True)


if __name__ == "__main__":
    unittest.main()

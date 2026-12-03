import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.metadata import version
from unittest.mock import Mock, patch

from codex_witness.cli import Advisor, Server, parse_args


class OptionsTest(unittest.TestCase):
    @patch.dict(os.environ, {"CODEX_THREAD_ID": "from-env"})
    def test_independent_options(self):
        cases = [
            ([], ("gpt-6.1-terra", "high", 300)),
            (["--model", "terra"], ("gpt-6.1-terra", "high", 300)),
            (["--model", "gpt-6.2-sol"], ("gpt-6.2-sol", "high", 300)),
            (["--reasoning", "medium"], ("gpt-6.1-terra", "medium", 300)),
            (["--interval", "60"], ("gpt-6.1-terra", "high", 60)),
        ]
        for argv, expected in cases:
            with self.subTest(argv=argv):
                args = parse_args(argv)
                self.assertEqual((args.model, args.reasoning, args.interval), expected)
                self.assertEqual(args.thread, "from-env")
        self.assertEqual(parse_args(["explicit-thread"]).thread, "explicit-thread")

    @patch.dict(os.environ, {}, clear=True)
    def test_version_without_thread(self):
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit) as exit_status:
            parse_args(["--version"])
        self.assertEqual(exit_status.exception.code, 0)
        self.assertEqual(output.getvalue().strip(), f"codex-witness {version('codex-witness')}")

    def test_interval_must_be_positive(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            parse_args(["thread", "--interval", "0"])
        self.assertEqual(error.exception.code, 2)

    @patch("codex_witness.cli.say")
    def test_selected_model_and_reasoning_reach_the_advisor(self, _say):
        server = Mock()
        server.rpc.side_effect = [
            {"thread": {}}, {"goal": None}, {"data": []}, {"config": {}},
            {"model": "gpt-6.2-sol", "thread": {"id": "witness"}},
            {"turn": {"id": "review"}},
        ]
        advisor = Advisor(server, "main", 60, "/tmp", "gpt-6.2-sol", "medium")
        method, params = server.rpc.call_args.args
        self.assertEqual(method, "thread/start")
        self.assertEqual(params["model"], "gpt-6.2-sol")
        self.assertEqual(params["config"]["model_reasoning_effort"], "medium")
        advisor.turn = "active"
        advisor.add({"type": "agentMessage", "id": "proposal", "text": "Я добавлю новую таблицу."})
        advisor.check()
        method, params = server.rpc.call_args.args
        self.assertEqual(method, "turn/start")
        self.assertEqual((params["threadId"], params["model"], params["effort"]),
                         ("witness", "gpt-6.2-sol", "medium"))


class ServerTest(unittest.TestCase):
    def test_initialize_reports_installed_version(self):
        ws = Mock()
        ws.recv.return_value = '{"id": 1, "result": {}}'
        Server(ws)
        handshake = json.loads(ws.send.call_args_list[0].args[0])
        self.assertEqual(handshake["method"], "initialize")
        self.assertEqual(handshake["params"]["clientInfo"]["version"], version("codex-witness"))


class TaskContextTest(unittest.TestCase):
    @patch("codex_witness.cli.say")
    def test_review_keeps_trailing_task_conditions(self, _say):
        goal = "Export records.\n" + "example row\n" * 300 + "Keep the public schema."
        request = "Use these rows.\n" + "sample input\n" * 300 + "Check the export by reading it back."
        exact = "x" * 3200
        server = Mock()
        server.rpc.side_effect = [
            {"thread": {}}, {"goal": {"status": "active", "objective": goal}},
            {"data": []}, {"config": {}}, {"model": "test", "thread": {"id": "witness"}},
            {"turn": {"id": "review"}},
        ]
        advisor = Advisor(server, "main", 60, "/tmp", "test", "high")
        advisor.turn = "active"
        for item_id, text in [("one", exact), ("two", request)]:
            advisor.add({"type": "userMessage", "id": item_id, "content": [{"type": "text", "text": text}]})
        advisor.add({"type": "agentMessage", "id": "proposal", "text": "I will add a table."})
        advisor.check()

        method, params = server.rpc.call_args.args
        self.assertEqual(method, "turn/start")
        payload = json.loads(params["input"][0]["text"])
        unchanged, clipped = payload["recent_user_requests"]
        self.assertEqual(unchanged, exact)
        for full, excerpt, limit in [(request, clipped, 3200), (goal, payload["original_task_or_goal"], 2200)]:
            with self.subTest(limit=limit):
                self.assertEqual(len(excerpt), limit)
                self.assertTrue(excerpt.startswith(full.splitlines()[0]))
                self.assertTrue(excerpt.endswith(full.splitlines()[-1]))
                self.assertIn("\n[truncated]\n", excerpt)

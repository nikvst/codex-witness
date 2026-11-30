import io
import os
import unittest
from contextlib import redirect_stderr
from unittest.mock import Mock, patch

from codex_witness.cli import Advisor, parse_args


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

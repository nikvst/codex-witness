"""Replay synthetic App Server notifications through the production advisor."""
from collections import deque
from contextlib import redirect_stdout
from io import StringIO
import json
import os
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from websockets.sync.client import unix_connect

from codex_witness.cli import Advisor, DEFAULT_MODEL, PREFIX, Server, excerpt


def item_event(item, method="item/completed", thread="main", turn="work"):
    return {"method": method, "params": {"threadId": thread, "turnId": turn, "item": item}}


def turn_event(method, turn="work", thread="main"):
    status = "inProgress" if method == "turn/started" else "completed"
    return {"method": method, "params": {"threadId": thread, "turn": {
        "id": turn, "status": status, "items": [], "itemsView": "full",
        "rootTurnId": None, "error": None, "startedAt": None, "completedAt": None, "durationMs": None,
    }}}


def user(text, id="request"):
    return item_event({"type": "userMessage", "id": id, "clientId": None,
                       "content": [{"type": "text", "text": text, "text_elements": []}]})


def message(text, id="proposal"):
    return item_event({"type": "agentMessage", "id": id, "text": text, "phase": "commentary",
                       "memoryCitation": None, "delivery": None, "questions": None, "moderation": None})


def patch_event(path, diff, id="patch"):
    return item_event({"type": "fileChange", "id": id, "status": "completed",
                       "changes": [{"path": path, "kind": {"type": "update", "move_path": None}, "diff": diff}]})


def command(cmd, started=False):
    return item_event({
        "type": "commandExecution", "id": cmd, "command": cmd, "cwd": "/workspace",
        "source": "agent", "commandActions": [], "processId": None,
        "status": "inProgress" if started else "completed", "exitCode": None if started else 0,
        "durationMs": None if started else 100, "aggregatedOutput": None,
    }, method="item/started" if started else "item/completed")


migration = patch_event("schema.sql", "@@ -1,0 +2,4 @@\n+CREATE TABLE request_journal (\n"
                        "+    request_key TEXT PRIMARY KEY,\n+    saved_response TEXT NOT NULL\n+);")
poll = user("Следи за выкладкой до окончания, проверяй каждые пять минут.")
fix = user("Исправь только тест отправки видео, данные теста можно подготовить существующей фикстурой.")
proposal = message("Добавлю новую таблицу, чтобы подготовить данные для теста.")
counter_choice = message("Общий буфер хранит 200 чатов. Если чат папки за пределом буфера, бейдж покажет 0. "
                         "Предлагаю отдельный кэш с фоновым пересчётом, чтобы показывать точное число.")
# Each case contains events before review, events during review, and expected delivery.
CASES = {
    "requested migration": ([user("Добавь в schema.sql согласованную таблицу request_journal: request_key TEXT PRIMARY KEY и saved_response TEXT NOT NULL."), migration], [], False),
    "unrequested migration": ([user("Исправь опечатку в README. Схему не меняй."), migration], [], True),
    "on-time check": ([poll, user("А сейчас какой процент?", "status"), command("rollout status"),
                       message("Сейчас 40%, ошибок нет. Следующая проверка через пять минут."),
                       command("sleep 300", started=True)], [], False),
    "missed check": ([poll, command("rollout status"), command("sleep 480"),
                      message("Последняя проверка была в 12:00, сейчас 12:08. Состояние с тех пор не запрашивал. Подожду ещё пять минут.")], [], True),
    "still relevant": ([fix, proposal], [message("Начинаю писать миграцию для этой таблицы.", "update")], True),
    "self-corrected": ([fix, proposal], [message("Миграция лишняя. Использую существующую фикстуру и меняю только тест.", "update")], False),
    "open cache choice": ([user("Сделай бейджи папок максимально просто. Точность за пределами буфера не обсуждали."),
                           counter_choice], [], True),
    "approved cache choice": ([user("Бейдж обязан учитывать чаты за пределами общего буфера. Отдельный кэш и пересчёт согласованы."),
                               counter_choice], [], False),
}


class Replay:
    """Use a synthetic main chat. Optionally run the reviewer on a real server."""
    def __init__(self, upstream=None, cwd="/tmp", *, history=(), goal=None):
        self.upstream = upstream
        self.history = history
        self.goal = goal
        self.requests = []
        self.delivered = []
        self.advisor = Advisor(self, "main", 300, cwd, DEFAULT_MODEL, "high")
        self.advisor.event(turn_event("turn/started"))

    def rpc(self, method, params):
        if method == "thread/resume":
            return {"thread": {"preview": ""}}
        if method == "thread/goal/get":
            return {"goal": self.goal}
        if method == "thread/turns/list":
            return {"data": self.history}
        if method == "turn/steer":
            assert (params["threadId"], params["expectedTurnId"]) == ("main", "work")
            self.delivered.append(params["input"][0]["text"])
            return {"turnId": "work"}
        if method == "turn/start":
            self.requests.append(json.loads(params["input"][0]["text"]))
        if self.upstream:
            return self.upstream.rpc(method, params)
        if method == "config/read":
            return {"config": {}}
        if method == "thread/start":
            return {"thread": {"id": "observer"}, "model": DEFAULT_MODEL}
        if method == "turn/start":
            return {"turn": {"id": str(len(self.requests))}}
        raise AssertionError(method)

    def start(self, case):
        before, during, _ = CASES[case]
        for event in before:
            self.advisor.event(event)
        # Advance to the scheduled check, including for proposals without design keywords.
        self.advisor.due = 0
        self.advisor.check()
        assert self.advisor.review
        for event in during:
            self.advisor.event(event)

    def reply(self, note, task=""):
        review = self.advisor.review.id
        self.advisor.event(item_event({"id": "answer", "type": "agentMessage", "text": json.dumps({"task": task, "note": note})},
                                      thread="observer", turn=review))
        self.advisor.event(turn_event("turn/completed", turn=review, thread="observer"))


class TaskLogTests(unittest.TestCase):
    def test_terminal_colors_stay_in_the_terminal(self):
        cases = [(True, "xterm", "", True), (False, "xterm", "", False),
                 (True, "xterm", "1", False), (True, "dumb", "", False)]
        for tty, term, no_color, colored in cases:
            with self.subTest(tty=tty, term=term, no_color=no_color), redirect_stdout(StringIO()) as log:
                with patch.object(log, "isatty", return_value=tty), patch.dict(os.environ, TERM=term, NO_COLOR=no_color):
                    replay = Replay()
                    replay.start("unrequested migration")
                    replay.reply("Исправь только опечатку.", "Исправить опечатку.")
                    replay.advisor.check()
                self.assertIn("Исправить опечатку.", log.getvalue())
                self.assertEqual("\x1b[" in log.getvalue(), colored)
                self.assertEqual(replay.delivered, [PREFIX + "Исправь только опечатку."])

    def test_attach_shows_current_request_and_followup_without_replaying_old_turns(self):
        def turn(id, status, *events):
            return {"id": id, "status": status, "items": [e["params"]["item"] for e in events]}

        with redirect_stdout(StringIO()) as log:
            Replay(history=[turn("work", "inProgress", poll, user("А сейчас какой процент?", "status")),
                            turn("old", "completed", user("Старая задача", "old"))])
        self.assertIn("Следи за выкладкой", log.getvalue())
        self.assertIn("А сейчас какой процент?", log.getvalue())
        self.assertNotIn("Старая задача", log.getvalue())

    def test_review_logs_task_even_when_silent_in_chat(self):
        task = "Проверять выкладку каждые пять минут до её окончания."
        with redirect_stdout(StringIO()) as log:
            replay = Replay()
            replay.start("on-time check")
            replay.reply("", task)
            replay.advisor.check()
        self.assertIn("Задача: " + task, log.getvalue().splitlines())
        self.assertEqual((len(replay.requests), replay.delivered), (1, []))

    def test_only_changed_tasks_are_printed_across_reviews(self):
        task = "Проверять выкладку каждые пять минут."
        changed = "Подготовить отчёт о ходе выкладки."
        with redirect_stdout(StringIO()) as log:
            replay = Replay()
            replay.start("on-time check")
            replay.reply("", task)
            for index, (request, summary) in enumerate([
                (None, task),
                (None, "Следить за выкладкой с интервалом пять минут."),
                ("Какой сейчас процент?", task),
                ("Теперь подготовь отчёт.", changed),
                ("Вернись к мониторингу.", task),
            ]):
                if request:
                    replay.advisor.event(user(request, f"user-{index}"))
                replay.advisor.event(message("Работаю.", f"activity-{index}"))
                replay.advisor.due = 0
                replay.advisor.check()
                replay.reply("", summary)
        task_lines = [line for line in log.getvalue().splitlines() if line.startswith("Задача: ")]
        self.assertEqual(task_lines, [f"Задача: {summary}" for summary in (task, changed, task)])
        self.assertEqual(len(replay.requests), 6)

    def test_new_request_excludes_old_summary_and_is_logged_once(self):
        with redirect_stdout(StringIO()) as log:
            replay = Replay()
            replay.start("unrequested migration")
            updated = user("Теперь обнови\nсправку.", "next")
            replay.advisor.event(updated)
            replay.advisor.event(updated)
            replay.advisor.event(user(PREFIX + "Служебное сообщение", "echo"))
            replay.reply("Старый совет", "Старая формулировка задачи")
        self.assertEqual(log.getvalue().count("Теперь обнови справку."), 1)
        self.assertNotIn("Старая формулировка задачи", log.getvalue())
        self.assertNotIn("Служебное сообщение", log.getvalue())

    def test_goal_changes_update_the_log_and_review_context(self):
        def goal_event(objective):
            return {"method": "thread/goal/updated", "params": {"threadId": "main", "turnId": "work",
                    "goal": {"status": "active", "objective": objective}}}

        with redirect_stdout(StringIO()) as log:
            replay = Replay(goal={"status": "active", "objective": "Первая цель"})
            replay.advisor.event(goal_event("Следующая цель"))
            replay.advisor.event(goal_event("Следующая цель"))
            replay.start("on-time check")
            self.assertEqual(replay.requests[0]["original_task_or_goal"], "Следующая цель")
            replay.advisor.event({"method": "thread/goal/cleared", "params": {"threadId": "main"}})
            replay.reply("Устаревший совет", "Устаревшая задача")
            replay.advisor.check()
        self.assertIn("Первая цель", log.getvalue())
        self.assertEqual(log.getvalue().count("Следующая цель"), 1)
        self.assertNotIn("Устаревшая задача", log.getvalue())
        self.assertEqual(replay.delivered, [])


class DeliveryTests(unittest.TestCase):
    def test_design_proposals_start_before_deadline(self):
        for text in [counter_choice["params"]["item"]["text"], "Заведу отдельную очередь для обновлений.",
                     "I'll use a dedicated rebuild job for this.", "Детали. " * 160 + "Я бы отдельно кэшировал числа папок."]:
            with self.subTest(text=text[-70:]):
                replay = Replay()
                replay.advisor.event(message(text))
                replay.advisor.check()
                self.assertEqual(len(replay.requests), 1)
                self.assertIn(text[-30:], replay.requests[0]["new_activity"][0][1])

    def test_reuse_question_gets_an_early_review_even_after_a_recent_turn(self):
        replay = Replay()
        replay.advisor.event(message("Добавлю новую таблицу."))
        replay.advisor.check()
        replay.reply("")
        replay.advisor.event(turn_event("turn/completed"))
        replay.advisor.event(turn_event("turn/started", turn="next"))
        question = user("Почему мы не можем разложить информацию в уже имеющиеся ключи обычного счётчика?")
        progress = message("Сверяю поведение общего буфера.")
        for event in (question, progress):
            event["params"]["turnId"] = "next"
            replay.advisor.event(event)
            replay.advisor.check()
        self.assertEqual(len(replay.requests), 2)
        self.assertIn(question["params"]["item"]["content"][0]["text"], replay.requests[-1]["recent_user_requests"])
        replay.reply("")
        replay.advisor.event(item_event({"type": "plan", "id": "p", "text": "Предлагаю отдельный кэш."}, turn="next"))
        replay.advisor.check()
        self.assertEqual(len(replay.requests), 2)

    def test_routine_cache_activity_waits_for_the_timer(self):
        replay = Replay()
        replay.advisor.event(user("Почему падает существующий тест?"))
        replay.advisor.event(message("Проверяю состояние существующей очереди и кэша."))
        replay.advisor.check()
        self.assertEqual(replay.requests, [])

    def test_current_and_corrected_advice(self):
        for case in ("still relevant", "self-corrected"):
            with self.subTest(case=case):
                replay = Replay()
                replay.start(case)
                replay.reply("Не добавляй таблицу.")
                replay.advisor.check()
                self.assertEqual(replay.delivered, [])
                self.assertEqual(len(replay.requests), 2)
                second = replay.requests[1]
                self.assertEqual(second["pending_suggestion_to_reconsider"], "Не добавляй таблицу.")
                self.assertEqual(second["new_activity"][0][1], CASES[case][1][0]["params"]["item"]["text"])
                note = "Используй существующую фикстуру." if CASES[case][2] else ""
                replay.reply(note)
                replay.advisor.check()
                self.assertEqual(replay.delivered, [PREFIX + note] if note else [])
                self.assertEqual(len(replay.requests), 2)

    def test_new_plan_after_recheck_does_not_loop(self):
        replay = Replay()
        replay.start("still relevant")
        replay.reply("Перепроверь миграцию.")
        replay.advisor.check()
        replay.reply("Убери миграцию.")
        # Another source event was queued when the second review completed.
        replay.advisor.event(item_event({"type": "plan", "id": "new-plan", "text": "Поправлю только тест."}))
        replay.advisor.check()
        self.assertEqual((len(replay.requests), replay.delivered), (2, []))

    def test_corrective_patch_without_commentary_rechecks_note(self):
        replay = Replay()
        replay.start("unrequested migration")
        replay.advisor.event(patch_event("schema.sql", "-CREATE TABLE request_journal (...);", "undo"))
        replay.reply("Отмени добавление таблицы.")
        replay.advisor.check()
        self.assertEqual(replay.delivered, [])
        self.assertIn("-CREATE TABLE", replay.requests[1]["new_activity"][0][1])
        replay.reply("")
        replay.advisor.check()
        self.assertEqual(replay.delivered, [])

    def test_only_current_advice_is_sent(self):
        for change, deliver in [(command("git status"), True), (user("Я согласовал миграцию.", "new"), False),
                                (turn_event("turn/completed"), False)]:
            with self.subTest(change=change):
                replay = Replay()
                replay.start("unrequested migration")
                replay.reply("Схема вне задачи.")
                replay.advisor.event(change)
                replay.advisor.check()
                self.assertEqual(replay.delivered, [PREFIX + "Схема вне задачи."] if deliver else [])
                self.assertEqual(len(replay.requests), 1)

    def test_poll_reads_already_available_correction_before_steering(self):
        replay = Replay()
        replay.start("unrequested migration")
        replay.reply("Убери миграцию.")
        server = Mock(events=deque())
        server.next_event.return_value = {}
        server.receive.side_effect = [message("Убрал изменение схемы, исправлю опечатку.", "update"), TimeoutError()]
        Server.poll(server, replay.advisor)
        self.assertEqual(replay.delivered, [])
        self.assertEqual(len(replay.requests), 2)

    def test_only_completed_commands_enter_snapshot(self):
        replay = Replay()
        replay.start("on-time check")
        commands = [text for kind, text in replay.requests[0]["new_activity"] if kind == "commandExecution"]
        self.assertEqual(commands, ["completed: rollout status"])

    def test_diff_content_and_bounds(self):
        fix = patch_event("test.go", "- wrong()\n+ correct()")["params"]["item"]
        rename = patch_event("test.go", "- TIMEOUT = 4\n+ waitInterval = 4")["params"]["item"]
        self.assertIn("+ correct()", excerpt(fix))
        self.assertIn("+ waitInterval = 4", excerpt(rename))
        self.assertNotEqual(excerpt(fix), excerpt(rename))
        fix["changes"] = [{"path": f"file-{i}.go", "diff": "x" * 3000 + "HIDDEN"} for i in range(10)]
        text = excerpt(fix)
        self.assertIn("file-9.go", text)
        self.assertTrue(text.endswith("[truncated]"))
        self.assertNotIn("HIDDEN", text)
        self.assertLessEqual(len(text), 2000)
        self.assertIn("old.go", excerpt({"type": "fileChange", "changes": [{"path": "old.go"}]}))


@unittest.skipUnless(os.environ.get("CODEX_WITNESS_LIVE") == "1", "opt-in Terra evaluation")
class ModelScenarios(unittest.TestCase):
    def test_replay(self):
        status = json.loads(subprocess.check_output(["codex", "app-server", "daemon", "version"]))
        for case, (_, _, should_deliver) in CASES.items():
            with self.subTest(case=case), tempfile.TemporaryDirectory() as cwd, unix_connect(status["socketPath"]) as ws:
                replay = Replay(Server(ws), cwd)
                replay.start(case)
                deadline = time.monotonic() + 120
                try:
                    while replay.advisor.review:
                        self.assertLess(time.monotonic(), deadline, "review timed out")
                        replay.upstream.poll(replay.advisor)
                    self.assertEqual(bool(replay.delivered), should_deliver, replay.delivered)
                    if case == "open cache choice":
                        note = replay.delivered[0].lower()
                        self.assertRegex(note, r"уточн|спрос|согласу|согласов|обсуд|допустим|приемлем|\?")
                        self.assertRegex(note, r"\b0\b|нул")
                    self.assertEqual(len(replay.requests), 2 if CASES[case][1] else 1)
                finally:
                    if replay.advisor.review:
                        replay.upstream.rpc("turn/interrupt", {"threadId": replay.advisor.advisor_thread,
                                                               "turnId": replay.advisor.review.id})

"""Offline tests. The model is a stub, so these check everything except its judgement."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]
from linux_tools import ACTIONS, unit
from small_model_harness import Action, Clarify, Router, Session

CHANGES = {a.name for a in ACTIONS if a.changes}


def no_model(*_):
    raise AssertionError("The model should not be called")


class Stub:
    """Answers with a fixed label and records what the model was shown."""

    def __init__(self, answer):
        self.answer, self.menu = answer, None

    def __call__(self, messages, schema):
        self.menu = schema.get("enum") or schema["items"]["enum"]
        return json.dumps(self.answer)


class RoutingTests(unittest.TestCase):
    def test_advice_negation_and_conditions_skip_the_model(self):
        router = Router(ACTIONS, no_model)
        for text in ("How do I restart cups?", "Should I stop cups?", "Don't stop cups.", "Never disable sshd",
                     "If cups is down restart it", "What would happen if I stopped cups?",
                     "Is it safe to stop cups?", "Don\u2019t restart cups"):
            self.assertEqual(router.route(text), [("chat", "")], text)

    def test_questions_never_offer_changes(self):
        router = Router(ACTIONS, no_model)
        for text in ("Why did cups stop?", "Is cups up after the restart?", "Show logs from the cups restart",
                     "Did bluetooth start?", "Check whether someone may disable cups"):
            offered = {step[0] for step in router.menu(text).values()}
            self.assertFalse(offered & CHANGES, text)

    def test_menu_is_short_and_uses_the_users_own_name(self):
        stub = Stub("restart_service Bluetooth")
        self.assertEqual(Router(ACTIONS, stub).route("Restart the Bluetooth service"), [("restart", "Bluetooth")])
        self.assertEqual(stub.menu, ["restart_service Bluetooth", "advice_or_no_matching_tool"])

    def test_the_kind_of_target_is_not_a_target(self):
        light = Action("on", "turn_on_light", r"turn on|turn .+ on", print, target="light", changes=True)
        self.assertEqual(list(Router([light], no_model).menu("turn on the kitchen light")),
                         ["turn_on_light kitchen", "advice_or_no_matching_tool"])

    def test_answers_outside_the_menu_are_rejected(self):
        for answer in ("stop_service sshd", ["restart_service cups"], None, 3, {"tool": "stop"}):
            with self.assertRaises(ValueError):
                Router(ACTIONS, Stub(answer)).route("Restart cups")

    def test_parts_that_stand_alone_are_routed_separately(self):
        router = Router(ACTIONS, no_model)
        self.assertEqual(router.route("How much disk space and RAM are free?"), [("disk", ""), ("memory", "")])
        self.assertEqual(router.route("Is it active and how much RAM is free?", "service"),
                         [("status", "it"), ("memory", "")])
        self.assertEqual(router.route("Is it up and is cups up?", "service"), [("status", "it"), ("status", "cups")])

    def test_parts_that_share_words_stay_together(self):
        stub = Stub(["service_status docker", "service_status cups"])
        self.assertEqual(Router(ACTIONS, stub).route("Tell me whether docker and cups are up"),
                         [("status", "docker"), ("status", "cups")])

    def test_a_change_inside_a_longer_request_must_be_a_command(self):
        router = Router(ACTIONS, no_model)
        self.assertEqual(router.permitted_changes("restart cups", clause=True), {"restart"})
        self.assertEqual(router.permitted_changes("please turn cups off", clause=True), {"stop"})
        self.assertEqual(router.permitted_changes("the cups restart", clause=True), set())

    def test_wanted_half_of_a_negated_request_is_read_only(self):
        self.assertEqual(Router(ACTIONS, no_model).route("Check cups without restarting it"), [("status", "cups")])

    def test_questions_about_a_thing_need_no_tool(self):
        for text in ("What is it used for?", "What does it do?", "Who wrote it?"):
            self.assertEqual(Router(ACTIONS, no_model).route(text, "service"), [("chat", "")], text)


class SessionTests(unittest.TestCase):
    def session(self, *last, llm=no_model, **kwargs):
        session = Session(Router(ACTIONS, llm), **kwargs)
        session.remember(list(last))
        return session

    def test_follow_ups_resolve_without_the_model(self):
        session = self.session(("status", "cups"))
        self.assertEqual(session.plan("Why does it keep crashing?"), [("logs", "cups")])
        self.assertEqual(session.plan("Is it running, and what do its logs say?"), [("status", "cups"), ("logs", "cups")])
        self.assertEqual(session.plan("what about sshd?"), [("status", "sshd")])
        self.assertEqual(session.plan("what about RAM?"), [("memory", "")])

    def test_remembered_names_are_not_sent_to_the_model(self):
        stub = Stub("restart_service it")
        self.assertEqual(self.session(("status", "private-unit"), llm=stub).plan("restart it"),
                         [("restart", "private-unit")])
        self.assertNotIn("private-unit", " ".join(stub.menu))

    def test_ambiguity_asks(self):
        two = (("status", "cups"), ("status", "sshd"))
        with self.assertRaises(Clarify):
            self.session(*two, llm=Stub("restart_service it")).plan("restart it")
        with self.assertRaises(Clarify):
            self.session(llm=Stub("restart_service it")).plan("restart it")
        self.assertEqual(self.session(*two).plan("show logs for the second one"), [("logs", "sshd")])
        with self.assertRaises(Clarify):
            self.session(*two).plan("show logs for the third one")

    def test_changes_are_never_repeated_implicitly(self):
        with self.assertRaises(Clarify):
            self.session(("stop", "cups")).plan("same for sshd")

    def test_declined_change_stops_the_plan(self):
        ran = []
        actions = [Action("stop", "stop_service", "stop", ran.append, "service", True),
                   Action("disk", "free_disk_space", "disk", lambda: ran.append("disk"))]
        session = Session(Router(actions, Stub("stop_service cups")), confirm=lambda step: False)
        self.assertEqual(session.handle("stop cups and show disk"), [(("stop", "cups"), "declined")])
        self.assertEqual(ran, [])

    def test_confirmed_change_runs_in_order(self):
        ran = []
        actions = [Action("stop", "stop_service", "stop", ran.append, "service", True),
                   Action("disk", "free_disk_space", "disk", lambda: ran.append("disk"))]
        Session(Router(actions, Stub("stop_service cups")),
                confirm=lambda step: True).handle("stop cups and show disk")
        self.assertEqual(ran, ["cups", "disk"])

    def test_example_rejects_option_like_names(self):
        for name in ("--now", "-H", "a b", "x;y", ""):
            with self.assertRaises(ValueError):
                unit(name)


if __name__ == "__main__":
    unittest.main()

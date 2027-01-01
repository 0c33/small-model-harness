"""Conversation state, reference resolution, confirmation and execution."""
import re

from .router import CHAT, IT, PRONOUN

ORDINALS = ("first", "second", "third", "fourth", "fifth", "last")
ORDINAL = re.compile(r"\bthe (" + "|".join(ORDINALS) + r")(?: one| service| process)?\b", re.I)
REPEAT = re.compile(r"(?:what about|how about|same for|and|i meant) (?:the )?([\w@.:+-]+)", re.I)


class Clarify(Exception):
    """The request is ambiguous. Ask the user; run nothing."""


class Session:
    def __init__(self, router, confirm=lambda step: False, chat=None):
        self.router, self.confirm, self.chat = router, confirm, chat
        self.last = []  # steps of the previous plan, with real names

    def _focus(self):
        """Kind and distinct names of the most recent targets."""
        kind, names = None, []
        for action, target in self.last:
            this = self.router.actions[action].target
            if this is None:
                continue
            if this != kind:
                kind, names = this, []
            if target not in names:
                names.append(target)
        return kind, names

    def plan(self, text):
        """Choose steps and bind every reference before anything runs."""
        kind, names = self._focus()
        clean = " ".join(text.split()).rstrip(" .!?")
        repeat = REPEAT.fullmatch(clean)
        if repeat and kind and not PRONOUN.fullmatch(repeat[1]):
            steps = self._repeat(repeat[1])
            if steps:
                return steps
        index = None
        ordinal = ORDINAL.search(text)
        if ordinal and names:
            word = ordinal[1].casefold()
            index = len(names) - 1 if word == "last" else ORDINALS.index(word)
            if index >= len(names):
                raise Clarify("Known names, in order: " + ", ".join(names))
            text = ORDINAL.sub(IT, text, count=1)
        steps = self.router.route(text, kind)
        bound = []
        for action, target in steps:
            if target == IT:
                # "restart cups and show its logs": the name is in the same plan.
                here = list(dict.fromkeys(t for _, t in bound if t))
                options = here or names
                if index is not None:
                    target = names[index]
                elif len(options) == 1:
                    target = options[0]
                elif options:
                    raise Clarify(f"Which one for {action}? " + ", ".join(options))
                else:
                    raise Clarify(f"Name the target for {action}.")
            bound.append((action, target))
        return bound

    def _repeat(self, name):
        """Apply the previous check to another name. Never repeat a change."""
        if any(a.target is None and a.is_topic_word(name) for a in self.router.actions.values()):
            return [next((a.name, "") for a in self.router.actions.values()
                         if a.target is None and a.is_topic_word(name))]
        targeted = [a for a, t in self.last if t]
        if any(self.router.actions[a].changes for a in targeted):
            raise Clarify("Name the action too. Changes are never repeated implicitly.")
        return [(targeted[-1], name)]

    def remember(self, steps):
        self.last = [s for s in steps if s[0] != CHAT]

    def handle(self, text):
        """Plan and run. Returns [(step, result)]; stops if a change is declined."""
        steps = self.plan(text)
        if steps == [(CHAT, "")]:
            return [(steps[0], self.chat(text) if self.chat else None)]
        results = []
        for step in steps:
            action = self.router.actions[step[0]]
            if action.changes and not self.confirm(step):
                results.append((step, "declined"))
                break
            if action.run is None:
                raise ValueError(f"{action.name} has no function to run.")
            results.append((step, action.run(step[1]) if action.target else action.run()))
        self.remember([step for step, _ in results])
        return results

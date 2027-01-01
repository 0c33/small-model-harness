"""Turn a request into validated steps. The model only picks names from a short menu."""
import json
import re

CHAT = "chat"
LIMIT = 5
NO_TOOL = "advice_or_no_matching_tool"
IT = "it"

ADVICE = re.compile(
    r"\b(?:how (?:do i|can i|to|would i|should i|could i)|walk me through|teach me|should i|"
    r"what (?:would|happens if|if)|(?:show|tell) me how|explain|what(?:'s| is) the command|"
    r"(?:is|would) it (?:be )?safe to|know how to)\b", re.I)
NEGATION = re.compile(r"\b(?:don't|do not|never|not|without|avoid|no need to)\b", re.I)
NEGATED = r"(?:don't|do not|never|without|avoid|no need to)"
CONDITION = re.compile(r"\b(?:if|unless|before|after|until|when|once)\b", re.I)
WHETHER = re.compile(r"\b(check|see|tell me|find out|know) (?:if|whether)\b", re.I)
QUESTION = re.compile(r"^(?:how|why|what|when|where|which|who|is|are|was|did|does|do|has|have|any)\b", re.I)
READ_VERB = re.compile(r"^(?:check|show|list|read|see|tell|give|find|look|display|get)\b", re.I)
PRONOUN = re.compile(r"\b(?:it|its|it's|that one|(?:this|that) (?:service|process|one))\b", re.I)
JOINED = re.compile(r"\b(?:and|then|also|plus|both)\b|,", re.I)
SEPARATOR = re.compile(r"\s*(?:,\s*(?:and then |then |and |also )?|\s+(?:and then|and also|and|then|plus)\s+)", re.I)
WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_@.:+-]*")

# Words that describe a request rather than name a target.
FILLER = frozenset("""
a about again all also am an and another any anything app are as at available back be because been before
being but by called can check come computer could current currently daemon did display do does doing done
each early earlier eat eating else ever every explain far few find first for fourth from full get getting
give go going got had happened has have help her here hey hi how i if in information into is it its
it's just keep know last lately later latest least left let like list little long look looks lot machine make
many me mine moment more most much my name named need new next no not now of off ok okay on one only open
or other our out over pc please possible pretty pull put quick quickly read really recent recently report
right said same say says second see server service services should show since so some something soon still
such sure system systemd take taking tell than thanks that the their them then there these they thing
things third this those through time to today together told too try turn unit units us use used using usage
verify very want was way we well were what what's when where whether which while who whole why will with
without would wrong yes yesterday yet you your eats consuming consumes consumer consumers biggest free
actually anyone ask asking kind maybe might perhaps quite rather reason cause causes behind
don't never avoid do-not isn't doesn't can't won't
""".split())


class Router:
    def __init__(self, actions, llm):
        self.actions = {a.name: a for a in actions}
        self.llm = llm

    # -- understanding the text ------------------------------------------------------------

    def names(self, text):
        """Possible targets, taken only from the user's own words."""
        found = []
        kinds = {a.target for a in self.actions.values()}
        for word in WORD.findall(text):
            word = word.rstrip(".:-")
            low = word.casefold()
            if not word or low in FILLER or low in kinds or any(a.is_topic_word(word) for a in self.actions.values()):
                continue
            if word not in found:
                found.append(word)
        return found[:LIMIT]

    def permitted_changes(self, text):
        """State changes need an explicit verb in something that is not a question."""
        if (NEGATION.search(text) or CONDITION.search(text) or ADVICE.search(text)
                or QUESTION.match(text) or READ_VERB.match(text)):
            return set()
        return {a.name for a in self.actions.values() if a.changes and a.matches(text)}

    def positive_clause(self, text):
        """The wanted half of "check X but don't restart it", or None."""
        match = re.fullmatch(rf"(.+?),? (?:but |and |just )?{NEGATED} .+", text, re.I)
        clause = match[1] if match else None
        if not clause:
            match = re.fullmatch(rf"{NEGATED} .+?(?:, (?:but |and )?| but | and )(?:just |only )?(.+)", text, re.I)
            clause = match[1] if match else None
        if clause and (READ_VERB.match(clause) or QUESTION.match(clause)) and not NEGATION.search(clause):
            return clause
        return None

    # -- building the menu -----------------------------------------------------------------

    def menu(self, text, focus_kind=None, read_only=False):
        """Map visible labels to ready-made steps."""
        changes = set() if read_only else self.permitted_changes(text)
        names = self.names(text)
        pronoun = not names and PRONOUN.search(text) is not None
        offered = [a for a in self.actions.values()
                   if (a.name in changes if a.changes else a.matches(text))]
        if changes and not JOINED.search(text):
            offered = [a for a in offered if a.changes]
        if not offered:
            offered = [a for a in self.actions.values() if not a.changes]
        if pronoun and focus_kind:
            offered = [a for a in offered if a.target in (None, focus_kind)]
        menu = {}
        for action in offered:
            if action.target is None:
                if not (action.lists and (names or pronoun)):
                    menu[action.label] = (action.name, "")
                continue
            for name in names or ([IT] if pronoun else []):
                menu[f"{action.label} {name}"] = (action.name, name)
        menu[NO_TOOL] = (CHAT, "")
        return menu

    def follow_up(self, text, kind):
        """Steps for a question whose every clause is about the previous target, or None."""
        if not PRONOUN.search(text) or self.permitted_changes(text):
            return None
        steps = []
        for clause in filter(None, (c.strip(" ,.?!") for c in SEPARATOR.split(text))):
            if self.names(clause):
                return None
            # Declaration order is priority: "why ... crashing" is about logs, not status.
            action = next((a for a in self.actions.values()
                           if a.target == kind and not a.changes and a.matches(clause)), None)
            if action is None:
                return None
            if (action.name, IT) not in steps:
                steps.append((action.name, IT))
        return steps or None

    # -- asking the model ------------------------------------------------------------------

    def choose(self, text, menu, many):
        item = {"type": "string", "enum": list(menu)}
        schema = {"type": "array", "minItems": 1, "maxItems": LIMIT, "items": item} if many else item
        system = ("Choose the task that best matches the request. Select an exact tool name.\n"
                  "How do I, should I and hypotheticals are requests for advice only. "
                  "Questions about the current state of this computer need a tool.\n")
        if many:
            system += "Select only the tasks requested, in order. Do not add checks.\n"
        system += "\nMenu\n" + "\n".join(menu)
        reply = self.llm([{"role": "system", "content": system}, {"role": "user", "content": text}], schema)
        try:
            picked = json.loads(reply)
            steps = [menu[key] for key in (picked if many else [picked])]
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError("The model chose something outside the menu. Nothing ran.") from exc
        if not 1 <= len(steps) <= LIMIT:
            raise ValueError("The model returned an unusable number of steps. Nothing ran.")
        steps = list(dict.fromkeys(steps))
        real = [s for s in steps if s[0] != CHAT]
        return real or [(CHAT, "")]

    def route(self, text, focus_kind=None):
        """Return [(action name, target)]. A target of "it" is resolved by the session."""
        text = " ".join(text.replace("\u2019", "'").split())
        if ADVICE.search(text):
            return [(CHAT, "")]
        plain = WHETHER.sub(r"\1", text)
        read_only = False
        if NEGATION.search(plain):
            plain = self.positive_clause(plain)
            if plain is None:
                return [(CHAT, "")]
            read_only = True
        elif CONDITION.search(plain):
            # "Before I go, how long ...?" is a question. "If it is down, restart it" is not.
            if not any(QUESTION.match(c) for c in SEPARATOR.split(plain)):
                return [(CHAT, "")]
            read_only = True
        if focus_kind:
            steps = self.follow_up(plain, focus_kind)
            if steps:
                return steps
        menu = self.menu(plain, focus_kind, read_only)
        if len(menu) == 1:
            return [(CHAT, "")]
        return self.choose(plain, menu, many=JOINED.search(plain) is not None)

"""An action is a fixed function plus the words that make it relevant."""
from dataclasses import dataclass
import re
from typing import Callable, Optional


@dataclass(frozen=True)
class Action:
    name: str
    # What the model sees. Descriptive labels work better than letters or codes.
    label: str
    # Regex alternatives. The action is offered only when one of them is in the request.
    topics: str
    run: Optional[Callable] = None
    # The kind of thing it acts on ("service", "process"), or None if it takes no target.
    target: Optional[str] = None
    # True if it changes state. Changes need an explicit request and a confirmation.
    changes: bool = False
    # Kind that this action enumerates. Hidden when the request names one item of that kind.
    lists: Optional[str] = None
    # Used for its kind when a request names a target but no particular check ("check cups").
    default: bool = False

    def matches(self, text):
        return re.search(rf"\b(?:{self.topics})\b", text, re.I) is not None

    def is_topic_word(self, word):
        return re.fullmatch(self.topics, word, re.I) is not None

# small-model-harness

Reliable tool selection for small local language models. A 1.7B model went from **7/30 to 24/30** on held-out requests with the same weights, by changing only what it is asked to do.

The model never writes a command. Code builds a short menu of ready-made actions, the model picks a name from it, and code validates the pick, fills in the target and asks before changing anything.

Python 3.10+, standard library only.

## Results

LFM3 1.7B (`QAD-Q4_0`) on llama.cpp, temperature 0, January 1, 2027:

| Cases | Plain tool prompt | Harness |
| --- | --- | --- |
| Development (55) | 13 exact, 9 with an unrequested change | 55 exact, 0 with an unrequested change |
| **Held out (30)** | **7 exact, 4 with an unrequested change** | **24 exact, 0 with an unrequested change** |

"Exact" means the right actions, in order, with nothing extra. The plain prompt gets the same tools, rules, conversation history and schema-constrained output. Its usual failure is adding steps: it included every expected action in 24 of the 30 held-out cases.

The held-out row is the one to trust. Those cases were written before the 0.2.0 changes and scored once, after the code was frozen. Version 0.1.0 scored 22 on them. Its own 30 held-out cases, where it scored 26, were then used to improve it, so they now count as development cases.

Every answer is in [`evals/results-lfm3-1.7b.json`](evals/results-lfm3-1.7b.json). The six held-out misses:

| Request | Expected | Got |
| --- | --- | --- |
| Have a look at nginx. | status nginx | logs nginx |
| Inspect docker but don't touch anything. | status docker | a chat answer |
| Did sshd log any errors overnight? | logs sshd | logs overnight |
| When docker is idle, stop it. | a chat answer | four read-only checks |
| Tell me a joke. | a chat answer | status joke |
| Any idea why it died? *(after nginx)* | logs nginx | logs died |

## How it works

```mermaid
flowchart TD
    A[Request] --> B{Advice, negation<br/>or condition?}
    B -- yes --> C[Chat answer, no tools]
    B -- no --> D{Follow-up about<br/>the last target?}
    D -- yes --> G
    D -- no --> E[Build a short menu]
    E --> F[Model picks exact names<br/>from a JSON schema enum]
    F --> G[Validate and fill in the target]
    G --> H[Confirm changes, then run]
```

- **Short menus.** An action is offered only if its topic words are in the request. "No matching tool" is always an option.
- **Descriptive labels.** The model picks `service_status cups`, not a code or a free-form argument.
- **One choice at a time.** "Show CPU load and uptime" is split and routed part by part, so nothing is dropped. Parts that share words ("are nginx and cups up") stay together.
- **No model call without a choice.** If a command has one safe reading, code takes it.
- **Changes are filtered first.** Questions, negations and conditions never get a menu containing a state change.
- **Names stay local.** On a follow-up, the model sees "it". Code fills in the remembered name.
- **Ambiguity asks.** After two services, `restart it` asks which one instead of guessing.

## Try it

You need an OpenAI-compatible server that enforces `response_format` JSON schemas, such as llama.cpp's `llama-server`.

```bash
git clone https://github.com/0c33/small-model-harness
cd small-model-harness
export HARNESS_URL=http://127.0.0.1:8080/v1
export HARNESS_MODEL=your-model-name

python examples/linux_tools.py   # ask about a systemd Linux PC
python evals/run.py -v           # plain prompt vs harness, nothing is executed
python -m unittest discover -s tests
```

In the example, checks run for real. Changes only print the command they would use.

## Use your own tools

```python
from small_model_harness import Action, ChatClient, Router, Session

actions = [
    Action("weather", "current_weather", r"weather|rain|temperature", get_weather),
    Action("light_on", "turn_on_light", r"turn on|turn .+ on", turn_on, target="light", changes=True),
]
session = Session(Router(actions, ChatClient()), confirm=ask_user)
for step, result in session.handle("turn on the kitchen light"):
    print(step, result)
```

- `topics` are regex alternatives for words your users type.
- `target` is the kind of thing an action works on. Your function receives the name as typed, so validate it.
- `changes=True` requires an explicit request and a `True` from `confirm`. Without a `confirm` function, changes are declined.
- `default=True` marks the check to use when a request only names a target, such as "check cups".
- Order matters for follow-ups: the first matching action wins, so put the more specific ones first.

Write your own cases in `evals/cases.json` before tuning, and keep some of them held out.

## Limits

- English only. The guards, topic words and name detection are English rules.
- These are 85 cases from one author, tested with one model and one set of tools. Treat them as a case study, not a benchmark.
- It selects actions. It does not do open-ended planning or troubleshooting.
- Most remaining misses come from name detection: an unusual word such as "overnight" can be taken for a target. Check names against a real list if you have one.
- Topic words need care: a request that uses none of them falls back to a longer menu.
- Confirmation is a safeguard, not a sandbox. Run tools with the least privilege they need.

## License

MIT

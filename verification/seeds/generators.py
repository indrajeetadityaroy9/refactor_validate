"""Generators for extractions of fragments that hold a yield (lib/check_seeded_programs.py). GENERATORS: name -> a
program whose gen(log, n) yields inside a try/finally, uses the values sent to it, is closed or thrown into in the
middle of the fragment, or ends with a return. DRIVES: the step scripts run on gen(log, N) of the program before and
after (next, send v, throw E, close); every outcome and the log are compared."""

import dataclasses

N = 9  # the n every drive gives the generator
RUN = """

def run(n):
    return list(gen([], n))


if __name__ == "__main__":
    print(run(3))
"""
BODIES = {}
BODIES["try_finally"] = """
def gen(log, n):
    log.append("start")
    try:
        for i in range(n):
            if i % 2:
                x = yield i
                log.append(("got", x))
            elif i > 3:
                yield -i
            else:
                log.append(("skip", i))
    finally:
        log.append("fin")
    log.append("after")
    return "done"
"""
BODIES["send_used"] = """
def gen(log, n):
    acc = 0
    for i in range(n):
        if i % 3 == 0:
            v = yield acc
            acc += v if v else 0
        elif i % 3 == 1:
            v = yield -acc
            acc -= v or 1
        else:
            log.append(acc)
    log.append(("end", acc))
    return acc
"""
BODIES["throw_mid"] = """
def gen(log, n):
    i = 0
    while i < n:
        try:
            v = yield i
            if v == "boom":
                raise KeyError(v)
            elif v:
                log.append(v)
        except ValueError as e:
            log.append(("caught", str(e)))
            yield "recovered"
        i += 1
    log.append("out")
    return i
"""
BODIES["return_in_region"] = """
def gen(log, n):
    total = 0
    for i in range(n):
        if i > 4:
            log.append("early")
            return ("early", total)
        elif i % 2:
            total += yield i
        else:
            log.append(i)
    log.append("late")
    return ("late", total)
"""
BODIES["close_mid"] = """
def gen(log, n):
    log.append("open")
    try:
        for i in range(n):
            if i % 2:
                yield i
            elif i > 2:
                yield i * 10
            else:
                log.append(i)
    except GeneratorExit:
        log.append("exit")
        raise
    finally:
        log.append("closed")
"""
GENERATORS = {name: body + RUN for name, body in BODIES.items()}


@dataclasses.dataclass(frozen=True, slots=True)
class Step:
    op: str  # next, send, throw or close
    argument: object = None  # the value sent, or the name of the exception class thrown


NEXT, CLOSE = Step("next"), Step("close")
DRIVES = [
    [NEXT] * 12,
    [
        NEXT,
        Step("send", 2),
        Step("send", 3),
        Step("send", None),
        Step("send", 5),
        Step("send", 1),
        Step("send", 7),
        NEXT,
    ],
    [NEXT, NEXT, CLOSE, NEXT],
    [NEXT, Step("throw", "ValueError"), NEXT, Step("throw", "TypeError"), NEXT],
    [NEXT, Step("send", "boom"), NEXT],
    [NEXT, NEXT, Step("throw", "GeneratorExit"), NEXT],
]

"""Generators for extractions of fragments that hold a yield (lib/check_seeded_programs.py). GENERATORS: name -> a
program whose gen(log, n) yields inside a try/finally, uses the values sent to it, is closed or thrown into in the
middle of the fragment, or ends with a return. DRIVES: the step scripts run on the program before and after (next,
send v, throw E, close); every outcome and the log are compared."""

GENERATORS = {}
GENERATORS["try_finally"] = """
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
GENERATORS["send_used"] = """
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
GENERATORS["throw_mid"] = """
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
GENERATORS["return_in_region"] = """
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
GENERATORS["close_mid"] = """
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
for name in GENERATORS:
    GENERATORS[name] += """

def run(n):
    return list(gen([], n))


if __name__ == "__main__":
    print(run(3))
"""
DRIVES = [
    [("next",)] * 12,
    [("next",), ("send", 2), ("send", 3), ("send", None), ("send", 5), ("send", 1), ("send", 7), ("next",)],
    [("next",), ("next",), ("close",), ("next",)],
    [("next",), ("throw", "ValueError"), ("next",), ("throw", "TypeError"), ("next",)],
    [("next",), ("send", "boom"), ("next",)],
    [("next",), ("next",), ("throw", "GeneratorExit"), ("next",)],
]

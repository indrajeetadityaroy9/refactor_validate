"""Recursive programs for the stack depth bound (lib/check_seeded_programs.py; assumption A3). PROGRAMS: name -> a
program whose method `walk` recurses through the expression that stands for SITE in BODY, reached in a different way
per program: a stored bound method, a dispatch table, getattr, a callback given to sorted, map or functools.reduce, a
property, an operator method, an iterator. An extraction that holds that expression adds a stack frame to every level
of the recursion. run(tree) walks a tree. unbounded(program): the program whose recursion the stack alone bounds."""

BODY = """
    def walk(self, node, depth):
        if node is None:
            return 0
        total = 0
        for child in node.get("kids", []):
            if child.get("skip"):
                continue
            elif depth > 3:
                total += 1
            else:
                total += SITE
        return total + 1

    def leaf(self, node, depth=0):
        return 1
"""


BOUND = "depth > 3"  # the test of BODY that ends the recursion
NO_BOUND = "depth > 1000000"  # the same test at a depth no stack reaches


def unbounded(program: str) -> str:
    """The program with the recursion of `walk` bounded by the stack alone."""
    return program.replace(BOUND, NO_BOUND)


def prog(init: list[str], site: str, extra: str = "", head: str = "") -> str:
    """The program whose constructor runs the lines of init and whose recursion goes through the expression site;
    extra: more methods of the class; head: the imports."""
    return (
        head
        + "class P:\n    def __init__(self):\n        self.depth = 0\n"
        + "".join(f"        {line}\n" for line in init)
        + BODY.replace("SITE", site)
        + extra
        + """

def run(tree):
    return P().walk(tree, 0)


if __name__ == "__main__":
    print(run({"kids": [{"kids": [{}]}, {"skip": 1}]}))
"""
    )


SCORE = """
    def score(self, child):
        return self.walk(child, self.depth + 1)

    def flat(self, child):
        return 1
"""
ACC = """

class Acc:
    def __init__(self, p):
        self.p = p

    def __add__(self, child):
        return self.p.walk(child, self.p.depth + 1)

    def __iter__(self):
        yield self.p.walk(self.p.cur, self.p.depth + 1)
"""
PROGRAMS = {
    "stored_bound_method": prog(["self.handler = self.walk"], "self.handler(child, depth + 1)"),
    "dispatch_table": prog(['self.handlers = {"w": self.walk}'], 'self.handlers["w"](child, depth + 1)'),
    "getattr": prog([], 'getattr(self, "walk")(child, depth + 1)'),
    "callback_sorted": prog([], "len(sorted([child], key=self.score))", SCORE),
    "callback_map": prog([], "sum(map(self.score, [child]))", SCORE),
    "callback_reduce": prog(
        [],
        "functools.reduce(self.acc, [child], 0)",
        SCORE + "\n    def acc(self, a, c):\n        return a + self.score(c)\n",
        "import functools\n\n\n",
    ),
    "property": prog(
        ["self.cur = None"],
        "(setattr(self, 'cur', child) or self.sub)",
        "\n    @property\n    def sub(self):\n        return self.walk(self.cur, self.depth + 1)\n",
    ),
    "dunder_operator": prog(["self.acc = Acc(self)"], "(self.acc + child)") + ACC,
    "dunder_iter": prog(
        ["self.acc = Acc(self)", "self.cur = None"], "(setattr(self, 'cur', child) or sum(v for v in self.acc))"
    )
    + ACC,
}

"""Seeded pairs for the local syntax transformations (lib/check_syntax_transformations.py). SEEDED: Pair; `after` is
`before` with one statement rewritten as the rule would write it without checking the rule's condition. Where refused,
the two programs print different text and the validator must refuse the pair; each such pair is followed by its twin
without the hazard, which prints the same text and which the validator must accept, so the refusal is the hazard's.
FROZEN: programs for the exclusion of functions from refactoring."""

import dataclasses

YES = (
    "class Yes:\n    def __eq__(self, other):\n        return True\n\n    def __ne__(self, other):\n        return True\n\n"
    "    def __repr__(self):\n        return 'Yes()'\n\n\n"
)
FLIP = (
    "class Flip:\n    def __eq__(self, other):\n        global s\n        s = 2\n        for hook in HOOKS:\n"
    "            hook()\n        return False\n\n\nHOOKS = []\n\n\n"
)
SPY = (
    "LOG = []\n\n\nclass H:\n    _v = None\n\n    @property\n    def v(self):\n        LOG.append('get')\n"
    "        return self._v\n\n    @v.setter\n    def v(self, value):\n        LOG.append('set')\n"
    "        self._v = value\n\n\n"
)


# name -> program: with every function of the program excluded from refactoring the fixed point keeps no
# transformation and changes no text; with none excluded it keeps a syntax transformation (a rule applies): a `match`
# iff the target Python version has it
FROZEN = {
    "a ladder in a def the analyser folds into its frozen parent (a def under an if)": (
        "def outer(xs, flag):\n    total = 0\n    if flag:\n        def inner(s):\n            if s == 1:\n"
        '                return "one"\n            elif s == 2:\n                return "two"\n'
        '            return "other"\n        for x in xs:\n            if x > 2:\n                total += x\n'
        "            elif x:\n                total -= 1\n        label = inner(total)\n    else:\n        label = None\n"
        "    return total, label\n\n\nprint(outer([1, 2, 3], True), outer([], False))\n"
    ),
    "a ladder in a method of a class nested in a frozen function": (
        "def build(v):\n    class Box:\n        def kind(self, s):\n            if s == 1:\n                return 'one'\n"
        "            elif s == 2:\n                return 'two'\n            return 'other'\n    return Box().kind(v)\n\n\n"
        "print(build(1), build(2), build(3))\n"
    ),
    "a ladder in a frozen function's own body": (
        "def f(s):\n    if s == 1:\n        return 'one'\n    elif s == 2:\n        return 'two'\n    return 'other'\n\n\n"
        "print(f(1), f(2), f(3))\n"
    ),
}


@dataclasses.dataclass(frozen=True, slots=True)
class Pair:
    name: str
    rule: str  # the rule of reval.core.syntax the rewriting is written after
    function: str  # the qualified name of the function that holds the rewritten statement
    before: str
    after: str
    refused: bool  # the two programs print different text, and the validator must refuse the pair


def case(name: str, rule: str, function: str, head: str, x: str, y: str, tail: str, refused: bool) -> Pair:
    """The pair of the programs head + x + tail and head + y + tail."""
    return Pair(name, rule, function, head + x + tail, head + y + tail, refused)


SEEDED = [
    case(
        "ladder: the literal on the left (its __eq__ is asked first)",
        "ladder",
        "f",
        "class K(int):\n    def __eq__(self, other):\n        return False\n\n\n",
        "def f(s):\n    if 1.0 == s:\n        return 'one'\n    elif 2.0 == s:\n        return 'two'\n    return 'other'\n",
        "def f(s):\n    match s:\n        case 1.0:\n            return 'one'\n        case 2.0:\n            return 'two'\n    return 'other'\n",
        "\n\nprint(f(K(1)), f(1), f(2.0), f(3))\n",
        True,
    ),
    case(
        "ladder: the subject on the left",
        "ladder",
        "f",
        "class K(int):\n    def __eq__(self, other):\n        return False\n\n\n",
        "def f(s):\n    if s == 1.0:\n        return 'one'\n    elif s == 2.0:\n        return 'two'\n    return 'other'\n",
        "def f(s):\n    match s:\n        case 1.0:\n            return 'one'\n        case 2.0:\n            return 'two'\n    return 'other'\n",
        "\n\nprint(f(K(1)), f(1), f(2.0), f(3))\n",
        False,
    ),
    case(
        "ladder: the subject rebound in an arm that falls through",
        "ladder",
        "f",
        "",
        "def f(s):\n    out = []\n    if s == 1:\n        s = 2\n        out.append('one')\n    if s == 2:\n        out.append('two')\n    return out\n",
        "def f(s):\n    out = []\n    match s:\n        case 1:\n            s = 2\n            out.append('one')\n        case 2:\n            out.append('two')\n    return out\n",
        "\n\nprint(f(1), f(2), f(3))\n",
        True,
    ),
    case(
        "ladder: the subject rebound in an arm that returns",
        "ladder",
        "f",
        "",
        "def f(s):\n    out = []\n    if s == 1:\n        s = 2\n        return out + ['one', s]\n    if s == 2:\n        out.append('two')\n    return out\n",
        "def f(s):\n    out = []\n    match s:\n        case 1:\n            s = 2\n            return out + ['one', s]\n        case 2:\n            out.append('two')\n    return out\n",
        "\n\nprint(f(1), f(2), f(3))\n",
        False,
    ),
    case(
        "ladder: bodies that fall through to a test that also holds",
        "ladder",
        "f",
        "",
        "def f(s):\n    out = []\n    if s == 1:\n        out.append('int')\n    if s == 1.0:\n        out.append('float')\n    return out\n",
        "def f(s):\n    out = []\n    match s:\n        case 1:\n            out.append('int')\n        case 1.0:\n            out.append('float')\n    return out\n",
        "\n\nprint(f(1), f(1.0), f(2))\n",
        True,
    ),
    case(
        "ladder: the same tests as one chain",
        "ladder",
        "f",
        "",
        "def f(s):\n    out = []\n    if s == 1:\n        out.append('int')\n    elif s == 1.0:\n        out.append('float')\n    return out\n",
        "def f(s):\n    out = []\n    match s:\n        case 1:\n            out.append('int')\n        case 1.0:\n            out.append('float')\n    return out\n",
        "\n\nprint(f(1), f(1.0), f(2))\n",
        False,
    ),
    case(
        "ladder: None by equality, on an object whose __eq__ always answers True",
        "ladder",
        "f",
        YES,
        "def f(s):\n    if s == None:\n        return 'none'\n    elif s == 0:\n        return 'zero'\n    return 'other'\n",
        "def f(s):\n    match s:\n        case None:\n            return 'none'\n        case 0:\n            return 'zero'\n    return 'other'\n",
        "\n\nprint(f(Yes()), f(None), f(0), f(1))\n",
        True,
    ),
    case(
        "ladder: None by identity",
        "ladder",
        "f",
        YES,
        "def f(s):\n    if s is None:\n        return 'none'\n    elif s == 0:\n        return 'zero'\n    return 'other'\n",
        "def f(s):\n    match s:\n        case None:\n            return 'none'\n        case 0:\n            return 'zero'\n    return 'other'\n",
        "\n\nprint(f(Yes()), f(None), f(0), f(1))\n",
        False,
    ),
    case(
        "ladder: True by equality (1 == True)",
        "ladder",
        "f",
        "",
        "def f(s):\n    if s == True:\n        return 'true'\n    elif s == 0:\n        return 'zero'\n    return 'other'\n",
        "def f(s):\n    match s:\n        case True:\n            return 'true'\n        case 0:\n            return 'zero'\n    return 'other'\n",
        "\n\nprint(f(1), f(True), f(0), f(2))\n",
        True,
    ),
    case(
        "ladder: a name pattern (a capture)",
        "ladder",
        "f",
        "OTHER = 7\n\n\n",
        "def f(s):\n    if s == 1:\n        return 'one'\n    elif s == OTHER:\n        return 'other'\n    return 'none'\n",
        "def f(s):\n    match s:\n        case 1:\n            return 'one'\n        case OTHER:\n            return 'other'\n    return 'none'\n",
        "\n\nprint(f(1), f(7), f(5))\n",
        True,
    ),
    case(
        "ladder: a dotted constant",
        "ladder",
        "f",
        "class K:\n    OTHER = 7\n\n\n",
        "def f(s):\n    if s == 1:\n        return 'one'\n    elif s == K.OTHER:\n        return 'other'\n    return 'none'\n",
        "def f(s):\n    match s:\n        case 1:\n            return 'one'\n        case K.OTHER:\n            return 'other'\n    return 'none'\n",
        "\n\nprint(f(1), f(7), f(5))\n",
        False,
    ),
    case(
        "ladder: a global subject a comparison rebinds",
        "ladder",
        "f",
        FLIP,
        "def f(v):\n    global s\n    s = v\n    if s == 1:\n        return 'one'\n    elif s == 2:\n        return 'two'\n    return 'other'\n",
        "def f(v):\n    global s\n    s = v\n    match s:\n        case 1:\n            return 'one'\n        case 2:\n            return 'two'\n    return 'other'\n",
        "\n\nprint(f(Flip()), f(1), f(2))\n",
        True,
    ),
    case(
        "ladder: a local subject beside that comparison",
        "ladder",
        "f",
        FLIP,
        "def f(v):\n    s = v\n    if s == 1:\n        return 'one'\n    elif s == 2:\n        return 'two'\n    return 'other'\n",
        "def f(v):\n    s = v\n    match s:\n        case 1:\n            return 'one'\n        case 2:\n            return 'two'\n    return 'other'\n",
        "\n\nprint(f(Flip()), f(1), f(2))\n",
        False,
    ),
    case(
        "ladder: a captured subject a comparison rebinds through its closure",
        "ladder",
        "f",
        FLIP,
        "def f(s):\n    def flip():\n        nonlocal s\n        s = 2\n    HOOKS[:] = [flip]\n    if s == 1:\n        return 'one'\n    elif s == 2:\n        return 'two'\n    return 'other'\n",
        "def f(s):\n    def flip():\n        nonlocal s\n        s = 2\n    HOOKS[:] = [flip]\n    match s:\n        case 1:\n            return 'one'\n        case 2:\n            return 'two'\n    return 'other'\n",
        "\n\nprint(f(Flip()), f(1), f(2))\n",
        True,
    ),
    case(
        "ladder: a membership test as alternatives, on an int subclass (the tuple's item is asked first)",
        "ladder",
        "f",
        "class K(int):\n    def __eq__(self, other):\n        return False\n\n\n",
        "def f(s):\n    if s in (1.0, 2.0):\n        return 'low'\n    elif s == 3:\n        return 'three'\n    return 'other'\n",
        "def f(s):\n    match s:\n        case 1.0 | 2.0:\n            return 'low'\n        case 3:\n            return 'three'\n    return 'other'\n",
        "\n\nprint(f(K(1)), f(1), f(3))\n",
        True,
    ),
    case(
        "ladder: a membership test over int literals as alternatives",
        "ladder",
        "f",
        "class K(int):\n    def __eq__(self, other):\n        return False\n\n\n",
        "def f(s):\n    if s in (1, 2):\n        return 'low'\n    elif s == 3:\n        return 'three'\n    return 'other'\n",
        "def f(s):\n    match s:\n        case 1 | 2:\n            return 'low'\n        case 3:\n            return 'three'\n    return 'other'\n",
        "\n\nprint(f(K(1)), f(1), f(3), f(2.0), f(True))\n",
        False,
    ),
    case(
        "ladder: a membership test over a set as alternatives (an unhashable subject)",
        "ladder",
        "f",
        "",
        "def f(s):\n    try:\n        if s in {1, 2}:\n            return 'low'\n        elif s == 3:\n            return 'three'\n    except TypeError:\n        return 'unhashable'\n    return 'other'\n",
        "def f(s):\n    try:\n        match s:\n            case 1 | 2:\n                return 'low'\n            case 3:\n                return 'three'\n    except TypeError:\n        return 'unhashable'\n    return 'other'\n",
        "\n\nprint(f([]), f(1), f(3))\n",
        True,
    ),
    case(
        "split: an elif after an arm that falls through",
        "split",
        "f",
        "",
        "def f(a, b):\n    out = []\n    if a:\n        out.append('a')\n    elif b:\n        out.append('b')\n    return out\n",
        "def f(a, b):\n    out = []\n    if a:\n        out.append('a')\n    if b:\n        out.append('b')\n    return out\n",
        "\n\nprint(f(1, 1), f(0, 1), f(1, 0))\n",
        True,
    ),
    case(
        "split: an elif after an arm that returns",
        "split",
        "f",
        "",
        "def f(a, b):\n    out = []\n    if a:\n        return out + ['a']\n    elif b:\n        out.append('b')\n    return out\n",
        "def f(a, b):\n    out = []\n    if a:\n        return out + ['a']\n    if b:\n        out.append('b')\n    return out\n",
        "\n\nprint(f(1, 1), f(0, 1), f(1, 0))\n",
        False,
    ),
    case(
        "split: an arm that leaves under a with that may swallow the raise",
        "split",
        "f",
        "import contextlib\n\n\n",
        "def f(a, b):\n    out = []\n    if a:\n        with contextlib.suppress(KeyError):\n            raise KeyError(a)\n    elif b:\n        out.append('b')\n    return out\n",
        "def f(a, b):\n    out = []\n    if a:\n        with contextlib.suppress(KeyError):\n            raise KeyError(a)\n    if b:\n        out.append('b')\n    return out\n",
        "\n\nprint(f(1, 1), f(0, 1), f(1, 0))\n",
        True,
    ),
    case(
        "conjunction: an else on the inner if",
        "conjunction",
        "f",
        "",
        "def f(a, b):\n    out = []\n    if a:\n        if b:\n            out.append('both')\n        else:\n            out.append('a alone')\n    return out\n",
        "def f(a, b):\n    out = []\n    if a and b:\n        out.append('both')\n    else:\n        out.append('a alone')\n    return out\n",
        "\n\nprint(f(1, 1), f(1, 0), f(0, 0))\n",
        True,
    ),
    case(
        "conjunction: an if that holds only an if",
        "conjunction",
        "f",
        "",
        "def f(a, b):\n    out = []\n    if a:\n        if b:\n            out.append('both')\n    return out\n",
        "def f(a, b):\n    out = []\n    if a and b:\n        out.append('both')\n    return out\n",
        "\n\nprint(f(1, 1), f(1, 0), f(0, 0))\n",
        False,
    ),
    case(
        "conjunction: a second statement in the outer if",
        "conjunction",
        "f",
        "",
        "def f(a, b):\n    out = []\n    if a:\n        if b:\n            out.append('both')\n        out.append('a')\n    return out\n",
        "def f(a, b):\n    out = []\n    if a and b:\n        out.append('both')\n        out.append('a')\n    return out\n",
        "\n\nprint(f(1, 1), f(1, 0), f(0, 0))\n",
        True,
    ),
    case(
        "conjunction: the operands in the other order",
        "conjunction",
        "f",
        "def t(name, v, log):\n    log.append(name)\n    return v\n\n\n",
        "def f(a, b):\n    out = []\n    if t('a', a, out):\n        if t('b', b, out):\n            out.append('both')\n    return out\n",
        "def f(a, b):\n    out = []\n    if t('b', b, out) and t('a', a, out):\n        out.append('both')\n    return out\n",
        "\n\nprint(f(1, 1), f(1, 0), f(0, 0))\n",
        True,
    ),
    case(
        "swap: None by equality, on an object whose __eq__ and __ne__ always answer True",
        "swap",
        "f",
        YES,
        "def f(s):\n    return 'empty' if s == None else 'full'\n",
        "def f(s):\n    return 'full' if s != None else 'empty'\n",
        "\n\nprint(f(Yes()), f(None), f(0))\n",
        True,
    ),
    case(
        "swap: None by identity",
        "swap",
        "f",
        YES,
        "def f(s):\n    return 'empty' if s is None else 'full'\n",
        "def f(s):\n    return 'full' if s is not None else 'empty'\n",
        "\n\nprint(f(Yes()), f(None), f(0))\n",
        False,
    ),
    case(
        "swap: the arms swapped under the same test",
        "swap",
        "f",
        "",
        "def f(s):\n    return 'empty' if s is None else 'full'\n",
        "def f(s):\n    return 'full' if s is None else 'empty'\n",
        "\n\nprint(f(None), f(0))\n",
        True,
    ),
    case(
        "default: None by equality, on an object whose __eq__ always answers True",
        "default",
        "f",
        YES,
        "def f(s):\n    if s == None:\n        s = 'default'\n    return s\n",
        "def f(s):\n    s = s if s is not None else 'default'\n    return s\n",
        "\n\nprint(f(Yes()), f(None), f(0))\n",
        True,
    ),
    case(
        "default: None by identity",
        "default",
        "f",
        YES,
        "def f(s):\n    if s is None:\n        s = 'default'\n    return s\n",
        "def f(s):\n    s = s if s is not None else 'default'\n    return s\n",
        "\n\nprint(f(Yes()), f(None), f(0))\n",
        False,
    ),
    case(
        "default: an attribute behind a property",
        "default",
        "f",
        SPY,
        "def f(h):\n    if h.v is None:\n        h.v = 1\n    return h.v\n",
        "def f(h):\n    h.v = h.v if h.v is not None else 1\n    return h.v\n",
        "\n\nh = H()\nprint(f(h), f(h), LOG)\n",
        True,
    ),
    case(
        "default: a name of a class body whose namespace sees every store",
        "default",
        "f.Body",
        "LOG = []\n\n\nclass Spy(dict):\n    def __setitem__(self, k, v):\n        LOG.append(k)\n        super().__setitem__(k, v)\n\n\n"
        "class M(type):\n    @classmethod\n    def __prepare__(mcs, name, bases):\n        return Spy()\n\n\n",
        "def f(v):\n    class Body(metaclass=M):\n        s = v\n        if s is None:\n            s = 1\n    return Body.s\n",
        "def f(v):\n    class Body(metaclass=M):\n        s = v\n        s = s if s is not None else 1\n    return Body.s\n",
        "\n\nprint(f(None), f(2), [k for k in LOG if k == 's'])\n",
        True,
    ),
    case(
        "return: a return None that does not end the body",
        "return",
        "f",
        "",
        "def f(a):\n    out = []\n    if a:\n        out.append('early')\n        return None\n    out.append('rest')\n    print(out)\n",
        "def f(a):\n    out = []\n    if a:\n        out.append('early')\n    out.append('rest')\n    print(out)\n",
        "\n\nprint(f(1), f(0))\n",
        True,
    ),
    case(
        "return: the return None that ends the body",
        "return",
        "f",
        "",
        "def f(a):\n    out = []\n    if a:\n        out.append('early')\n    out.append('rest')\n    print(out)\n    return None\n",
        "def f(a):\n    out = []\n    if a:\n        out.append('early')\n    out.append('rest')\n    print(out)\n",
        "\n\nprint(f(1), f(0))\n",
        False,
    ),
    case(
        "return: a returned value dropped",
        "return",
        "f",
        "",
        "def f(a):\n    print(a)\n    return 0\n",
        "def f(a):\n    print(a)\n",
        "\n\nprint(f(1), f(0))\n",
        True,
    ),
]

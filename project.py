"""
CodeLens: a small programming language you can see inside, written in Python.

The interpreter works in three stages:
    1. tokenize(source)   -> list of Token        (lexical analysis)
    2. parse(tokens)      -> abstract syntax tree (recursive-descent parser)
    3. evaluate(node, env)-> value                (tree-walking interpreter)

CodeLens supports numbers, numbers with units (5 km), strings, booleans, nil,
lists, variables, operators, if/else, while and for loops, functions with
recursion and closures, built-in tests (test / expect), English or Roman-Urdu
keywords, and built-in functions like print, len and range.

While a program runs, the interpreter can also record what happened: every
step, how often each line ran, the last value on each line, where each value
came from, and every function call. The web playground uses this to let you
look inside your code.

Usage:
    python project.py                 start the interactive REPL
    python project.py program.lens    run a CodeLens program
    python project.py --tokens FILE   show the tokens of a program
    python project.py --ast FILE      show the syntax tree of a program
    python project.py --explain FILE  explain a program line by line
    python project.py --web           start the web playground
"""

import argparse
import difflib
import math
import pprint
import re
import sys
from dataclasses import dataclass

KEYWORDS = {"let", "fn", "return", "if", "else", "while", "for", "in",
            "true", "false", "nil", "and", "or", "not", "test", "expect"}

# Roman-Urdu keywords. The tokenizer turns each one into its English keyword,
# so the rest of the interpreter never needs to know which language was used.
URDU_KEYWORDS = {
    "rakho": "let", "kaam": "fn", "wapas": "return", "agar": "if", "warna": "else",
    "jab_tak": "while", "har": "for", "mein": "in", "sach": "true", "jhoot": "false",
    "khali": "nil", "aur": "and", "ya": "or", "nahi": "not", "jaanch": "test", "umeed": "expect",
}
URDU_BUILTINS = {"likho": "print", "lambai": "len", "ginti": "range", "daalo": "push",
                 "nikalo": "pop", "lafz": "str", "adad": "num", "qisam": "type", "pucho": "input"}

TWO_CHAR_OPS = {"==", "!=", "<=", ">="}
ONE_CHAR_OPS = set("+-*/%=<>(){}[],;")

# Units: name -> (how many base units it is, which base unit it measures)
UNITS = {
    "mm": (0.001, "m"), "cm": (0.01, "m"), "m": (1, "m"), "km": (1000, "m"),
    "g": (0.001, "kg"), "kg": (1, "kg"),
    "s": (1, "s"), "min": (60, "s"), "h": (3600, "s"), "day": (86400, "s"),
    "rs": (1, "rs"),
}

TRACE_CALL_LIMIT = 300        # most function calls recorded for the call tree
ORIGIN_HISTORY_LIMIT = 200    # most assignments remembered per variable for "why?"

# Everything the interpreter records while a program runs. reset_state() sets it
# up before each run; when a field is None that kind of recording is switched off.
state = {}


def reset_state(step_limit=None, trace_limit=0, output=None, insight=False):
    state.clear()
    state.update(
        limit=step_limit, used=0,                 # step counting / infinite-loop guard
        line=0,                                   # line of the statement running now
        records=[] if trace_limit else None,      # step-by-step trace
        trace_limit=trace_limit, output=output,
        calls=[] if trace_limit else None,        # call tree (step mode only)
        call_stack=[],
        line_counts={} if insight else None,      # heatmap
        line_values={} if insight else None,      # live values
        origins={} if insight else None,          # where each value came from ("why?")
        reads=[],                                 # variables read while working out a value
        tests=[],                                 # results of test blocks
        test_depth=0,
    )


reset_state()


class CodeLensError(Exception):
    """Any error in a CodeLens program (syntax or runtime)."""


class TestFailure(Exception):
    """Raised by a failed 'expect' inside a test block."""


@dataclass
class Token:
    type: str      # NUMBER, STRING, IDENT, KEYWORD, OP or EOF
    value: object
    line: int


def main():
    parser = argparse.ArgumentParser(description="Run CodeLens programs or start the CodeLens REPL.")
    parser.add_argument("file", nargs="?", help="a .lens file to run (omit to start the REPL)")
    parser.add_argument("--tokens", action="store_true", help="print the tokens and stop")
    parser.add_argument("--ast", action="store_true", help="print the syntax tree and stop")
    parser.add_argument("--explain", action="store_true", help="explain the program line by line")
    parser.add_argument("--web", action="store_true", help="start the CodeLens web playground")
    parser.add_argument("--share", action="store_true",
                        help="with --web: let other devices on your network join (for live coding)")
    args = parser.parse_args()

    sys.setrecursionlimit(10000)

    if args.web:
        from web import app            # imported here so the CLI works without Flask
        host = "0.0.0.0" if args.share else "127.0.0.1"
        print("CodeLens running at http://127.0.0.1:5000  (Ctrl+C to stop)")
        if args.share:
            print("Others on your network can join at http://<this computer's IP address>:5000")
        app.run(host=host, port=5000, debug=False, threaded=True)
        return

    if not args.file:
        repl()
        return

    try:
        with open(args.file, encoding="utf-8") as file:
            source = file.read()
    except FileNotFoundError:
        sys.exit(f"File not found: {args.file}")

    try:
        tokens = tokenize(source)
        if args.tokens:
            for token in tokens:
                print(f"line {token.line:<4} {token.type:<8} {token.value!r}")
            return
        tree = parse(tokens)
        if args.ast:
            pprint.pprint(tree, width=100)
            return
        if args.explain:
            for item in explain_program(source):
                print(f"line {item['line']:<4} {item['text']}")
            return
    except CodeLensError as error:
        print_error(str(error))
        sys.exit(1)

    def keyboard_input(prompt=""):
        try:
            return input(prompt)
        except EOFError:
            raise CodeLensError("the program asked for input, but no input was given") from None

    result = run_traced(source, read_input=keyboard_input, output=print)
    print_test_results(result["tests"])
    if result["error"]:
        print_error(result["error"])
        sys.exit(1)


def print_error(message):
    print(f"Error: {message}", file=sys.stderr)
    hint = explain_error(message)
    if hint:
        print(f"Hint: {hint}", file=sys.stderr)


def print_test_results(tests):
    if not tests:
        return
    print()
    for test in tests:
        mark = "PASS" if test["passed"] else "FAIL"
        print(f"[{mark}] {test['name']}" + ("" if test["passed"] else f" - {test['message']}"))
    passed = sum(test["passed"] for test in tests)
    print(f"{passed} of {len(tests)} tests passed")


# ======================= Stage 1: the tokenizer =======================

def tokenize(source):
    """Split CodeLens source code into a list of Tokens, ending with an EOF token."""
    tokens = []
    i, line = 0, 1
    while i < len(source):
        char = source[i]

        if char == "\n":
            line += 1
            i += 1
        elif char.isspace():
            i += 1
        elif char == "#":                                   # comment to end of line
            while i < len(source) and source[i] != "\n":
                i += 1
        elif char.isdigit():
            start = i
            while i < len(source) and (source[i].isdigit() or source[i] == "."):
                i += 1
            text = source[start:i]
            if text.count(".") > 1 or text.endswith("."):
                raise CodeLensError(f"line {line}: invalid number '{text}'")
            tokens.append(Token("NUMBER", float(text) if "." in text else int(text), line))
        elif char.isalpha() or char == "_":
            start = i
            while i < len(source) and (source[i].isalnum() or source[i] == "_"):
                i += 1
            word = URDU_KEYWORDS.get(source[start:i], source[start:i])
            tokens.append(Token("KEYWORD" if word in KEYWORDS else "IDENT", word, line))
        elif char == '"':
            text, i, line = read_string(source, i + 1, line)
            tokens.append(Token("STRING", text, line))
        elif source[i:i + 2] in TWO_CHAR_OPS:
            tokens.append(Token("OP", source[i:i + 2], line))
            i += 2
        elif char in ONE_CHAR_OPS:
            tokens.append(Token("OP", char, line))
            i += 1
        else:
            raise CodeLensError(f"line {line}: unexpected character '{char}'")

    tokens.append(Token("EOF", None, line))
    return tokens


def read_string(source, i, line):
    """Read a string literal starting just after its opening quote."""
    escapes = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}
    start_line = line
    chars = []
    while i < len(source):
        char = source[i]
        if char == '"':
            return "".join(chars), i + 1, line
        if char == "\\" and i + 1 < len(source):
            next_char = source[i + 1]
            if next_char not in escapes:
                raise CodeLensError(f"line {line}: unknown escape '\\{next_char}'")
            chars.append(escapes[next_char])
            i += 2
            continue
        if char == "\n":
            line += 1
        chars.append(char)
        i += 1
    raise CodeLensError(f"line {start_line}: string is never closed")


# ======================= Stage 2: the parser =======================
#
# The syntax tree is made of plain tuples, for example
#   1 + 2 * 3   ->   ("binary", "+", ("num", 1), ("binary", "*", ("num", 2), ("num", 3)))
# Every statement is wrapped as ("at", line, statement).
#
# Operator precedence, lowest to highest:
#   =   or   and   == !=   < > <= >=   + -   * / %   unary - not   call/index

def parse(tokens):
    """Turn a list of Tokens into a ("program", [statements]) syntax tree."""
    return Parser(tokens).program()


class Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0
        self.function_depth = 0     # so 'return' is only allowed inside a function

    # ----- helpers -----
    def peek(self, offset=0):
        return self.tokens[min(self.pos + offset, len(self.tokens) - 1)]

    def advance(self):
        token = self.tokens[self.pos]
        if token.type != "EOF":
            self.pos += 1
        return token

    def check(self, value):
        token = self.peek()
        return token.type in ("OP", "KEYWORD") and token.value == value

    def match(self, *values):
        if any(self.check(v) for v in values):
            return self.advance()
        return None

    def expect(self, value):
        if self.check(value):
            return self.advance()
        token = self.peek()
        found = "end of file" if token.type == "EOF" else f"'{token.value}'"
        raise CodeLensError(f"line {token.line}: expected '{value}' but found {found}")

    def expect_ident(self, what):
        token = self.peek()
        if token.type != "IDENT":
            raise CodeLensError(f"line {token.line}: expected {what}")
        return self.advance().value

    # ----- statements -----
    def program(self):
        statements = []
        while self.peek().type != "EOF":
            statements.append(self.located_statement())
        return ("program", statements)

    def located_statement(self):
        """Wrap a statement as ("at", line, statement) so errors and the
        step-by-step debugger know which line is running."""
        line = self.peek().line
        return ("at", line, self.statement())

    def statement(self):
        if self.match("let"):
            name = self.expect_ident("a variable name after 'let'")
            self.expect("=")
            value = self.expression()
            self.expect(";")
            return ("let", name, value)
        if self.match("fn"):
            name = self.expect_ident("a function name after 'fn'")
            self.expect("(")
            params = []
            if not self.check(")"):
                params.append(self.expect_ident("a parameter name"))
                while self.match(","):
                    params.append(self.expect_ident("a parameter name"))
            self.expect(")")
            if len(set(params)) != len(params):
                raise CodeLensError(f"line {self.peek().line}: duplicate parameter in '{name}'")
            self.function_depth += 1
            body = self.block()
            self.function_depth -= 1
            return ("fn", name, params, body)
        if (token := self.match("return")):
            if self.function_depth == 0:
                raise CodeLensError(f"line {token.line}: 'return' outside a function")
            value = ("nil",) if self.check(";") else self.expression()
            self.expect(";")
            return ("return", value)
        if self.match("if"):
            return self.if_rest()
        if self.match("while"):
            self.expect("(")
            condition = self.expression()
            self.expect(")")
            return ("while", condition, self.block())
        if self.match("for"):
            self.expect("(")
            name = self.expect_ident("a loop variable after 'for ('")
            self.expect("in")
            iterable = self.expression()
            self.expect(")")
            return ("for", name, iterable, self.block())
        if (token := self.match("test")):
            if self.peek().type != "STRING":
                raise CodeLensError(f"line {token.line}: a test needs a name in quotes, "
                                    f'like test "adds numbers" {{ ... }}')
            name = self.advance().value
            return ("test", name, self.block())
        if self.match("expect"):
            condition = self.expression()
            self.expect(";")
            return ("expect", condition)
        if self.check("{"):
            return self.block()
        expr = self.expression()
        self.expect(";")
        return ("expr", expr)

    def if_rest(self):
        self.expect("(")
        condition = self.expression()
        self.expect(")")
        then_branch = self.block()
        else_branch = None
        if self.match("else"):
            else_branch = self.if_rest() if self.match("if") else self.block()
        return ("if", condition, then_branch, else_branch)

    def block(self):
        self.expect("{")
        statements = []
        while not self.check("}"):
            if self.peek().type == "EOF":
                raise CodeLensError(f"line {self.peek().line}: missing '}}'")
            statements.append(self.located_statement())
        self.expect("}")
        return ("block", statements)

    # ----- expressions -----
    def expression(self):
        return self.assignment()

    def assignment(self):
        target = self.logic_or()
        if self.check("="):
            line = self.advance().line
            value = self.assignment()            # right-associative: a = b = 1
            if target[0] in ("var", "index"):
                return ("assign", target, value)
            raise CodeLensError(f"line {line}: cannot assign to this")
        return target

    def binary_level(self, next_level, operators):
        left = next_level()
        while (token := self.match(*operators)):
            left = ("binary", token.value, left, next_level())
        return left

    def logic_or(self):
        left = self.logic_and()
        while self.match("or"):
            left = ("or", left, self.logic_and())
        return left

    def logic_and(self):
        left = self.equality()
        while self.match("and"):
            left = ("and", left, self.equality())
        return left

    def equality(self):
        return self.binary_level(self.comparison, ("==", "!="))

    def comparison(self):
        return self.binary_level(self.term, ("<", ">", "<=", ">="))

    def term(self):
        return self.binary_level(self.factor, ("+", "-"))

    def factor(self):
        return self.binary_level(self.unary, ("*", "/", "%"))

    def unary(self):
        if (token := self.match("-", "not")):
            return ("unary", token.value, self.unary())
        return self.call()

    def call(self):
        expr = self.primary()
        while True:
            if self.match("("):
                args = []
                if not self.check(")"):
                    args.append(self.expression())
                    while self.match(","):
                        args.append(self.expression())
                line = self.expect(")").line
                expr = ("call", expr, args, line)
            elif self.match("["):
                index = self.expression()
                self.expect("]")
                expr = ("index", expr, index)
            else:
                return expr

    def primary(self):
        token = self.advance()
        if token.type == "NUMBER":
            unit = self.peek()
            if unit.type == "IDENT" and unit.value in UNITS and unit.line == token.line:
                self.advance()                    # a number with a unit, like 5 km
                return ("qty", token.value, unit.value)
            return ("num", token.value)
        if token.type == "STRING":
            return ("str", token.value)
        if token.type == "IDENT":
            return ("var", token.value)
        if token.type == "KEYWORD" and token.value in ("true", "false"):
            return ("bool", token.value == "true")
        if token.type == "KEYWORD" and token.value == "nil":
            return ("nil",)
        if token.type == "OP" and token.value == "(":
            expr = self.expression()
            self.expect(")")
            return expr
        if token.type == "OP" and token.value == "[":
            items = []
            if not self.check("]"):
                items.append(self.expression())
                while self.match(","):
                    items.append(self.expression())
            self.expect("]")
            return ("list", items)
        found = "end of file" if token.type == "EOF" else f"'{token.value}'"
        raise CodeLensError(f"line {token.line}: unexpected {found}")


# ======================= Units =======================

def unit_info(label):
    """
    Work out how many base units a unit label is and what it measures.
    '5 km' -> (1000, {'m': 1});  'km/h' -> (1000/3600, {'m': 1, 's': -1}).
    Labels can combine units with * and / and powers like m^2.
    """
    factor, dims = 1.0, {}
    for sign, part in re.findall(r"([*/]?)\s*([a-z]+(?:\^-?\d+)?)", label):
        name, _, power = part.partition("^")
        if name not in UNITS:
            raise CodeLensError(f"unknown unit '{name}' (known units: {', '.join(UNITS)})")
        power = int(power or 1) * (-1 if sign == "/" else 1)
        size, base = UNITS[name]
        factor *= size ** power
        dims[base] = dims.get(base, 0) + power
    return factor, {base: p for base, p in dims.items() if p}


def dims_label(dims):
    """Build a label from base units, e.g. {'m': 1, 's': -1} -> 'm/s'."""
    top = [b + (f"^{p}" if p != 1 else "") for b, p in sorted(dims.items()) if p > 0]
    bottom = [b + (f"^{-p}" if p != -1 else "") for b, p in sorted(dims.items()) if p < 0]
    label = "*".join(top) or "1"
    return label + ("/" + "/".join(bottom) if bottom else "")


class Quantity:
    """A number with a unit. It is stored in base units (m, kg, s, rs) plus the
    label it should be shown in, so 5 km / 2 h shows as '2.5 km/h'."""

    def __init__(self, base, dims, label):
        self.base, self.dims, self.label = base, dims, label

    @classmethod
    def of(cls, value, label):
        factor, dims = unit_info(label)
        return cls(value * factor, dims, label)

    def amount(self):
        return self.base / unit_info(self.label)[0]

    def __repr__(self):
        return f"{format_number(self.amount(), 3)} {self.label}"


def format_number(number, places=6):
    number = round(number, places)
    if float(number).is_integer():
        return str(int(number))
    return f"{number:.{places}f}".rstrip("0").rstrip(".")


def simple_label(label):
    return "*" not in label and "/" not in label and "^" not in label


def quantity_op(op, left, right):
    """Arithmetic and comparison when at least one side has a unit."""
    lq, rq = isinstance(left, Quantity), isinstance(right, Quantity)
    if op in ("+", "-"):
        if not (lq and rq):
            raise CodeLensError(f"cannot {'add' if op == '+' else 'subtract'} a plain number "
                                f"and a quantity with units")
        if left.dims != right.dims:
            raise CodeLensError(f"cannot {'add' if op == '+' else 'subtract'} {left.label} "
                                f"and {right.label} (different kinds of units)")
        return Quantity(left.base + right.base if op == "+" else left.base - right.base,
                        left.dims, left.label)
    if op in ("*", "/"):
        if op == "/" and ((rq and right.base == 0) or (not rq and right == 0)):
            raise CodeLensError("division by zero")
        if lq and not rq:
            return Quantity(left.base * right if op == "*" else left.base / right, left.dims, left.label)
        if rq and not lq:
            if op == "*":
                return Quantity(left * right.base, right.dims, right.label)
            dims = {b: -p for b, p in right.dims.items()}
            return Quantity(left / right.base, dims, dims_label(dims))
        sign = 1 if op == "*" else -1
        dims = dict(left.dims)
        for base, power in right.dims.items():
            dims[base] = dims.get(base, 0) + sign * power
        dims = {b: p for b, p in dims.items() if p}
        value = left.base * right.base if op == "*" else left.base / right.base
        if not dims:
            return value                         # e.g. 5 km / 500 m = 10
        if simple_label(left.label) and simple_label(right.label):
            label = f"{left.label}{op}{right.label}"
        else:
            label = dims_label(dims)
        return Quantity(value, dims, label)
    if op in ("<", ">", "<=", ">="):
        if not (lq and rq) or left.dims != right.dims:
            raise CodeLensError(f"cannot compare {describe_type(left)} and {describe_type(right)}")
        return {"<": left.base < right.base, ">": left.base > right.base,
                "<=": left.base <= right.base, ">=": left.base >= right.base}[op]
    raise CodeLensError(f"cannot use '{op}' on quantities with units")


def describe_type(value):
    return value.label if isinstance(value, Quantity) else type_name(value)


# ======================= Stage 3: the interpreter =======================

class Environment:
    """A scope that maps names to values, linked to an enclosing scope."""

    def __init__(self, parent=None):
        self.values = {}
        self.parent = parent

    def define(self, name, value):
        self.values[name] = value

    def get(self, name):
        scope = self
        while scope:
            if name in scope.values:
                return scope.values[name]
            scope = scope.parent
        raise CodeLensError(f"undefined variable '{name}'{self.suggestion(name)}")

    def assign(self, name, value):
        scope = self
        while scope:
            if name in scope.values:
                scope.values[name] = value
                return
            scope = scope.parent
        raise CodeLensError(f"cannot assign to undefined variable '{name}' (use 'let' first)"
                            f"{self.suggestion(name)}")

    def names(self):
        scope, names = self, set()
        while scope:
            names.update(scope.values)
            scope = scope.parent
        return names

    def suggestion(self, name):
        """' (did you mean 'print'?)' when a similar name exists, else ''."""
        return did_you_mean(name, self.names())


def did_you_mean(name, candidates):
    matches = difflib.get_close_matches(name, sorted(candidates), n=1, cutoff=0.6)
    return f" (did you mean '{matches[0]}'?)" if matches else ""


class Function:
    """A user-defined CodeLens function. It remembers the scope it was made in (a closure)."""

    def __init__(self, name, params, body, closure):
        self.name, self.params, self.body, self.closure = name, params, body, closure

    def __repr__(self):
        return f"<fn {self.name}>"


class Builtin:
    def __init__(self, name, func, arity=None):
        self.name, self.func, self.arity = name, func, arity

    def __repr__(self):
        return f"<builtin {self.name}>"


class ReturnSignal(Exception):
    """Used to jump out of a function body when 'return' runs."""

    def __init__(self, value):
        self.value = value


def evaluate(node, env):
    """Run a syntax-tree node in the given environment and return its value."""
    kind = node[0]

    # ----- literals and variables -----
    if kind in ("num", "str", "bool"):
        return node[1]
    if kind == "qty":
        return Quantity.of(node[1], node[2])
    if kind == "nil":
        return None
    if kind == "list":
        return [evaluate(item, env) for item in node[1]]
    if kind == "var":
        if state["reads"]:
            state["reads"][-1].add(node[1])
        return env.get(node[1])

    # ----- operators -----
    if kind == "unary":
        value = evaluate(node[2], env)
        if node[1] == "not":
            return not is_truthy(value)
        if isinstance(value, Quantity):
            return Quantity(-value.base, value.dims, value.label)
        if not is_number(value):
            raise CodeLensError(f"cannot negate {type_name(value)}")
        return -value
    if kind == "binary":
        return binary_op(node[1], evaluate(node[2], env), evaluate(node[3], env))
    if kind == "and":
        left = evaluate(node[1], env)
        return evaluate(node[2], env) if is_truthy(left) else left
    if kind == "or":
        left = evaluate(node[1], env)
        return left if is_truthy(left) else evaluate(node[2], env)
    if kind == "index":
        return get_index(evaluate(node[1], env), evaluate(node[2], env))
    if kind == "assign":
        target, line = node[1], state["line"]
        value, deps = evaluate_tracked(node[2], env)
        if target[0] == "var":
            env.assign(target[1], value)
            remember_origin(target[1], value, deps, line=line)
        else:
            container, index_deps = evaluate_tracked(target[1], env)
            index, more_deps = evaluate_tracked(target[2], env)
            set_index(container, index, value)
            if target[1][0] == "var":
                remember_origin(target[1][1], container, deps | index_deps | more_deps, line=line)
        return value
    if kind == "call":
        callee = evaluate(node[1], env)
        args = [evaluate(arg, env) for arg in node[2]]
        try:
            return call_function(callee, args)
        except RecursionError:
            raise CodeLensError(f"line {node[3]}: too much recursion (stack overflow)")

    # ----- statements -----
    if kind == "program":
        result = None
        for statement in node[1]:
            result = evaluate(statement, env)
        return result
    if kind == "at":
        return run_statement(node, env)
    if kind == "expr":
        return evaluate(node[1], env)
    if kind == "let":
        line = state["line"]
        value, deps = evaluate_tracked(node[2], env)
        env.define(node[1], value)
        remember_origin(node[1], value, deps, line=line)
        return None
    if kind == "block":
        scope = Environment(env)
        for statement in node[1]:
            evaluate(statement, scope)
        return None
    if kind == "if":
        if is_truthy(evaluate(node[1], env)):
            evaluate(node[2], env)
        elif node[3] is not None:
            evaluate(node[3], env)
        return None
    if kind == "while":
        return run_while(node, env)
    if kind == "for":
        iterable, deps = evaluate_tracked(node[2], env)
        if not isinstance(iterable, (list, str)):
            raise CodeLensError(f"cannot loop over {type_name(iterable)}")
        for item in list(iterable):
            count_step()
            scope = Environment(env)
            scope.define(node[1], item)
            remember_origin(node[1], item, deps, note="loop variable")
            evaluate(node[3], scope)
        return None
    if kind == "fn":
        env.define(node[1], Function(node[1], node[2], node[3], env))
        return None
    if kind == "return":
        raise ReturnSignal(evaluate(node[1], env))
    if kind == "test":
        return run_test(node, env)
    if kind == "expect":
        return run_expect(node, env)

    raise CodeLensError(f"unknown syntax node '{kind}'")


def run_statement(node, env):
    """Run one ("at", line, statement): count it, record it, and add the line to errors."""
    line, statement = node[1], node[2]
    state["line"] = line
    count_step()
    if state["records"] is not None:
        record_step(line, env)
    if state["line_counts"] is not None:
        state["line_counts"][line] = state["line_counts"].get(line, 0) + 1
    try:
        result = evaluate(statement, env)
    except CodeLensError as error:
        if str(error).startswith("line "):
            raise
        raise CodeLensError(f"line {line}: {error}") from None
    if state["line_values"] is not None:
        remember_line_value(line, statement, env, result)
    return result


SAFE_BUILTINS = {"print", "len", "range", "push", "pop", "str", "num", "type", "to",
                 "likho", "lambai", "ginti", "daalo", "nikalo", "lafz", "adad", "qisam"}


def run_while(node, env):
    """
    Run a while loop, and catch loops that can never end. If one turn of the loop
    leaves every visible variable exactly as it was, the next turn will do exactly
    the same thing, forever. This check is only safe when the loop cannot change
    hidden state or read new input, so it is skipped when the loop calls a
    user-defined function or input(), or contains a 'return'.
    """
    condition, body = node[1], node[2]
    loop_line = state["line"]
    can_check = (only_safe_calls(condition) and only_safe_calls(body)
                 and not contains(body, "return"))
    while is_truthy(evaluate(condition, env)):
        count_step()
        before = snapshot(env) if can_check else None
        evaluate(body, env)
        if can_check and snapshot(env) == before:
            names = sorted(names_in(condition)[0])
            reason = (f"nothing inside the loop changes {', '.join(names)}" if names
                      else "nothing inside the loop stops it")
            raise CodeLensError(f"line {loop_line}: this loop never ends - one turn of the loop "
                                f"changes nothing, so its condition '{to_code(condition)}' "
                                f"stays true forever ({reason})")
    return None


def only_safe_calls(node):
    """True if every function call in this tree is a built-in that can't hide changes."""
    if isinstance(node, list):
        return all(only_safe_calls(item) for item in node)
    if not isinstance(node, tuple) or not node:
        return True
    if node[0] == "call" and not (node[1][0] == "var" and node[1][1] in SAFE_BUILTINS):
        return False
    return all(only_safe_calls(part) for part in node[1:])


def names_in(node):
    """The variable names an expression reads, and whether it calls a function."""
    names, has_call = set(), False
    stack = [node]
    while stack:
        item = stack.pop()
        if not isinstance(item, tuple) or not item:
            continue
        if item[0] == "var":
            names.add(item[1])
        elif item[0] == "call":
            has_call = True
        for part in item[1:]:
            if isinstance(part, tuple):
                stack.append(part)
            elif isinstance(part, list):
                stack.extend(p for p in part if isinstance(p, tuple))
    return names, has_call


def contains(node, kind):
    """Does a syntax tree contain a node of this kind anywhere?"""
    if isinstance(node, list):
        return any(contains(item, kind) for item in node)
    if not isinstance(node, tuple) or not node:
        return False
    return node[0] == kind or any(contains(part, kind) for part in node[1:])


def snapshot(env):
    """Every visible variable's value, as text, so two moments can be compared."""
    return [(row[0], row[2]) for row in variables_in(env)]


def run_test(node, env):
    """Run a test block. A failed expect or an error fails the test but not the program."""
    result = {"name": node[1], "line": state["line"], "passed": True, "message": ""}
    state["test_depth"] += 1
    try:
        evaluate(node[2], env)
    except TestFailure as failure:
        result.update(passed=False, message=str(failure))
    except CodeLensError as error:
        result.update(passed=False, message=f"error: {error}")
    finally:
        state["test_depth"] -= 1
    state["tests"].append(result)
    return None


def run_expect(node, env):
    """Check a condition. 'expect a == b;' reports both values when it fails."""
    condition, line = node[1], state["line"]
    if condition[0] == "binary" and condition[1] == "==":
        actual, expected = evaluate(condition[2], env), evaluate(condition[3], env)
        if values_equal(actual, expected):
            return None
        message = (f"line {line}: expected {to_display(expected, True)} "
                   f"but got {to_display(actual, True)}")
    else:
        if is_truthy(evaluate(condition, env)):
            return None
        message = f"line {line}: expected '{to_code(condition)}' to be true"
    if state["test_depth"]:
        raise TestFailure(message)
    raise CodeLensError(message.replace(": expected", ": expectation failed - expected", 1))


def count_step():
    """Count one step (a statement, loop turn or call). Stop if it goes over the limit."""
    state["used"] += 1
    if state["limit"] is not None and state["used"] > state["limit"]:
        raise CodeLensError("program ran too long (is there an infinite loop?)")


# ----- recording what happens (for the web playground) -----

def evaluate_tracked(node, env):
    """Evaluate an expression and also return the set of variable names it read."""
    if state["origins"] is None:
        return evaluate(node, env), set()
    state["reads"].append(set())
    try:
        value = evaluate(node, env)
    finally:
        deps = state["reads"].pop()
    if state["reads"]:
        state["reads"][-1].update(deps)
    return value, deps


def remember_origin(name, value, deps, note="", line=None):
    """Record that `name` got `value` on this line from the variables in `deps`."""
    origins = state["origins"]
    if origins is None:
        return
    history = origins.setdefault(name, [])
    history.append({"seq": state["used"], "line": state["line"] if line is None else line,
                    "value": to_display(value, True),
                    "deps": sorted(deps), "note": note})
    if len(history) > ORIGIN_HISTORY_LIMIT:
        del history[0]


def explain_origin(name, before=None, depth=0, seen=None):
    """
    Answer "why does this variable have its value?" as a tree:
    {name, line, value, note, from: [same for each variable it was made from]}.
    `before` limits the search to assignments that happened earlier.
    """
    seen = set() if seen is None else seen
    history = (state["origins"] or {}).get(name, [])
    record = next((r for r in reversed(history) if before is None or r["seq"] < before), None)
    if record is None:
        return None
    key = (name, record["seq"])
    node = {"name": name, "line": record["line"], "value": record["value"],
            "note": record["note"], "from": []}
    if key in seen or depth >= 6:
        return node
    seen.add(key)
    for dep in record["deps"]:
        child = explain_origin(dep, record["seq"] if dep == name else record["seq"] + 1,
                               depth + 1, seen)
        if child:
            node["from"].append(child)
    return node


def remember_line_value(line, statement, env, result):
    """Remember the value a line produced, for the live-values view."""
    text = None
    if statement[0] == "let":
        text = f"{statement[1]} = {to_display(env.get(statement[1]), True)}"
    elif statement[0] == "expr":
        expr = statement[1]
        if expr[0] == "assign":
            text = f"{to_code(expr[1])} = {to_display(result, True)}"
        elif expr[0] == "call" and expr[1] == ("var", "print"):
            text = None
        elif result is not None:
            text = f"→ {to_display(result, True)}"
    if text is not None:
        state["line_values"][line] = text[:80]


def variables_in(env):
    """
    List the user's variables visible from `env` as [name, type, value, items] rows,
    innermost scope first. `items` lists each item of a list (for drawing it), else None.
    Built-in functions are left out.
    """
    rows, seen = [], set()
    scope = env
    while scope:
        for name, value in scope.values.items():
            if name not in seen and not isinstance(value, Builtin):
                seen.add(name)
                items = [to_display(item, True) for item in value[:60]] \
                    if isinstance(value, list) else None
                rows.append([name, describe_type(value) if isinstance(value, Quantity)
                             else type_name(value), to_display(value, nested=True), items])
        scope = scope.parent
    return rows


def record_step(line, env):
    records = state["records"]
    if len(records) < state["trace_limit"]:
        records.append({"line": line, "vars": variables_in(env), "out": len(state["output"])})


def call_function(callee, args):
    count_step()
    if isinstance(callee, Builtin):
        if callee.arity is not None and len(args) not in callee.arity:
            raise CodeLensError(f"{callee.name}() got {len(args)} argument(s)")
        return callee.func(*args)
    if isinstance(callee, Function):
        if len(args) != len(callee.params):
            raise CodeLensError(f"{callee.name}() expects {len(callee.params)} "
                                f"argument(s) but got {len(args)}")
        scope = Environment(callee.closure)
        for name, value in zip(callee.params, args):
            scope.define(name, value)
            remember_origin(name, value, set(), note=f"argument of {callee.name}()")
        call = start_call_record(callee, args)
        result = None
        try:
            for statement in callee.body[1]:
                evaluate(statement, scope)
        except ReturnSignal as signal:
            result = signal.value
        finally:
            end_call_record(call)
        if call is not None:
            call["result"] = to_display(result, True)
        return result
    raise CodeLensError(f"{type_name(callee)} is not a function")


def start_call_record(callee, args):
    """Add a node to the call tree (only in step-by-step mode)."""
    calls = state["calls"]
    if calls is None:
        return None
    parent = state["call_stack"][-1] if state["call_stack"] else None
    call = None
    if len(calls) < TRACE_CALL_LIMIT:
        call = {"id": len(calls), "parent": parent["id"] if parent else None, "name": callee.name,
                "args": [to_display(a, True)[:30] for a in args], "result": None,
                "start": len(state["records"]), "end": None}
        calls.append(call)
    state["call_stack"].append(call or parent)
    return call


def end_call_record(call):
    if state["calls"] is None:
        return
    state["call_stack"].pop()
    if call is not None:
        call["end"] = len(state["records"])


# ----- helpers for values -----

def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_truthy(value):
    """nil, false, 0, "" and [] are false; everything else is true."""
    if value is None or value is False:
        return False
    if is_number(value):
        return value != 0
    if isinstance(value, Quantity):
        return value.base != 0
    if isinstance(value, (str, list)):
        return len(value) > 0
    return True


def type_name(value):
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "bool"
    if is_number(value):
        return "number"
    if isinstance(value, Quantity):
        return "quantity"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "list"
    return "function"


def binary_op(op, left, right):
    if op == "==":
        return values_equal(left, right)
    if op == "!=":
        return not values_equal(left, right)
    if isinstance(left, Quantity) or isinstance(right, Quantity):
        return quantity_op(op, left, right)
    if op == "+":
        if is_number(left) and is_number(right):
            return left + right
        if isinstance(left, str) and isinstance(right, str):
            return left + right
        if isinstance(left, list) and isinstance(right, list):
            return left + right
        raise CodeLensError(f"cannot add {type_name(left)} and {type_name(right)}")
    if op == "*" and isinstance(left, (str, list)) and is_number(right) and isinstance(right, int):
        return left * right
    if op in ("<", ">", "<=", ">="):
        same = (is_number(left) and is_number(right)) or \
               (isinstance(left, str) and isinstance(right, str))
        if not same:
            raise CodeLensError(f"cannot compare {type_name(left)} and {type_name(right)}")
        return {"<": left < right, ">": left > right,
                "<=": left <= right, ">=": left >= right}[op]
    if not (is_number(left) and is_number(right)):
        raise CodeLensError(f"cannot use '{op}' on {type_name(left)} and {type_name(right)}")
    if op == "-":
        return left - right
    if op == "*":
        return left * right
    if right == 0:
        raise CodeLensError("division by zero")
    if op == "/":
        result = left / right
        return int(result) if result.is_integer() and isinstance(left, int) \
            and isinstance(right, int) else result
    return left % right


def values_equal(left, right):
    if isinstance(left, Quantity) or isinstance(right, Quantity):
        return (isinstance(left, Quantity) and isinstance(right, Quantity)
                and left.dims == right.dims
                and math.isclose(left.base, right.base, rel_tol=1e-9, abs_tol=1e-12))
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    return left == right


def get_index(container, index):
    if not isinstance(container, (list, str)):
        raise CodeLensError(f"cannot index into {type_name(container)}")
    if not isinstance(index, int) or isinstance(index, bool):
        raise CodeLensError("index must be a whole number")
    if not -len(container) <= index < len(container):
        raise CodeLensError(f"index {index} is out of range (length {len(container)})")
    return container[index]


def set_index(container, index, value):
    if not isinstance(container, list):
        raise CodeLensError(f"cannot change items of {type_name(container)}")
    get_index(container, index)          # reuse the range and type checks
    container[index] = value


def to_display(value, nested=False):
    """Turn a CodeLens value into the text that print() shows."""
    if value is None:
        return "nil"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, float):
        return format_number(value) if value.is_integer() or abs(value) < 1e15 else str(value)
    if isinstance(value, str):
        return f'"{value}"' if nested else value
    if isinstance(value, list):
        return "[" + ", ".join(to_display(item, nested=True) for item in value) + "]"
    return str(value)


# ----- built-in functions -----

def make_globals(output=print, read_input=input):
    """Create the global scope with all built-in functions (and their Urdu names).
    `output` receives printed text and `read_input` supplies input() answers."""
    env = Environment()

    def lens_print(*args):
        output(" ".join(to_display(arg) for arg in args))

    def lens_len(value):
        if not isinstance(value, (str, list)):
            raise CodeLensError(f"len() needs a string or list, not {type_name(value)}")
        return len(value)

    def lens_range(*args):
        if not all(isinstance(a, int) and not isinstance(a, bool) for a in args):
            raise CodeLensError("range() needs whole numbers")
        return list(range(*args))

    def lens_push(items, value):
        if not isinstance(items, list):
            raise CodeLensError("push() needs a list")
        items.append(value)
        return items

    def lens_pop(items):
        if not isinstance(items, list) or not items:
            raise CodeLensError("pop() needs a non-empty list")
        return items.pop()

    def lens_num(value):
        if isinstance(value, Quantity):
            return lens_num(format_number(value.amount()))
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise CodeLensError(f"cannot convert {to_display(value, True)} to a number")
        return int(number) if number.is_integer() else number

    def lens_to(value, label):
        """to(5 km, "m") -> 5000 m;  to(5, "km") -> 5 km."""
        if not isinstance(label, str):
            raise CodeLensError('to() needs a unit in quotes, like to(distance, "m")')
        factor, dims = unit_info(label)
        if is_number(value):
            return Quantity(value * factor, dims, label)
        if not isinstance(value, Quantity):
            raise CodeLensError(f"to() needs a number or a quantity, not {type_name(value)}")
        if value.dims != dims:
            raise CodeLensError(f"cannot convert {value.label} to {label} (different kinds of units)")
        return Quantity(value.base, dims, label)

    builtins = [
        ("print", lens_print, None),
        ("len", lens_len, (1,)),
        ("range", lens_range, (1, 2, 3)),
        ("push", lens_push, (2,)),
        ("pop", lens_pop, (1,)),
        ("str", lambda v: to_display(v), (1,)),
        ("num", lens_num, (1,)),
        ("type", type_name, (1,)),
        ("input", lambda prompt="": read_input(prompt), (0, 1)),
        ("to", lens_to, (2,)),
    ]
    for name, func, arity in builtins:
        env.define(name, Builtin(name, func, arity))
    for urdu, english in URDU_BUILTINS.items():
        env.define(urdu, env.get(english))
    return env


def run(source, inputs=None, step_limit=None):
    """
    Run a whole CodeLens program and return everything it printed, as a list of lines.
    Raises CodeLensError if the program has an error.
    """
    lines, error = run_program(source, inputs, step_limit)
    if error:
        raise CodeLensError(error)
    return lines


def run_program(source, inputs=None, step_limit=None):
    """
    Run a program and never raise: return (printed_lines, error_message_or_None).
    Lines printed before an error are kept.
    """
    result = run_traced(source, inputs, step_limit)
    return result["output"], result["error"]


def run_traced(source, inputs=None, step_limit=None, trace_limit=0, read_input=None, output=None):
    """
    Run a program, record what happened, and return it all as a dictionary:
      output       printed lines (kept even if an error happens)
      error        the error message, or None;  error_line: its line, or None
      hint         a beginner-friendly explanation of the error (hint_ur: in Roman Urdu)
      variables    the global variables at the end, as [name, type, value, items] rows
      why          for each global variable, the tree of values it was made from
      steps        how many steps (statements, loop turns, calls) ran
      line_counts  how many times each line ran (for the heatmap)
      line_values  the last value each line produced (for live values)
      tests        the results of test blocks
      trace        if trace_limit > 0, one record per statement for step-by-step mode
      calls        if trace_limit > 0, the function-call tree
    `inputs` is a list of answers for input(); `step_limit` stops runaway loops.
    `read_input` and `output` replace those (the command line uses the real keyboard and screen).
    """
    lines = []
    answers = list(inputs or [])

    def answer_input(prompt=""):
        if not answers:
            raise CodeLensError("the program asked for input, but no input was given")
        answer = answers.pop(0)
        lines.append(f"{prompt}{answer}")      # show the prompt and answer like a terminal
        return answer

    def show(text):
        lines.append(text)
        if output:
            output(text)

    env = make_globals(show, read_input or answer_input)
    reset_state(step_limit, trace_limit, lines, insight=True)
    error = None
    try:
        evaluate(parse(tokenize(source)), env)
    except CodeLensError as lens_error:
        error = str(lens_error)
    except RecursionError:
        error = f"line {state['line']}: too much recursion (stack overflow)"

    trace = state["records"]
    if trace is not None:
        trace.append({"line": None, "vars": variables_in(env), "out": len(lines)})
    error_line = None
    if error and error.startswith("line "):
        error_line = int(error.split(":")[0].split()[1])
    variables = variables_in(env)
    result = {
        "output": lines, "error": error, "error_line": error_line,
        "hint": explain_error(error) if error else None,
        "hint_ur": explain_error(error, "ur") if error else None,
        "variables": variables,
        "why": {row[0]: explain_origin(row[0]) for row in variables if row[1] != "function"},
        "steps": state["used"], "line_counts": state["line_counts"],
        "line_values": state["line_values"], "tests": state["tests"],
        "trace": trace, "calls": state["calls"],
    }
    reset_state()
    return result


# ======================= Explaining code and errors =======================

OPERATOR_WORDS = {"+": "plus", "-": "minus", "*": "times", "/": "divided by", "%": "remainder after dividing by",
                  "==": "is equal to", "!=": "is not equal to", "<": "is less than", ">": "is greater than",
                  "<=": "is at most", ">=": "is at least"}


def to_code(node):
    """Turn a syntax-tree expression back into CodeLens code."""
    kind = node[0]
    if kind == "num":
        return to_display(node[1])
    if kind == "qty":
        return f"{to_display(node[1])} {node[2]}"
    if kind == "str":
        return '"' + node[1].replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if kind == "bool":
        return "true" if node[1] else "false"
    if kind == "nil":
        return "nil"
    if kind == "var":
        return node[1]
    if kind == "list":
        return "[" + ", ".join(to_code(item) for item in node[1]) + "]"
    if kind == "unary":
        inner = to_code(node[2])
        if node[2][0] in ("binary", "and", "or"):
            inner = f"({inner})"
        return f"not {inner}" if node[1] == "not" else f"-{inner}"
    if kind in ("binary", "and", "or"):
        op, left, right = (node[1], node[2], node[3]) if kind == "binary" else (kind, node[1], node[2])
        parts = []
        for side in (left, right):
            text = to_code(side)
            parts.append(f"({text})" if side[0] in ("binary", "and", "or", "assign") else text)
        return f"{parts[0]} {op} {parts[1]}"
    if kind == "index":
        return f"{to_code(node[1])}[{to_code(node[2])}]"
    if kind == "call":
        return f"{to_code(node[1])}(" + ", ".join(to_code(arg) for arg in node[2]) + ")"
    if kind == "assign":
        return f"{to_code(node[1])} = {to_code(node[2])}"
    return "..."


def describe(node, depth=0):
    """Describe an expression in plain English."""
    kind = node[0]
    if depth >= 2 and kind in ("binary", "and", "or", "call", "unary"):
        return to_code(node)
    if kind in ("num", "bool", "var", "qty", "nil"):
        return to_code(node)
    if kind == "str":
        return f"the text {to_code(node)}"
    if kind == "list":
        if not node[1]:
            return "an empty list"
        return f"the list {to_code(node)}" if len(to_code(node)) < 40 else f"a list of {len(node[1])} items"
    if kind == "binary":
        op = node[1]
        if op == "%":
            return f"the remainder of {describe(node[2], depth + 1)} divided by {describe(node[3], depth + 1)}"
        return f"{describe(node[2], depth + 1)} {OPERATOR_WORDS[op]} {describe(node[3], depth + 1)}"
    if kind in ("and", "or"):
        return f"{describe(node[1], depth + 1)} {kind} {describe(node[2], depth + 1)}"
    if kind == "unary":
        return f"not {describe(node[2], depth + 1)}" if node[1] == "not" else f"minus {describe(node[2], depth + 1)}"
    if kind == "index":
        index = node[2]
        where = to_code(index) if index[0] in ("num", "var") else f"({to_code(index)})"
        return f"item {where} of {describe(node[1], depth + 1)}"
    if kind == "call":
        name = node[1][1] if node[1][0] == "var" else to_code(node[1])
        name = URDU_BUILTINS.get(name, name)
        args = [describe(arg, depth + 1) for arg in node[2]]
        if name == "range" and len(args) == 1:
            return f"the numbers from 0 up to (not including) {args[0]}"
        if name == "range" and len(args) >= 2:
            return f"the numbers from {args[0]} up to (not including) {args[1]}"
        if name == "len" and args:
            return f"the length of {args[0]}"
        if name == "input":
            return f"what the user types{' after ' + args[0] if args else ''}"
        if name == "num" and args:
            return f"{args[0]} as a number"
        if name == "str" and args:
            return f"{args[0]} as text"
        if name == "to" and len(args) == 2:
            return f"{args[0]} converted to {to_code(node[2][1])}"
        return f"the result of {name}({', '.join(to_code(arg) for arg in node[2])})"
    return to_code(node)


def explain_statement(statement):
    """Describe one statement in plain English."""
    kind = statement[0]
    if kind == "let":
        return f"Create a variable called {statement[1]} and set it to {describe(statement[2])}."
    if kind == "fn":
        params = statement[2]
        takes = f" that takes {', '.join(params)}" if params else " with no inputs"
        return f"Define a function called {statement[1]}{takes}."
    if kind == "return":
        if statement[1] == ("nil",):
            return "Leave the function."
        return f"Send back {describe(statement[1])} as the function's result."
    if kind == "if":
        text = f"If {describe(statement[1])}, run the block that follows"
        if statement[3] is not None:
            text += "; otherwise check the next condition" if statement[3][0] == "if" \
                else "; otherwise run the else block"
        return text + "."
    if kind == "while":
        return f"Keep repeating the block while {describe(statement[1])}."
    if kind == "for":
        return f"For each {statement[1]} in {describe(statement[2])}, run the block."
    if kind == "test":
        return f'Define a test called "{statement[1]}".'
    if kind == "expect":
        condition = statement[1]
        if condition[0] == "binary" and condition[1] == "==":
            return f"Check that {describe(condition[2])} equals {describe(condition[3])}."
        return f"Check that {describe(condition)} is true."
    if kind == "block":
        return "Start a block of statements."
    expr = statement[1]
    if expr[0] == "assign":
        target = expr[1]
        if target[0] == "var":
            return f"Change {target[1]} to {describe(expr[2])}."
        index = target[2]
        where = to_code(index) if index[0] in ("num", "var") else f"({to_code(index)})"
        return f"Set item {where} of {describe(target[1])} to {describe(expr[2])}."
    if expr[0] == "call" and expr[1][0] == "var":
        name = URDU_BUILTINS.get(expr[1][1], expr[1][1])
        args = [describe(arg) for arg in expr[2]]
        if name == "print":
            return f"Show {' and '.join(args) if args else 'an empty line'} on the screen."
        if name == "push" and len(args) == 2:
            return f"Add {args[1]} to the end of {args[0]}."
        if name == "pop" and args:
            return f"Remove the last item of {args[0]}."
        return f"Call {name}{' with ' + ', '.join(args) if args else ''}."
    return f"Work out {describe(expr)}."


def explain_program(source):
    """Explain every line of a program: a list of {"line", "text"}, in line order."""
    by_line = {}

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, tuple) and node:
            if node[0] == "at":
                by_line.setdefault(node[1], []).append(explain_statement(node[2]))
            for part in node[1:]:
                if isinstance(part, (tuple, list)):
                    walk(part)

    walk(parse(tokenize(source)))
    return [{"line": line, "text": " ".join(texts)} for line, texts in sorted(by_line.items())]


def explain_error(message, language="en"):
    """
    Turn an error message into a hint that teaches how to fix it.
    language is "en" (English) or "ur" (Roman Urdu). Returns None if there is no hint.
    """
    if not message:
        return None
    text = re.sub(r"^line \d+: ", "", message)
    ur = language == "ur"

    if m := re.search(r"undefined variable '(\w+)' \(did you mean '(\w+)'\?\)", text):
        return (f"{m[1]} naam ka koi variable nahi hai. Shayad aap '{m[2]}' likhna chahte thay - spelling check karein."
                if ur else f"There is no variable called {m[1]}. It looks like a typo: did you mean '{m[2]}'?")
    if m := re.search(r"cannot assign to undefined variable '(\w+)'", text):
        return (f"Pehli dafa 'let' lagayein: let {m[1]} = ...;  Uske baad {m[1]} = ...; se badal sakte hain."
                if ur else f"Use let the first time: let {m[1]} = ...;  After that you can change it with {m[1]} = ...;")
    if m := re.search(r"undefined variable '(\w+)'", text):
        return (f"{m[1]} abhi bana hi nahi. Pehle banayein: let {m[1]} = ...;  Yeh bhi dekhein ke woh kisi aur block ke andar to nahi bana."
                if ur else f"{m[1]} hasn't been created yet. Create it first with let {m[1]} = ...;  "
                           f"Also check that it wasn't created inside a different block or function.")
    if m := re.search(r"cannot (add|subtract) (\S+) and (\S+) \(different kinds of units\)", text):
        return (f"Sirf ek jaisi units jor sakte hain, jaise km + m. {m[2]} aur {m[3]} alag cheezein naapte hain."
                if ur else f"You can only {m[1]} the same kind of unit, like km + m. "
                           f"{m[2]} and {m[3]} measure different things.")
    if "a plain number and a quantity with units" in text:
        return ("Number ke saath unit likhein, jaise 5 km + 2 km, ya to(5, \"km\") use karein."
                if ur else 'Give the number a unit too, like 5 km + 2 km, or use to(5, "km").')
    if m := re.search(r"cannot add (\w+) and (\w+)", text):
        return (f"+ sirf do numbers, do text ya do lists ko jorta hai. Aap ne {m[1]} aur {m[2]} jorne ki koshish ki. "
                f"Text banana ho to str() use karein, jaise \"Total: \" + str(10)."
                if ur else f"+ only joins two numbers, two pieces of text or two lists, but this is a {m[1]} and a {m[2]}. "
                           f"To join text and a number, turn the number into text first: \"Total: \" + str(10)")
    if "division by zero" in text:
        return ("0 se taqseem nahi ho sakti. Pehle check karein: if (b != 0) { ... }"
                if ur else "You can't divide by 0. Check the number first: if (b != 0) { ... }")
    if m := re.search(r"index (-?\d+) is out of range \(length (\d+)\)", text):
        size = int(m[2])
        if size == 0:
            return "Yeh list khali hai, is mein koi item nahi." if ur else "This list is empty, so it has no items to read."
        return (f"Is list mein {size} items hain, is liye index 0 se {size - 1} tak (ya aakhir se -1 se -{size}) hota hai. Index {m[1]} mojood nahi."
                if ur else f"This list has {size} items, so the indexes go from 0 to {size - 1} "
                           f"(or -1 to -{size} counting from the end). Index {m[1]} doesn't exist.")
    if "never ends" in text:
        return ("Loop ke andar kuch aisa hona chahiye jo condition ko badle, jaise n = n - 1; warna loop hamesha chalta rahega."
                if ur else "Something inside the loop must change its condition, for example n = n - 1;. "
                           "Otherwise the loop runs forever.")
    if "ran too long" in text:
        return ("Program 200,000 steps se zyada chala. Aksar iska matlab hai koi loop kabhi khatam nahi hota."
                if ur else "Your program ran more than 200,000 steps. This usually means a loop that never ends. "
                           "Check that each loop's condition eventually becomes false.")
    if "too much recursion" in text:
        return ("Function apne aap ko bulata rehta hai aur rukta nahi. Base case lagayein, jaise: if (n <= 1) { return 1; }"
                if ur else "Your function keeps calling itself and never stops. Add a base case, for example: "
                           "if (n <= 1) { return 1; }")
    if m := re.search(r"(\w+)\(\) expects (\d+) argument\(s\) but got (\d+)", text):
        return (f"{m[1]}() ko bilkul {m[2]} values chahiye, lekin aap ne {m[3]} di."
                if ur else f"{m[1]}() needs exactly {m[2]} value(s) between the brackets, but you gave {m[3]}.")
    if "is not a function" in text:
        return ("Sirf functions ko ( ) se bulaya ja sakta hai. Check karein ke yeh naam function ka hai."
                if ur else "Only functions can be called with ( ). Check that this name is a function, not a variable.")
    if "cannot compare" in text:
        return ("< > <= >= do numbers ya do text ko compare karte hain. Text ko number banane ke liye num() use karein."
                if ur else "< > <= >= compare two numbers or two pieces of text. Use num() to turn text into a number first.")
    if "expected ';'" in text:
        return ("Har statement ke aakhir mein ; zaroori hai. Pichli line ka aakhir dekhein."
                if ur else "Every statement must end with a semicolon ;. Look at the end of this line or the line before.")
    if "missing '}'" in text:
        return ("Ek { khula hai jo band nahi hua. Har { ke liye ek } chahiye."
                if ur else "A { was opened but never closed. Every { needs a matching }.")
    if re.search(r"expected '[()\[\]]'", text):
        return ("Brackets jori mein aate hain. Har ( ke saath ) hona chahiye."
                if ur else "Brackets come in pairs. Check that every ( has a matching ) and every [ has a ].")
    if "string is never closed" in text:
        return ('Text " se shuru aur " par khatam hota hai. Aakhir mein " lagayein.'
                if ur else 'Text must start and end with a double quote ". Add the missing " at the end.')
    if m := re.search(r"unexpected character '(.)'", text):
        return (f"CodeLens mein '{m[1]}' istemal nahi hota. Typo check karein."
                if ur else f"CodeLens doesn't use the character '{m[1]}'. Check for a typo.")
    if "'return' outside a function" in text:
        return "return sirf fn ... { } ke andar likha ja sakta hai." if ur else "return can only be used inside fn ... { }."
    if "no input was given" in text:
        return ("Program input box mein jawab likhein, har jawab nayi line par."
                if ur else "Give the program its answers: in the web app, type them in the Program input box, one per line.")
    if "cannot convert" in text and "to a number" in text:
        return ('num() sirf number jaisa text badal sakta hai, jaise "42".'
                if ur else 'num() only works on text that looks like a number, like "42".')
    if "cannot loop over" in text:
        return ("for loop list ya text par chalta hai, jaise: for (i in range(5)) { ... }"
                if ur else "for loops go through a list or a piece of text, for example: for (i in range(5)) { ... }")
    if "cannot index into" in text:
        return "Sirf lists aur text ke saath [ ] use hota hai." if ur else "Only lists and text can use [ ]."
    if "expectation failed" in text:
        return ("expect ke baad wali shart galat nikli."
                if ur else "The condition after expect was false. Put it inside a test block to check it without stopping the program.")
    if "unknown unit" in text:
        return ("Yeh units maujood hain: mm, cm, m, km, g, kg, s, min, h, day, rs."
                if ur else "The units you can use are mm, cm, m, km, g, kg, s, min, h, day and rs.")
    if m := re.search(r"unexpected '(.+)'", text):
        return (f"CodeLens ko yahan '{m[1]}' ki umeed nahi thi. Koi value, extra nishan ya pichli line ka ; check karein."
                if ur else f"CodeLens didn't expect '{m[1]}' here. Check for a missing value, an extra symbol, "
                           f"or a missing ; on the line before.")
    if m := re.search(r"expected '(.+)' but found", text):
        return (f"Yahan '{m[1]}' hona chahiye tha." if ur else f"CodeLens needed a '{m[1]}' here.")
    return None


# ======================= The interactive REPL =======================

def copy_values(values):
    """Copy a scope's variables so they can be restored by 'undo' (lists are copied deeply)."""
    def copy(value):
        return [copy(item) for item in value] if isinstance(value, list) else value
    return {name: copy(value) for name, value in values.items()}


def describe_values(values):
    return {name: to_display(value, True) for name, value in values.items()}


def repl():
    print("CodeLens REPL - type CodeLens code. 'undo' reverses the last line, 'exit' quits.")
    env = make_globals()
    history = []
    buffer = ""
    while True:
        try:
            line = input("... " if buffer else ">>> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not buffer and line.strip() == "exit":
            break
        if not buffer and line.strip() == "undo":
            if history:
                env.values = history.pop()
                print("Undone: the last line has been reversed.")
            else:
                print("Nothing to undo.")
            continue
        buffer += line + "\n"
        if buffer.count("{") > buffer.count("}"):
            continue                       # wait for the block to be closed
        source, buffer = buffer, ""
        if not source.strip():
            continue
        if not source.rstrip().endswith((";", "}")):
            source = source.rstrip() + ";"  # allow '1 + 2' without a semicolon
        saved = copy_values(env.values)
        try:
            tree = parse(tokenize(source))
            result = evaluate(tree, env)
            if describe_values(saved) != describe_values(env.values):
                history.append(saved)     # only lines that changed something can be undone
            if tree[1] and tree[1][-1][2][0] == "expr" and result is not None:
                print(to_display(result, nested=True))
        except CodeLensError as error:
            env.values = saved            # a failed line changes nothing
            print(f"Error: {error}")
            hint = explain_error(str(error))
            if hint:
                print(f"Hint: {hint}")


if __name__ == "__main__":
    main()

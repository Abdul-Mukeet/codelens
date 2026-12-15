import pytest

from project import (
    CodeLensError,
    copy_values,
    explain_error,
    explain_program,
    to_code,
    Token,
    evaluate,
    is_truthy,
    make_globals,
    parse,
    run,
    run_program,
    run_traced,
    to_display,
    tokenize,
)


# ---------- tokenize ----------

def test_tokenize():
    tokens = tokenize('let x = 3.5; # comment\nprint("hi\\n", x >= 2);')
    assert [(t.type, t.value) for t in tokens] == [
        ("KEYWORD", "let"), ("IDENT", "x"), ("OP", "="), ("NUMBER", 3.5), ("OP", ";"),
        ("IDENT", "print"), ("OP", "("), ("STRING", "hi\n"), ("OP", ","),
        ("IDENT", "x"), ("OP", ">="), ("NUMBER", 2), ("OP", ")"), ("OP", ";"),
        ("EOF", None),
    ]
    assert tokens[5].line == 2          # line numbers are tracked


def test_tokenize_errors():
    with pytest.raises(CodeLensError, match="never closed"):
        tokenize('"abc')
    with pytest.raises(CodeLensError, match="unexpected character"):
        tokenize("let x = 5 @ 2;")
    with pytest.raises(CodeLensError, match="invalid number"):
        tokenize("1.2.3")


# ---------- parse ----------

def test_parse():
    # every statement is wrapped as ("at", line, statement)
    assert parse(tokenize("1 + 2 * 3;")) == ("program", [
        ("at", 1, ("expr", ("binary", "+", ("num", 1), ("binary", "*", ("num", 2), ("num", 3)))))
    ])
    assert parse(tokenize("(1 + 2) * 3;")) == ("program", [
        ("at", 1, ("expr", ("binary", "*", ("binary", "+", ("num", 1), ("num", 2)), ("num", 3))))
    ])
    assert parse(tokenize("let a = -x;")) == ("program", [
        ("at", 1, ("let", "a", ("unary", "-", ("var", "x"))))
    ])
    assert parse(tokenize("a = b = 1;")) == ("program", [
        ("at", 1, ("expr", ("assign", ("var", "a"), ("assign", ("var", "b"), ("num", 1)))))
    ])
    assert parse(tokenize("let x = 1;\nif (x) {\n  print(x);\n}")) == ("program", [
        ("at", 1, ("let", "x", ("num", 1))),
        ("at", 2, ("if", ("var", "x"),
                   ("block", [("at", 3, ("expr", ("call", ("var", "print"), [("var", "x")], 3)))]),
                   None)),
    ])


def test_parse_errors():
    with pytest.raises(CodeLensError, match="expected ';'"):
        parse(tokenize("let x = 1"))
    with pytest.raises(CodeLensError, match="missing '}'"):
        parse(tokenize("if (true) { print(1);"))
    with pytest.raises(CodeLensError, match="cannot assign"):
        parse(tokenize("1 = 2;"))
    with pytest.raises(CodeLensError, match="outside a function"):
        parse(tokenize("return 5;"))
    with pytest.raises(CodeLensError, match="duplicate parameter"):
        parse(tokenize("fn f(a, a) { }"))


# ---------- evaluate ----------

def test_evaluate():
    env = make_globals()
    assert evaluate(("binary", "+", ("num", 1), ("num", 2)), env) == 3
    assert evaluate(parse(tokenize("10 / 4;")), env) == 2.5
    assert evaluate(parse(tokenize("10 / 5;")), env) == 2
    assert evaluate(parse(tokenize('"ab" + "cd";')), env) == "abcd"
    assert evaluate(parse(tokenize("not 0 and 3 > 2;")), env) is True
    evaluate(parse(tokenize("let x = 5; x = x * 2;")), env)
    assert env.get("x") == 10


def test_evaluate_errors():
    env = make_globals()
    with pytest.raises(CodeLensError, match="division by zero"):
        evaluate(parse(tokenize("1 / 0;")), env)
    with pytest.raises(CodeLensError, match="undefined variable"):
        evaluate(parse(tokenize("print(y);")), env)
    with pytest.raises(CodeLensError, match="cannot add"):
        evaluate(parse(tokenize('1 + "a";')), env)
    with pytest.raises(CodeLensError, match="out of range"):
        evaluate(parse(tokenize("[1, 2][5];")), env)
    with pytest.raises(CodeLensError, match="expects 1 argument"):
        evaluate(parse(tokenize("fn f(a) { return a; } f(1, 2);")), env)


# ---------- run (whole programs) ----------

def test_run():
    assert run("print(1, true, nil, [1, \"a\"]);") == ['1 true nil [1, "a"]']

    assert run("""
        fn fact(n) { if (n <= 1) { return 1; } return n * fact(n - 1); }
        print(fact(10));
    """) == ["3628800"]

    assert run("""
        let total = 0;
        for (i in range(1, 6)) { total = total + i; }
        let n = 3;
        while (n > 0) { n = n - 1; }
        print(total, n);
    """) == ["15 0"]

    assert run("""
        let grade = 72;
        if (grade >= 80) { print("A"); } else if (grade >= 70) { print("B"); } else { print("C"); }
    """) == ["B"]


def test_run_closures_and_lists():
    assert run("""
        fn make_counter() {
            let count = 0;
            fn next() { count = count + 1; return count; }
            return next;
        }
        let c = make_counter();
        c(); c();
        print(c());
    """) == ["3"]

    assert run("""
        let xs = [3, 1, 2];
        push(xs, 9);
        xs[0] = 7;
        print(xs, len(xs));
        print(pop(xs), xs);
    """) == ["[7, 1, 2, 9] 4", "9 [7, 1, 2]"]

    assert run("let x = 1; { let x = 2; } print(x);") == ["1"]   # block scope


def test_run_deep_recursion_is_caught():
    import sys
    sys.setrecursionlimit(2000)
    with pytest.raises(CodeLensError, match="stack overflow"):
        run("fn f(n) { return f(n + 1); } f(0);")


# ---------- helpers ----------

def test_is_truthy():
    for value in (None, False, 0, 0.0, "", []):
        assert is_truthy(value) is False
    for value in (True, 1, -2.5, "a", [0]):
        assert is_truthy(value) is True


def test_to_display():
    assert to_display(None) == "nil"
    assert to_display(True) == "true"
    assert to_display(4.0) == "4"
    assert to_display(2.5) == "2.5"
    assert to_display("hi") == "hi"
    assert to_display(["hi", [1, False]]) == '["hi", [1, false]]'


# ---------- run_program (used by the web app) ----------

def test_run_program():
    # output before an error is kept, and the error is returned instead of raised
    assert run_program('print("a"); print(1 / 0);') == (["a"], "line 1: division by zero")
    # input() answers come from the inputs list
    assert run_program('let n = input("Age? "); print(num(n) + 1);', inputs=["19"]) == (
        ["Age? 19", "20"], None)
    assert run_program("input();")[1] == "line 1: the program asked for input, but no input was given"
    # infinite loops are stopped by the step limit
    lines, error = run_program("let i = 0; while (true) { i = i + 1; }", step_limit=1000)
    assert "ran too long" in error


# ---------- the web app ----------

def test_web_app():
    pytest.importorskip("flask")
    from web import app
    client = app.test_client()
    assert client.get("/").status_code == 200
    assert "fizzbuzz" in client.get("/examples").get_json()

    data = client.post("/run", json={"code": "print(6 * 7);"}).get_json()
    assert data["output"] == ["42"] and data["error"] is None
    assert data["tokens"][0].split() == ["line", "1", "IDENT", "'print'"]

    data = client.post("/run", json={"code": "let x = ;"}).get_json()
    assert data["error"] == "line 1: unexpected ';'"


# ---------- run_traced (variables, error lines and step-by-step mode) ----------

def test_run_traced():
    result = run_traced("let x = 2;\nlet y = [x, \"hi\"];\nfn f() { }")
    assert result["error"] is None
    assert result["variables"] == [["x", "number", "2", None], ["y", "list", '[2, "hi"]', ["2", '"hi"']],
                                   ["f", "function", "<fn f>", None]]
    assert result["steps"] == 3

    # runtime errors report the line of the statement that failed, even inside functions
    result = run_traced("fn bad() {\n  return 1 / 0;\n}\nprint(\"ok\");\nbad();")
    assert result["output"] == ["ok"]
    assert result["error"] == "line 2: division by zero"
    assert result["error_line"] == 2

    # the trace records each statement before it runs, then one final record
    result = run_traced("let a = 1;\na = a + 1;\nprint(a);", trace_limit=100)
    assert [step["line"] for step in result["trace"]] == [1, 2, 3, None]
    assert result["trace"][1]["vars"] == [["a", "number", "1", None]]
    assert result["trace"][-1] == {"line": None, "vars": [["a", "number", "2", None]], "out": 1}
    assert run_traced("print(1);")["trace"] is None


# ---------- units ----------

def test_units():
    assert run('print(5 km + 300 m, 2 kg * 3, 10 km / 500 m);') == ["5.3 km 6 kg 20"]
    assert run('print(120 km / 2 h, to(36 km / 1 h, "m/s"), to(2, "h"));') == ["60 km/h 10 m/s 2 h"]
    assert run('print(1500 m > 1 km, 1 km == 1000 m, type(3 kg));') == ["true true quantity"]
    with pytest.raises(CodeLensError, match="different kinds of units"):
        run("print(5 km + 2 kg);")
    with pytest.raises(CodeLensError, match="plain number"):
        run("print(5 km + 2);")
    with pytest.raises(CodeLensError, match="unknown unit"):
        run('print(to(5 km, "miles"));')


# ---------- Urdu keywords ----------

def test_urdu_keywords():
    assert run("""
        rakho naam = "Ali";
        kaam salam(x) { wapas "Salam " + x; }
        agar (lambai(naam) > 5) { likho("lamba"); } warna { likho(salam(naam)); }
        har (i mein ginti(2)) { likho(i, sach aur nahi jhoot); }
    """) == ["Salam Ali", "0 true", "1 true"]
    assert [t.value for t in tokenize("agar jab_tak")][:2] == ["if", "while"]


# ---------- test blocks ----------

def test_test_blocks():
    result = run_traced("""
        fn add(a, b) { return a + b; }
        test "adds" { expect add(2, 3) == 5; }
        test "wrong" { expect add(2, 2) == 5; }
        test "crashes" { expect add(1) == 1; }
        print("still running");
    """)
    assert result["output"] == ["still running"]
    assert [(t["name"], t["passed"]) for t in result["tests"]] == [
        ("adds", True), ("wrong", False), ("crashes", False)]
    assert result["tests"][1]["message"] == "line 4: expected 5 but got 4"
    with pytest.raises(CodeLensError, match="expectation failed"):
        run("expect 1 > 2;")


# ---------- did you mean, infinite loops, teaching hints ----------

def test_did_you_mean():
    with pytest.raises(CodeLensError, match=r"did you mean 'print'\?"):
        run("pritn(1);")
    with pytest.raises(CodeLensError, match=r"did you mean 'total'\?"):
        run("let total = 1; totl = 2;")


def test_infinite_loop_detector():
    error = run_program("let n = 5;\nwhile (n > 0) {\n    print(n);\n}")[1]
    assert error.startswith("line 2: this loop never ends")
    assert "nothing inside the loop changes n" in error
    assert run_program("while (true) { }")[1].startswith("line 1: this loop never ends")
    # loops that do end are left alone, even when the condition's variable looks the same
    assert run(open("examples/sorting.lens").read())[0] == "Sorted: [1, 3, 7, 19, 25, 42, 61, 88]"
    assert run("fn f() { let i = 0; while (true) { i = i + 1; if (i == 3) { return i; } } } print(f());") == ["3"]


def test_explain_error():
    assert "str(10)" in explain_error("line 2: cannot add number and string")
    assert "0 to 2" in explain_error("line 4: index 10 is out of range (length 3)")
    assert "typo" in explain_error("undefined variable 'pritn' (did you mean 'print'?)")
    assert "base case" in explain_error("line 1: too much recursion (stack overflow)")
    assert "Shayad" in explain_error("undefined variable 'pritn' (did you mean 'print'?)", "ur")
    assert explain_error("something odd") is None


# ---------- explain mode ----------

def test_explain_program():
    assert explain_program('let total = price * 2;\nfor (i in range(5)) {\n    print("hi", i);\n}') == [
        {"line": 1, "text": "Create a variable called total and set it to price times 2."},
        {"line": 2, "text": "For each i in the numbers from 0 up to (not including) 5, run the block."},
        {"line": 3, "text": 'Show the text "hi" and i on the screen.'},
    ]
    assert to_code(parse(tokenize("x = (a + b) * -c;"))[1][0][2][1]) == "x = (a + b) * -c"


# ---------- insight: why, live values, heatmap, call tree ----------

def test_insight():
    result = run_traced("let a = 2;\nlet b = a * 3;\nfn sq(x) { return x * x; }\n"
                        "let c = sq(b) + a;\nfor (i in range(3)) { a = a + i; }", trace_limit=100)
    why = result["why"]["c"]
    assert (why["name"], why["line"], why["value"]) == ("c", 4, "38")
    assert sorted(child["name"] for child in why["from"]) == ["a", "b", "x"]
    assert result["line_values"] == {1: "a = 2", 2: "b = 6", 4: "c = 38", 5: "a = 5"}
    assert result["line_counts"][5] == 4          # the for statement plus 3 turns of its body
    assert [(c["name"], c["args"], c["result"]) for c in result["calls"]] == [("sq", ["6"], "36")]


# ---------- REPL undo ----------

def test_copy_values():
    values = {"xs": [1, [2, 3]], "n": 5}
    copy = copy_values(values)
    values["xs"][1].append(4)
    values["n"] = 6
    assert copy == {"xs": [1, [2, 3]], "n": 5}


def test_web_challenges_and_rooms():
    pytest.importorskip("flask")
    from web import app
    client = app.test_client()
    ids = [c["id"] for c in client.get("/challenges").get_json()]
    assert "double" in ids and "travel" in ids

    right = client.post("/challenges/double/check", json={"code": "fn double(n) { return n * 2; }"}).get_json()
    assert (right["passed"], right["total"]) == (4, 4)
    wrong = client.post("/challenges/double/check", json={"code": "fn double(n) { return n + 2; }"}).get_json()
    assert wrong["passed"] == 0 and wrong["tests"][0]["message"] == "expected 42 but got 23"

    room = client.post("/rooms", json={"code": "print(1);"}).get_json()["id"]
    assert client.get(f"/rooms/{room}?client=a&since=0").get_json()["code"] == "print(1);"
    assert client.post(f"/rooms/{room}", json={"code": "print(2);", "client": "b"}).get_json()["version"] == 2
    seen = client.get(f"/rooms/{room}?client=a&since=1").get_json()
    assert (seen["code"], seen["users"]) == ("print(2);", 2)
    assert client.get("/rooms/missing").status_code == 404

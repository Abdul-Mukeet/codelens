"""
The CodeLens web playground: a Flask app with a code editor in the browser.

Start it with:   python project.py --web          (add --share for live coding over a network)
Then open:       http://127.0.0.1:5000

Routes
    /                          the playground page
    /examples                  the example programs
    /run                       run code; returns output, errors and everything recorded while it ran
    /challenges                the list of coding challenges
    /challenges/<id>/check     run the hidden tests for a challenge
    /rooms, /rooms/<id>        live collaboration: several people editing the same code
"""

import os
import pprint
import re
import secrets
import threading
import time

from flask import Flask, abort, jsonify, render_template, request

from project import CodeLensError, explain_program, parse, run_traced, tokenize

EXAMPLES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "examples")
STEP_LIMIT = 200_000          # stops infinite loops so the server never freezes
TRACE_LIMIT = 2_000           # most steps recorded for step-by-step mode
MAX_CODE_LENGTH = 50_000

app = Flask(__name__)
run_lock = threading.Lock()   # the interpreter records into one shared state, so run one program at a time


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/examples")
def list_examples():
    """Return every example program as {name: source}."""
    examples = {}
    for filename in sorted(os.listdir(EXAMPLES_DIR)):
        if filename.endswith(".lens"):
            with open(os.path.join(EXAMPLES_DIR, filename), encoding="utf-8") as file:
                examples[os.path.splitext(filename)[0]] = file.read()
    return jsonify(examples)


def get_code(data):
    code = data.get("code", "")
    if not isinstance(code, str) or len(code) > MAX_CODE_LENGTH:
        abort(400, "code is missing or too long")
    return code


@app.route("/run", methods=["POST"])
def run_code():
    data = request.get_json(silent=True) or {}
    code = get_code(data)
    inputs = str(data.get("input", "")).splitlines()
    trace_limit = TRACE_LIMIT if data.get("trace") else 0

    started = time.perf_counter()
    with run_lock:
        result = run_traced(code, inputs, step_limit=STEP_LIMIT, trace_limit=trace_limit)
    result["time_ms"] = round((time.perf_counter() - started) * 1000, 1)
    result["trace_truncated"] = bool(trace_limit) and len(result["trace"] or []) > TRACE_LIMIT

    # Tokens, syntax tree and plain-English explanation for their tabs
    try:
        result["tokens"] = [f"line {t.line:<4} {t.type:<8} {t.value!r}" for t in tokenize(code)]
    except CodeLensError as error:
        result["tokens"] = [f"Error: {error}"]
    try:
        result["ast"] = pprint.pformat(parse(tokenize(code)), width=90)
        result["explain"] = explain_program(code)
    except CodeLensError as error:
        result["ast"] = f"Error: {error}"
        result["explain"] = []
    return jsonify(result)


# ======================= Challenges =======================
# Each challenge has hidden tests written in CodeLens itself, using test/expect.

CHALLENGES = [
    {"id": "double", "title": "Double it", "level": "Easy",
     "task": "Write a function double(n) that returns n times 2.",
     "starter": "fn double(n) {\n    # your code here\n}\n\nprint(double(21));\n",
     "tests": '''
test "double(21) is 42" { expect double(21) == 42; }
test "double(0) is 0" { expect double(0) == 0; }
test "works with negatives" { expect double(-5) == -10; }
test "works with decimals" { expect double(1.5) == 3; }'''},
    {"id": "even", "title": "Even or odd", "level": "Easy",
     "task": "Write a function is_even(n) that returns true when n is even and false when it is odd.",
     "starter": "fn is_even(n) {\n    # your code here\n}\n\nprint(is_even(4), is_even(7));\n",
     "tests": '''
test "4 is even" { expect is_even(4) == true; }
test "7 is odd" { expect is_even(7) == false; }
test "0 is even" { expect is_even(0) == true; }
test "big numbers" { expect is_even(1000001) == false; }'''},
    {"id": "total", "title": "Add up a list", "level": "Easy",
     "task": "Write a function total(numbers) that returns the sum of all the numbers in a list.",
     "starter": "fn total(numbers) {\n    # your code here\n}\n\nprint(total([1, 2, 3]));\n",
     "tests": '''
test "1 + 2 + 3" { expect total([1, 2, 3]) == 6; }
test "empty list is 0" { expect total([]) == 0; }
test "negatives" { expect total([10, -4, -6]) == 0; }
test "one number" { expect total([99]) == 99; }'''},
    {"id": "biggest", "title": "Find the biggest", "level": "Medium",
     "task": "Write a function biggest(numbers) that returns the largest number in a list (the list is never empty).",
     "starter": "fn biggest(numbers) {\n    # your code here\n}\n\nprint(biggest([3, 9, 2]));\n",
     "tests": '''
test "middle" { expect biggest([3, 9, 2]) == 9; }
test "first" { expect biggest([8, 1, 5]) == 8; }
test "last" { expect biggest([1, 2, 30]) == 30; }
test "all negative" { expect biggest([-7, -3, -9]) == -3; }'''},
    {"id": "fizzbuzz", "title": "FizzBuzz word", "level": "Medium",
     "task": 'Write fizzbuzz(n): return "FizzBuzz" if n divides by 15, "Fizz" if by 3, '
             '"Buzz" if by 5, otherwise the number as text (use str).',
     "starter": "fn fizzbuzz(n) {\n    # your code here\n}\n\nfor (i in range(1, 16)) {\n    print(fizzbuzz(i));\n}\n",
     "tests": '''
test "3 is Fizz" { expect fizzbuzz(3) == "Fizz"; }
test "10 is Buzz" { expect fizzbuzz(10) == "Buzz"; }
test "30 is FizzBuzz" { expect fizzbuzz(30) == "FizzBuzz"; }
test "7 is 7" { expect fizzbuzz(7) == "7"; }'''},
    {"id": "reverse", "title": "Reverse a list", "level": "Medium",
     "task": "Write reverse(items) that returns a new list with the items in the opposite order.",
     "starter": "fn reverse(items) {\n    # your code here\n}\n\nprint(reverse([1, 2, 3]));\n",
     "tests": '''
test "numbers" { expect reverse([1, 2, 3]) == [3, 2, 1]; }
test "text" { expect reverse(["a", "b"]) == ["b", "a"]; }
test "empty" { expect reverse([]) == []; }
test "one item" { expect reverse([7]) == [7]; }'''},
    {"id": "vowels", "title": "Count the vowels", "level": "Hard",
     "task": "Write vowels(text) that returns how many of the letters a, e, i, o, u are in the text "
             "(lowercase only). Tip: a for loop can go through a string letter by letter.",
     "starter": 'fn vowels(text) {\n    # your code here\n}\n\nprint(vowels("codelens"));\n',
     "tests": '''
test "codelens has 3" { expect vowels("codelens") == 3; }
test "no vowels" { expect vowels("rhythm") == 0; }
test "all vowels" { expect vowels("aeiou") == 5; }
test "empty text" { expect vowels("") == 0; }'''},
    {"id": "travel", "title": "Travel time (units)", "level": "Hard",
     "task": 'Write travel_time(distance, speed) that returns how long a trip takes, in hours. '
             'Example: travel_time(120 km, 60 km / 1 h) should be 2 h. Tip: to(value, "h") converts to hours.',
     "starter": "fn travel_time(distance, speed) {\n    # your code here\n}\n\nprint(travel_time(120 km, 60 km / 1 h));\n",
     "tests": '''
test "120 km at 60 km/h" { expect travel_time(120 km, 60 km / 1 h) == 2 h; }
test "shows hours" { expect str(travel_time(150 km, 100 km / 1 h)) == "1.5 h"; }
test "metres and minutes" { expect travel_time(3000 m, 1 km / 10 min) == 0.5 h; }'''},
]


@app.route("/challenges")
def list_challenges():
    return jsonify([{key: c[key] for key in ("id", "title", "level", "task", "starter")} for c in CHALLENGES])


@app.route("/challenges/<challenge_id>/check", methods=["POST"])
def check_challenge(challenge_id):
    challenge = next((c for c in CHALLENGES if c["id"] == challenge_id), None)
    if challenge is None:
        abort(404)
    code = get_code(request.get_json(silent=True) or {})
    with run_lock:
        result = run_traced(code + "\n" + challenge["tests"], step_limit=STEP_LIMIT)
    tests = [{"name": t["name"], "passed": t["passed"],
              "message": re.sub(r"(^|error: )line \d+: ", r"\1", t["message"])}
             for t in result["tests"]]
    # an error in the user's own code stops the program before the hidden tests run
    error = result["error"] if len(tests) < challenge["tests"].count("test ") else None
    return jsonify({"tests": tests, "passed": sum(t["passed"] for t in tests),
                    "total": challenge["tests"].count("test "), "error": error,
                    "hint": result["hint"] if error else None, "output": result["output"]})


# ======================= Live collaboration rooms =======================
# Everyone in a room sees the same code. Each browser sends its changes and asks
# for new versions about once a second. The newest change wins.

rooms = {}
rooms_lock = threading.Lock()
MAX_ROOMS = 200
ROOM_IDLE_SECONDS = 6 * 3600
ONLINE_SECONDS = 5


def tidy_rooms():
    now = time.time()
    for room_id in [r for r, room in rooms.items() if now - room["updated"] > ROOM_IDLE_SECONDS]:
        del rooms[room_id]


def room_status(room, client):
    now = time.time()
    if client:
        room["clients"][client] = now
    online = sum(1 for seen in room["clients"].values() if now - seen < ONLINE_SECONDS)
    return {"version": room["version"], "users": online}


@app.route("/rooms", methods=["POST"])
def create_room():
    code = get_code(request.get_json(silent=True) or {})
    with rooms_lock:
        tidy_rooms()
        if len(rooms) >= MAX_ROOMS:
            abort(503, "too many rooms right now")
        room_id = secrets.token_urlsafe(5)
        rooms[room_id] = {"code": code, "version": 1, "clients": {}, "updated": time.time(),
                          "author": None}
    return jsonify({"id": room_id, "version": 1})


@app.route("/rooms/<room_id>")
def get_room(room_id):
    client = request.args.get("client", "")[:40]
    since = request.args.get("since", 0, type=int)
    with rooms_lock:
        room = rooms.get(room_id)
        if room is None:
            abort(404)
        reply = room_status(room, client)
        if room["version"] > since:
            reply["code"] = room["code"]
            reply["author"] = room["author"]
    return jsonify(reply)


@app.route("/rooms/<room_id>", methods=["POST"])
def update_room(room_id):
    data = request.get_json(silent=True) or {}
    code = get_code(data)
    client = str(data.get("client", ""))[:40]
    with rooms_lock:
        room = rooms.get(room_id)
        if room is None:
            abort(404)
        if code != room["code"]:
            room.update(code=code, version=room["version"] + 1, updated=time.time(), author=client)
        reply = room_status(room, client)
    return jsonify(reply)

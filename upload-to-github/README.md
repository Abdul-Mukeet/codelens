# 🔍 CodeLens

**A programming language you can see inside.**

CodeLens is a small programming language built from scratch in Python, with its own tokenizer, parser and tree-walking interpreter, plus a browser playground that shows what happens *inside* a program while it runs: the value every line produced, how often each line ran, where each value came from, every function call, and the full state of the program at any moment in time.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-web%20playground-000000?logo=flask&logoColor=white)
![Tests](https://img.shields.io/badge/tests-24%20passing-brightgreen?logo=pytest&logoColor=white)
![CS50P](https://img.shields.io/badge/Harvard-CS50P%20Final%20Project-A51C30)

▶️ **Demo video:** https://youtu.be/16S7QLCt9lU

![Live values and heatmap](docs/live-values.png)

---

## Contents

- [Features](#features)
- [Quick start](#quick-start)
- [A tour of the language](#a-tour-of-the-language)
- [Screenshots](#screenshots)
- [How it works](#how-it-works)
- [Project structure](#project-structure)
- [Testing](#testing)
- [Design decisions](#design-decisions)
- [Author](#author)

---

## Features

### Seeing inside your code
| Feature | What it does |
|---|---|
| 👁 **Live values** | Every line shows the value it produced as you type, with `×N` when it ran many times |
| 🔥 **Heatmap** | Lines are coloured by how often they ran (log scale) |
| ⏯ **Step mode & time travel** | Move forward and backward through a run, drag a timeline, or press Play; open the **history** of any variable and jump to any moment |
| 🌳 **Visual tab** | Lists drawn as boxes that light up when they change, plus a function-call tree that grows step by step |
| ❓ **"Why?" tracing** | Traces any value back through the lines and variables it was computed from |
| 💬 **Explain** | Describes every line in plain English |
| 🧩 **Tokens & syntax tree** | Shows the output of each interpreter stage |

### The language
- Numbers, text, booleans, `nil`, lists, variables, operators, `if / else if / else`, `while` and `for` loops
- Functions with recursion and closures
- **Numbers with units:** `480 km / 7 h` → `68.571 km/h`, and `5 km + 2 kg` is an error
- **Roman-Urdu keywords:** `agar` / `warna` / `jab_tak` / `likho` …, which can be mixed with English
- **Built-in tests:** `test "name" { expect f(2) == 4; }`
- An **infinite-loop detector** that explains *why* a loop can never end
- **"Did you mean…?"** suggestions for typos, and **teaching hints** for every error, in English or Roman Urdu

### The playground
- Syntax highlighting, auto-closing brackets, auto-indent, light and dark themes
- 🏆 **Challenges** checked by hidden tests (written in CodeLens itself)
- 👥 **Live collaboration:** several people editing the same code through a shared link
- Save, open, download and upload `.lens` files, share links, a built-in language guide, and a welcome tour

---

## Quick start

```bash
git clone https://github.com/Abdul-Mukeet/codelens.git
cd codelens
pip install -r requirements.txt
```

| Command | What it does |
|---|---|
| `python project.py --web` | Start the playground at **http://127.0.0.1:5000** |
| `python project.py examples/units.lens` | Run a program |
| `python project.py` | Interactive REPL (`undo` reverses the last line, `exit` quits) |
| `python project.py --explain examples/sorting.lens` | Explain a program line by line |
| `python project.py --tokens FILE` / `--ast FILE` | Show the tokens or the syntax tree |
| `python project.py --web --share` | Let other devices on your network join a live room |
| `pytest test_project.py` | Run the test suite |

---

## A tour of the language

```js
# Functions, recursion and closures
fn fact(n) {
    if (n <= 1) { return 1; }
    return n * fact(n - 1);
}

fn make_counter() {
    let count = 0;
    fn next() { count = count + 1; return count; }
    return next;
}

# Lists and loops
let squares = [];
for (i in range(1, 6)) {
    push(squares, i * i);
}
print(fact(10), squares);          # 3628800 [1, 4, 9, 16, 25]

# Units
let speed = 480 km / 7 h;
print(speed, to(speed, "m/s"));    # 68.571 km/h 19.048 m/s

# Roman-Urdu keywords
rakho naam = "Ali";
agar (lambai(naam) > 2) { likho("Salam", naam); } warna { likho("?"); }

# Built-in tests
test "factorial works" {
    expect fact(5) == 120;
}
```

**Built-in functions:** `print`, `len`, `range`, `push`, `pop`, `str`, `num`, `type`, `input`, `to`
**Units:** `mm cm m km g kg s min h day rs`

More programs are in [`examples/`](examples).

---

## Screenshots

| Step mode & time travel | Function-call tree |
|---|---|
| ![Time travel](docs/time-travel.png) | ![Call tree](docs/call-tree.png) |

| "Why?" tracing | Errors that teach |
|---|---|
| ![Why](docs/why.png) | ![Errors](docs/errors.png) |

---

## How it works

```
source code ──► tokenize() ──► parse() ──► evaluate() ──► output
                 tokens        syntax tree   + recording of what happened
```

1. **`tokenize(source)`** splits the text into tokens and records each one's line. Urdu keywords are turned into their English equivalents here, so the rest of the interpreter is language-neutral.
2. **`parse(tokens)`** is a recursive-descent parser with one method per precedence level. It builds a tree of plain tuples, and wraps every statement as `("at", line, statement)`.
3. **`evaluate(node, env)`** walks the tree. `Environment` objects provide scoping and closures, and `return` is implemented with an exception.

While a program runs, the interpreter can also record a snapshot of the variables before each statement, per-line run counts and last values, the function-call tree, and, for each assignment, which variables were read. `run_traced()` returns all of this, and the playground displays it. The page never re-implements the language: everything it shows is what the interpreter actually did.

---

## Project structure

```
codelens/
├── project.py            # tokenizer, parser, interpreter, units, recording, explainers, REPL, CLI
├── test_project.py       # 24 pytest tests
├── web.py                # Flask routes: /run, /examples, /challenges, /rooms
├── templates/
│   └── index.html        # the playground (HTML, CSS, JavaScript)
├── examples/             # 9 example programs (.lens)
├── docs/                 # screenshots for this README
└── requirements.txt
```

---

## Testing

```bash
pytest test_project.py
```

The 24 tests cover the tokenizer, parser and interpreter, error handling, closures, lists, units, Urdu keywords, test blocks, "did you mean", the infinite-loop detector, error hints, plain-English explanations, value tracing, live values, the heatmap, the call tree, REPL undo, and the web routes.

---

## Design decisions

- **The loop detector is never wrong.** If one full turn of a loop leaves *every* visible variable unchanged, the next turn must behave identically, so the loop can never end. The check is skipped when a loop calls a user-defined function, reads `input()` or contains `return`. A 200,000-step limit still protects the web server.
- **Units are stored in base units** (m, kg, s, rs), together with a display label, so conversions need no special cases and results stay readable.
- **Challenges are tested in CodeLens itself**, using `test` and `expect`.
- **Live collaboration uses simple polling** (newest change wins), which is reliable and easy to understand.
- **Strict types:** `1 + "a"` is an error with a hint, not silently `"1a"`.

---

## Author

**Abdul Mukeet**, Faisalabad, Pakistan · [LinkedIn](https://www.linkedin.com/in/abdul-mukeet07) · [GitHub](https://github.com/Abdul-Mukeet)

Built as the final project for Harvard's **CS50's Introduction to Programming with Python (CS50P)**.

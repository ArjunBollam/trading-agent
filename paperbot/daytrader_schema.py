"""Print one day-trader skill script's command-line options as JSON: `python daytrader_schema.py SCRIPT.py`.

Run in its own process (the scripts are third-party code, so the web server never imports them): it loads the
script, stops its `main()` at `parse_args`, and walks the argparse parser it built, so the Day Trader page shows
every command and every option the script really has.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys


class _Caught(Exception):
    def __init__(self, parser):
        self.parser = parser


def _kind(a: argparse.Action) -> str:
    if isinstance(a, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
        return "flag"
    if isinstance(a, argparse._AppendAction):
        return "list"
    if a.nargs in ("*", "+") or isinstance(a.nargs, int) and a.nargs > 1:
        return "list"
    if a.choices:
        return "choice"
    if a.type in (int,):
        return "int"
    if a.type in (float,):
        return "float"
    return "text"


def _json_safe(v):
    return v if isinstance(v, (str, int, float, bool)) or v is None else str(v)


def _options(p: argparse.ArgumentParser) -> list[dict]:
    out = []
    for a in p._actions:
        if isinstance(a, (argparse._HelpAction, argparse._SubParsersAction, argparse._VersionAction)):
            continue
        out.append({
            "dest": a.dest,
            "flag": a.option_strings[-1] if a.option_strings else None,  # the long form; None for a positional
            "kind": _kind(a),
            "choices": [str(c) for c in a.choices] if a.choices else None,
            "default": _json_safe(a.default) if a.default is not argparse.SUPPRESS else None,
            "required": bool(a.required) if a.option_strings else a.nargs not in ("?", "*"),
            "help": (a.help or "") if a.help != argparse.SUPPRESS else "",
            "metavar": _json_safe(a.metavar),
            "nargs": _json_safe(a.nargs),
            "const": _json_safe(a.const) if a.nargs == "?" else None,  # what `--write` alone means, for an optional value
            "inverted": isinstance(a, argparse._StoreFalseAction),
        })
    return out


def describe(path: str) -> dict:
    spec = importlib.util.spec_from_file_location("daytrader_skill", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    real = argparse.ArgumentParser.parse_args

    def stop(self, *a, **k):
        raise _Caught(self)

    argparse.ArgumentParser.parse_args = stop
    try:
        mod.main([])
    except _Caught as c:
        parser = c.parser
    finally:
        argparse.ArgumentParser.parse_args = real
    subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    about = {ch.dest: ch.help or "" for s in subs for ch in s._choices_actions}
    commands = [{"name": None, "about": parser.description or "", "options": _options(parser)}]
    if subs:
        commands = [{"name": name, "about": about.get(name, sp.description or ""), "options": _options(sp)}
                    for name, sp in subs[0].choices.items()]
        top = _options(parser)
        if top:  # options before the subcommand, shared by all of them
            for c in commands:
                c["shared"] = top
    return {"description": parser.description or "", "commands": commands}


if __name__ == "__main__":
    print(json.dumps(describe(sys.argv[1])))

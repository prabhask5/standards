"""Changes one setting in the text of a TOML file and leaves every other line, comments too, as its owner wrote it.
Python reads TOML and does not write it; what is written here is read back, so that it can only be right."""

from __future__ import annotations

import json
import re
import tomllib


def _key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k, ensure_ascii=False)


def _value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    raise TypeError(type(v))


def _at(data: dict, path: tuple[str, ...]):
    for k in path:
        data = data[k]
    return data


def put(text: str, table: tuple[str, ...], key: str, value) -> str:
    """The text with `key` of `[table]` at `value`; None takes it out, and a table of nothing with it."""
    lines = text.split("\n")
    heads = [(i, tuple(_parts(m[1]))) for i, line in enumerate(lines) if (m := re.match(r"\s*\[([^\[\]]+)\]\s*(#.*)?$", line))]
    begins = 0 if not table else next((i + 1 for i, t in heads if t == table), None)
    if begins is None:
        if value is None:
            return text
        lines = [*("\n".join(lines).rstrip("\n").split("\n")), "", f"[{'.'.join(map(_key, table))}]", ""]
        begins = len(lines) - 1
    ends = next((i for i, _ in heads if i >= begins), len(lines))
    at = next((i for i in range(begins, ends) if re.match(rf"\s*({re.escape(_key(key))}|{re.escape(json.dumps(key))})\s*=", lines[i])), None)
    if at is not None:
        last = at
        while last < ends:  # (a value may go over several lines)
            try:
                tomllib.loads("\n".join(lines[at:last + 1]))
                break
            except tomllib.TOMLDecodeError:
                last += 1
        comment = re.search(r"\s+#[^\"']*$", lines[last]) if at == last else None
        lines[at:last + 1] = [] if value is None else [f"{_key(key)} = {_value(value)}" + (comment[0] if comment else "")]
    elif value is not None:
        while ends > begins and not lines[ends - 1].strip() or ends > begins and lines[ends - 1].lstrip().startswith("#") and ends < len(lines):
            ends -= 1  # (what stands right above the next table is that one's)
        lines.insert(ends, f"{_key(key)} = {_value(value)}")
    if value is None and table:
        begins = next((i for i, line in enumerate(lines) if (m := re.match(r"\s*\[([^\[\]]+)\]\s*(#.*)?$", line)) and tuple(_parts(m[1])) == table), None)
        if begins is not None and not any(x.strip() for x in lines[begins + 1:begins + 2]):
            del lines[begins:begins + 1]
    new = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).rstrip("\n") + "\n"
    try:
        now = _at(tomllib.loads(new), table).get(key)
    except KeyError:
        now = None
    if now != value:
        raise ValueError(f"{'.'.join((*table, key))} could not be written: change it in the file itself")
    return new


def _parts(name: str) -> list[str]:
    return [json.loads(p) if p.startswith('"') else p for p in re.findall(r'"(?:[^"\\]|\\.)*"|[A-Za-z0-9_-]+', name)]

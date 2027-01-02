"""Pure-Python parser for World of Warcraft SavedVariables Lua tables."""

from __future__ import annotations

import glob
import os
import re
from typing import Any


class LuaParseError(ValueError):
    """Raised when a SavedVariables Lua file cannot be parsed."""


class _LuaLexer:
    """Tokenizer for WoW SavedVariables Lua table files."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.length = len(text)
        self.pos = 0

    def skip_ws_and_comments(self) -> None:
        while self.pos < self.length:
            ch = self.text[self.pos]
            if ch in " \t\r\n":
                self.pos += 1
            elif ch == "-" and self.pos + 1 < self.length and self.text[self.pos + 1] == "-":
                # Skip Lua line or block comment
                if self.text.startswith("--[[", self.pos):
                    end = self.text.find("]]", self.pos + 4)
                    self.pos = self.length if end == -1 else end + 2
                else:
                    end = self.text.find("\n", self.pos + 2)
                    self.pos = self.length if end == -1 else end + 1
            else:
                break

    def peek_char(self) -> str:
        self.skip_ws_and_comments()
        if self.pos >= self.length:
            return ""
        return self.text[self.pos]

    def read_string(self) -> str:
        quote = self.text[self.pos]
        self.pos += 1
        out: list[str] = []
        while self.pos < self.length:
            ch = self.text[self.pos]
            self.pos += 1
            if ch == quote:
                return "".join(out)
            if ch == "\\" and self.pos < self.length:
                esc = self.text[self.pos]
                self.pos += 1
                if esc == "n":
                    out.append("\n")
                elif esc == "r":
                    out.append("\r")
                elif esc == "t":
                    out.append("\t")
                elif esc in ("\\", '"', "'"):
                    out.append(esc)
                elif esc.isdigit():
                    digits = esc
                    for _ in range(2):
                        if self.pos < self.length and self.text[self.pos].isdigit():
                            digits += self.text[self.pos]
                            self.pos += 1
                        else:
                            break
                    out.append(chr(int(digits)))
                else:
                    out.append(esc)
            else:
                out.append(ch)
        raise LuaParseError("Unterminated string literal in Lua file.")

    def read_number(self) -> int | float:
        start = self.pos
        if self.text[self.pos] == "-":
            self.pos += 1
        has_dot = False
        has_exp = False
        while self.pos < self.length:
            ch = self.text[self.pos]
            if ch.isdigit():
                self.pos += 1
            elif ch == "." and not has_dot and not has_exp:
                has_dot = True
                self.pos += 1
            elif ch in ("e", "E") and not has_exp:
                has_exp = True
                self.pos += 1
                if self.pos < self.length and self.text[self.pos] in ("+", "-"):
                    self.pos += 1
            else:
                break
        num_str = self.text[start : self.pos]
        if num_str in ("", "-", ".", "-."):
            raise LuaParseError(f"Invalid number literal '{num_str}' in Lua file.")
        if has_dot or has_exp:
            return float(num_str)
        return int(num_str)

    def read_ident(self) -> str:
        start = self.pos
        while self.pos < self.length and (self.text[self.pos].isalnum() or self.text[self.pos] == "_"):
            self.pos += 1
        return self.text[start : self.pos]


def _parse_value(lex: _LuaLexer) -> Any:
    ch = lex.peek_char()
    if not ch:
        raise LuaParseError("Unexpected end of Lua file.")

    if ch == "{":
        return _parse_table(lex)
    if ch in ('"', "'"):
        return lex.read_string()
    if ch == "-" or ch.isdigit():
        return lex.read_number()

    ident = lex.read_ident()
    if ident == "true":
        return True
    if ident == "false":
        return False
    if ident == "nil":
        return None
    raise LuaParseError(f"Unexpected token '{ident}' at offset {lex.pos}.")


def _parse_table(lex: _LuaLexer) -> Any:
    lex.skip_ws_and_comments()
    if lex.text[lex.pos] != "{":
        raise LuaParseError(f"Expected '{{' at offset {lex.pos}.")
    lex.pos += 1

    entries: dict[Any, Any] = {}
    array_index = 1
    has_explicit_non_seq = False

    while True:
        ch = lex.peek_char()
        if not ch:
            raise LuaParseError("Unterminated table in Lua file.")
        if ch == "}":
            lex.pos += 1
            break

        if ch == "[":
            lex.pos += 1
            key = _parse_value(lex)
            if lex.peek_char() != "]":
                raise LuaParseError(f"Expected ']' at offset {lex.pos}.")
            lex.pos += 1
            if lex.peek_char() != "=":
                raise LuaParseError(f"Expected '=' after key at offset {lex.pos}.")
            lex.pos += 1
            val = _parse_value(lex)
            entries[key] = val
            if not isinstance(key, int) or isinstance(key, bool):
                has_explicit_non_seq = True
        else:
            # Either `ident = value` or positional array element
            saved_pos = lex.pos
            if ch.isalpha() or ch == "_":
                ident = lex.read_ident()
                if ident not in ("true", "false", "nil") and lex.peek_char() == "=":
                    lex.pos += 1
                    val = _parse_value(lex)
                    entries[ident] = val
                    has_explicit_non_seq = True
                else:
                    lex.pos = saved_pos
                    val = _parse_value(lex)
                    entries[array_index] = val
                    array_index += 1
            else:
                val = _parse_value(lex)
                entries[array_index] = val
                array_index += 1

        next_ch = lex.peek_char()
        if next_ch in (",", ";"):
            lex.pos += 1

    if not entries:
        return {}

    if not has_explicit_non_seq:
        n = len(entries)
        if all(isinstance(k, int) and not isinstance(k, bool) for k in entries) and set(entries.keys()) == set(
            range(1, n + 1)
        ):
            return [entries[i] for i in range(1, n + 1)]

    return entries


def parse_wow_saved_variables(file_path: str, var_name: str = "WoWProgressTrackerDB") -> dict[str, Any]:
    """Parse a WoW SavedVariables Lua file and return the root table dict."""
    with open(file_path, "r", encoding="utf-8-sig") as fh:
        content = fh.read()

    match = re.search(rf"(?m)^\s*{re.escape(var_name)}\s*=", content)
    if not match:
        raise LuaParseError(f"Variable '{var_name}' not found in {file_path}.")

    lex = _LuaLexer(content)
    lex.pos = match.end()
    data = _parse_value(lex)
    if not isinstance(data, dict):
        raise LuaParseError(f"Expected root table for '{var_name}'.")
    return data


def find_saved_variables_files() -> list[str]:
    """Search Windows Registry and common drives for WoWProgressTracker.lua files, newest first."""
    candidates: list[str] = []

    try:
        import winreg

        for reg_root in (
            r"SOFTWARE\WOW6432Node\Blizzard Entertainment\World of Warcraft",
            r"SOFTWARE\Blizzard Entertainment\World of Warcraft",
        ):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_root) as key:
                    install_path, _ = winreg.QueryValueEx(key, "InstallPath")
                    if install_path:
                        base_wow = os.path.dirname(install_path.rstrip("\\/"))
                        candidates.extend(
                            glob.glob(
                                os.path.join(
                                    base_wow, "_retail_", "WTF", "Account", "*", "SavedVariables", "WoWProgressTracker.lua"
                                )
                            )
                        )
            except OSError:
                continue
    except Exception:
        pass

    search_patterns = [
        r"{drive}:\World of Warcraft\_retail_\WTF\Account\*\SavedVariables\WoWProgressTracker.lua",
        r"{drive}:\Program Files (x86)\World of Warcraft\_retail_\WTF\Account\*\SavedVariables\WoWProgressTracker.lua",
        r"{drive}:\Program Files\World of Warcraft\_retail_\WTF\Account\*\SavedVariables\WoWProgressTracker.lua",
        r"{drive}:\Games\World of Warcraft\_retail_\WTF\Account\*\SavedVariables\WoWProgressTracker.lua",
    ]
    for drive in ("C", "D", "E", "F", "G"):
        if not os.path.exists(f"{drive}:\\"):
            continue
        for pat in search_patterns:
            candidates.extend(glob.glob(pat.format(drive=drive)))

    unique = sorted(set(candidates), key=lambda p: os.path.getmtime(p), reverse=True)
    return unique

# SPDX-License-Identifier: MIT
"""Tokenizer for OpenUI Lang (language.md, section 1.3). Lexing never fails.

Follows @openuidev/lang-core's lexer so streamed and batch parses agree with the reference
byte for byte, including its recovery for half-received strings.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

from .jsvalues import js_num, js_string_to_number


class T(IntEnum):
    NEWLINE = 0
    LPAREN = 1
    RPAREN = 2
    LBRACK = 3
    RBRACK = 4
    LBRACE = 5
    RBRACE = 6
    COMMA = 7
    COLON = 8
    EQUALS = 9
    TRUE = 10
    FALSE = 11
    NULL = 12
    EOF = 13
    STR = 14
    NUM = 15
    IDENT = 16  # lowercase identifier: a reference
    TYPE = 17  # PascalCase identifier: a component name or a reference
    STATE_VAR = 18  # $identifier
    DOT = 19
    PLUS = 20
    MINUS = 21
    STAR = 22
    SLASH = 23
    PERCENT = 24
    EQ_EQ = 25
    NOT_EQ = 26
    GREATER = 27
    LESS = 28
    GREATER_EQ = 29
    LESS_EQ = 30
    AND = 31
    OR = 32
    NOT = 33
    QUESTION = 34
    BUILTIN_CALL = 35  # @identifier


@dataclass(slots=True)
class Token:
    t: T
    v: Any = None
    start: int | None = None  # source offset, set on identifiers, newlines and EOF


_SINGLE = {
    "(": T.LPAREN,
    ")": T.RPAREN,
    "[": T.LBRACK,
    "]": T.RBRACK,
    "{": T.LBRACE,
    "}": T.RBRACE,
    ",": T.COMMA,
    ":": T.COLON,
    ".": T.DOT,
    "?": T.QUESTION,
    "+": T.PLUS,
    "*": T.STAR,
    "%": T.PERCENT,
}
_AFTER_VALUE = {
    T.NUM,
    T.STR,
    T.IDENT,
    T.TYPE,
    T.RPAREN,
    T.RBRACK,
    T.TRUE,
    T.FALSE,
    T.NULL,
    T.STATE_VAR,
    T.BUILTIN_CALL,
}


def _is_digit(c: str) -> bool:
    return "0" <= c <= "9"


def _is_alpha(c: str) -> bool:
    return ("a" <= c <= "z") or ("A" <= c <= "Z") or c == "_"


def _is_word(c: str) -> bool:
    return _is_alpha(c) or _is_digit(c)


def _decode_double_quoted(raw: str, closed: bool) -> str:
    """JSON escapes, as the reference uses ``JSON.parse``; raw text when that fails."""
    try:
        value = json.loads(raw if closed else raw + '"')
        if isinstance(value, str):
            return value
    except ValueError:
        pass
    stripped = raw[1:] if raw.startswith('"') else raw
    return stripped[:-1] if stripped.endswith('"') else stripped


def tokenize(src: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    n = len(src)
    while i < n:
        while i < n and src[i] in " \t\r":
            i += 1
        if i >= n:
            break
        c = src[i]
        if c == "\n":
            tokens.append(Token(T.NEWLINE, start=i))
            i += 1
            continue
        if c in _SINGLE:
            tokens.append(Token(_SINGLE[c]))
            i += 1
            continue
        if c == "=":
            if i + 1 < n and src[i + 1] == "=":
                tokens.append(Token(T.EQ_EQ))
                i += 2
            else:
                tokens.append(Token(T.EQUALS))
                i += 1
            continue
        if c == "!":
            if i + 1 < n and src[i + 1] == "=":
                tokens.append(Token(T.NOT_EQ))
                i += 2
            else:
                tokens.append(Token(T.NOT))
                i += 1
            continue
        if c == ">":
            if i + 1 < n and src[i + 1] == "=":
                tokens.append(Token(T.GREATER_EQ))
                i += 2
            else:
                tokens.append(Token(T.GREATER))
                i += 1
            continue
        if c == "<":
            if i + 1 < n and src[i + 1] == "=":
                tokens.append(Token(T.LESS_EQ))
                i += 2
            else:
                tokens.append(Token(T.LESS))
                i += 1
            continue
        if c == "&":
            tokens.append(Token(T.AND))
            i += 2 if i + 1 < n and src[i + 1] == "&" else 1
            continue
        if c == "|":
            tokens.append(Token(T.OR))
            i += 2 if i + 1 < n and src[i + 1] == "|" else 1
            continue
        if c == "#" or (c == "/" and i + 1 < n and src[i + 1] == "/"):
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c == "/":
            tokens.append(Token(T.SLASH))
            i += 1
            continue
        if c == '"':
            start = i
            i += 1
            closed = False
            while i < n:
                if src[i] == "\\":
                    i += 2
                elif src[i] == '"':
                    i += 1
                    closed = True
                    break
                else:
                    i += 1
            i = min(i, n)
            tokens.append(Token(T.STR, _decode_double_quoted(src[start:i], closed)))
            continue
        if c == "'":
            i += 1
            out: list[str] = []
            while i < n:
                ch = src[i]
                if ch == "\\":
                    i += 1
                    if i < n:
                        esc = src[i]
                        out.append({"'": "'", "\\": "\\", "n": "\n", "t": "\t"}.get(esc, esc))
                        i += 1
                elif ch == "'":
                    i += 1
                    break
                else:
                    out.append(ch)
                    i += 1
            tokens.append(Token(T.STR, "".join(out)))
            continue
        if c == "-":
            prev = tokens[-1] if tokens else None
            after_value = prev is not None and prev.t in _AFTER_VALUE
            if after_value or not (i + 1 < n and _is_digit(src[i + 1])):
                tokens.append(Token(T.MINUS))
                i += 1
                continue
        if _is_digit(c) or (c == "-" and i + 1 < n and _is_digit(src[i + 1])):
            start = i
            if src[i] == "-":
                i += 1
            while i < n and _is_digit(src[i]):
                i += 1
            if i < n and src[i] == "." and i + 1 < n and _is_digit(src[i + 1]):
                i += 1
                while i < n and _is_digit(src[i]):
                    i += 1
            if i < n and src[i] in "eE":
                i += 1
                if i < n and src[i] in "+-":
                    i += 1
                while i < n and _is_digit(src[i]):
                    i += 1
            tokens.append(Token(T.NUM, js_num(js_string_to_number(src[start:i]))))
            continue
        if c == "$" and i + 1 < n and _is_alpha(src[i + 1]):
            start = i
            i += 1
            while i < n and _is_word(src[i]):
                i += 1
            tokens.append(Token(T.STATE_VAR, src[start:i], start))
            continue
        if _is_alpha(c):
            start = i
            while i < n and _is_word(src[i]):
                i += 1
            word = src[start:i]
            if word == "true":
                tokens.append(Token(T.TRUE))
            elif word == "false":
                tokens.append(Token(T.FALSE))
            elif word == "null":
                tokens.append(Token(T.NULL))
            else:
                kind = T.TYPE if "A" <= c <= "Z" else T.IDENT
                tokens.append(Token(kind, word, start))
            continue
        if c == "@" and i + 1 < n and _is_alpha(src[i + 1]):
            i += 1
            start = i
            while i < n and _is_word(src[i]):
                i += 1
            tokens.append(Token(T.BUILTIN_CALL, src[start:i]))
            continue
        i += 1  # any other character is skipped (language.md, section 1.3)
    tokens.append(Token(T.EOF, start=n))
    return tokens

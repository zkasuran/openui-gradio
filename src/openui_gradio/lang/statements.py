# SPDX-License-Identifier: MIT
"""Statement boundaries and implicit closing (language.md, sections 1.4 and 4).

The batch parser, the streaming parser and the edit merge share these functions, so they agree on
statement boundaries byte for byte, as the spec requires.
"""

from __future__ import annotations

from dataclasses import dataclass

from .lexer import T, Token


@dataclass(slots=True)
class RawStmt:
    id: str
    id_token_type: T
    tokens: list[Token]
    start: int | None = None  # offset of the identifier
    end: int | None = None  # offset of the newline (or end of input) that closes the statement


_CLOSER = {"(": ")", "[": "]", "{": "}"}


_OPENER = {")": "(", "]": "[", "}": "{"}


def auto_close(text: str) -> tuple[str, bool]:
    """Close an unterminated string, then unclosed brackets in reverse order.

    Returns the closed text and whether anything had to be closed (the ``incomplete`` flag).
    A closing bracket that does not match is skipped and leaves the stack alone.
    """
    stack: list[str] = []
    in_str: str | None = None
    esc = False
    for c in text:
        if esc:
            esc = False
            continue
        if c == "\\" and in_str:
            esc = True
            continue
        if in_str:
            if c == in_str:
                in_str = None
            continue
        if c in "\"'":
            in_str = c
            continue
        if c in "([{":
            stack.append(c)
        elif stack and stack[-1] == _OPENER.get(c):
            stack.pop()
    incomplete = bool(in_str) or bool(stack)
    if not incomplete:
        return text, False
    out = text
    if in_str:
        if esc:
            out += "\\"
        out += in_str
    for opener in reversed(stack):
        out += _CLOSER[opener]
    return out, True


def split(tokens: list[Token]) -> list[RawStmt]:
    """Split a token stream into ``name = expression`` statements.

    Newlines end a statement only at bracket depth zero and outside an open ternary; a next line
    that starts with ``?`` continues it. Lines without the statement shape are skipped.
    """
    stmts: list[RawStmt] = []
    pos = 0
    count = len(tokens)
    while pos < count:
        while pos < count and tokens[pos].t == T.NEWLINE:
            pos += 1
        if pos >= count or tokens[pos].t == T.EOF:
            break
        tok = tokens[pos]
        if tok.t not in (T.IDENT, T.TYPE, T.STATE_VAR):
            while pos < count and tokens[pos].t not in (T.NEWLINE, T.EOF):
                pos += 1
            continue
        ident = str(tok.v)
        id_type = tok.t
        pos += 1
        if pos >= count or tokens[pos].t != T.EQUALS:
            while pos < count and tokens[pos].t not in (T.NEWLINE, T.EOF):
                pos += 1
            continue
        pos += 1
        expr: list[Token] = []
        depth = 0
        ternary = 0
        while pos < count and tokens[pos].t != T.EOF:
            tt = tokens[pos].t
            if tt == T.NEWLINE and depth <= 0 and ternary <= 0:
                peek = pos + 1
                while peek < count and tokens[peek].t == T.NEWLINE:
                    peek += 1
                next_t = tokens[peek].t if peek < count else T.EOF
                if next_t == T.QUESTION or (next_t == T.COLON and ternary > 0):
                    pos += 1
                    continue
                break
            if tt == T.NEWLINE:
                pos += 1
                continue
            if tt in (T.LPAREN, T.LBRACK, T.LBRACE):
                depth += 1
            elif tt in (T.RPAREN, T.RBRACK, T.RBRACE) and depth > 0:
                depth -= 1
            elif tt == T.QUESTION and depth == 0:
                ternary += 1
            elif tt == T.COLON and depth == 0 and ternary > 0:
                ternary -= 1
            expr.append(tokens[pos])
            pos += 1
        if expr:
            end = tokens[pos].start if pos < count else None
            stmts.append(RawStmt(ident, id_type, expr, tok.start, end))
    return stmts

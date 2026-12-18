# SPDX-License-Identifier: MIT
"""Pratt parser for OpenUI Lang expressions (language.md, sections 1.5 and 1.6)."""

from __future__ import annotations

from collections.abc import Callable

from . import ast as A
from .builtins import is_builtin
from .jsvalues import js_to_string
from .lexer import T, Token

PREC_TERNARY = 1
PREC_OR = 2
PREC_AND = 3
PREC_EQ = 4
PREC_CMP = 5
PREC_ADD = 6
PREC_MUL = 7
PREC_UNARY = 8
PREC_MEMBER = 9

_INFIX_PREC = {
    T.QUESTION: PREC_TERNARY,
    T.OR: PREC_OR,
    T.AND: PREC_AND,
    T.EQ_EQ: PREC_EQ,
    T.NOT_EQ: PREC_EQ,
    T.GREATER: PREC_CMP,
    T.LESS: PREC_CMP,
    T.GREATER_EQ: PREC_CMP,
    T.LESS_EQ: PREC_CMP,
    T.PLUS: PREC_ADD,
    T.MINUS: PREC_ADD,
    T.STAR: PREC_MUL,
    T.SLASH: PREC_MUL,
    T.PERCENT: PREC_MUL,
    T.DOT: PREC_MEMBER,
    T.LBRACK: PREC_MEMBER,
}
_BINARY = {
    T.PLUS: ("+", PREC_ADD),
    T.MINUS: ("-", PREC_ADD),
    T.STAR: ("*", PREC_MUL),
    T.SLASH: ("/", PREC_MUL),
    T.PERCENT: ("%", PREC_MUL),
    T.EQ_EQ: ("==", PREC_EQ),
    T.NOT_EQ: ("!=", PREC_EQ),
    T.GREATER: (">", PREC_CMP),
    T.LESS: ("<", PREC_CMP),
    T.GREATER_EQ: (">=", PREC_CMP),
    T.LESS_EQ: ("<=", PREC_CMP),
    T.AND: ("&&", PREC_AND),
    T.OR: ("||", PREC_OR),
}
_EOF = Token(T.EOF)
_KEY_TOKENS = (T.IDENT, T.STR, T.TYPE, T.NUM)


def _key_text(tok: Token) -> str:
    """An object key or member field from its token (numbers as JavaScript prints them)."""
    if tok.t == T.NUM:
        return js_to_string(tok.v)
    return str(tok.v)


def parse_expression(tokens: list[Token]) -> A.Node:
    pos = 0

    def cur() -> Token:
        return tokens[pos] if pos < len(tokens) else _EOF

    def adv() -> Token:
        nonlocal pos
        tok = cur()
        pos += 1
        return tok

    def eat(kind: T) -> None:
        nonlocal pos
        if cur().t == kind:
            pos += 1

    def peek_t(offset: int) -> T:
        i = pos + offset
        return tokens[i].t if i < len(tokens) else T.EOF

    def parse_expr(min_prec: int = 0) -> A.Node:
        left = parse_prefix()
        while _INFIX_PREC.get(cur().t, 0) > min_prec:
            left = parse_infix(left)
        return left

    def parse_prefix() -> A.Node:
        tok = cur()
        t = tok.t
        if t == T.STR:
            adv()
            return A.Str(tok.v)
        if t == T.NUM:
            adv()
            return A.Num(tok.v)
        if t == T.TRUE:
            adv()
            return A.Bool(True)
        if t == T.FALSE:
            adv()
            return A.Bool(False)
        if t == T.NULL:
            adv()
            return A.Null()
        if t == T.LBRACK:
            return parse_arr()
        if t == T.LBRACE:
            return parse_obj()
        if t == T.STATE_VAR:
            name = str(tok.v)
            adv()
            if cur().t == T.EQUALS:
                adv()
                return A.Assign(name, parse_expr(0))
            return A.StateRef(name)
        if t == T.TYPE:
            name = str(tok.v)
            # Built-ins need the @ prefix; only Action works with or without it.
            if peek_t(1) == T.LPAREN and (not is_builtin(name) or name == "Action"):
                return parse_comp()
            adv()
            return A.Ref(name)
        if t == T.BUILTIN_CALL:
            if peek_t(1) == T.LPAREN:
                call = parse_comp()
                if isinstance(call, A.Comp) and not is_builtin(call.name):
                    call.fn = True
                return call
            adv()
            return A.Ref(str(tok.v))
        if t == T.IDENT:
            adv()
            return A.Ref(str(tok.v))
        if t == T.NOT:
            adv()
            return A.UnaryOp("!", parse_expr(PREC_UNARY))
        if t == T.MINUS:
            adv()
            return A.UnaryOp("-", parse_expr(PREC_UNARY))
        if t == T.LPAREN:
            adv()
            inner = parse_expr(0)
            eat(T.RPAREN)
            return inner
        adv()  # an unknown token is skipped and reads as null
        return A.Null()

    def parse_infix(left: A.Node) -> A.Node:
        tok = cur()
        t = tok.t
        binary = _BINARY.get(t)
        if binary:
            adv()
            op, prec = binary
            return A.BinOp(op, left, parse_expr(prec))
        if t == T.QUESTION:
            adv()
            then = parse_expr(0)
            eat(T.COLON)
            return A.Ternary(left, then, parse_expr(0))
        if t == T.DOT:
            adv()
            field_tok = cur()
            adv()
            if field_tok.t in _KEY_TOKENS:
                field = _key_text(field_tok)
            elif field_tok.t == T.STATE_VAR:
                field = str(field_tok.v)[1:]
            else:
                field = "?"
            return A.Member(left, field)
        if t == T.LBRACK:
            adv()
            index = parse_expr(0)
            eat(T.RBRACK)
            return A.Index(left, index)
        return left

    def parse_list(close: T, item: Callable[[], None]) -> None:
        while cur().t not in (close, T.EOF):
            item()
            if cur().t == T.COMMA:
                adv()
        eat(close)

    def parse_comp() -> A.Node:
        name = str(cur().v)
        adv()
        eat(T.LPAREN)
        args: list[A.Node] = []
        parse_list(T.RPAREN, lambda: args.append(parse_expr(0)))
        return A.Comp(name, args)

    def parse_arr() -> A.Node:
        adv()
        els: list[A.Node] = []
        parse_list(T.RBRACK, lambda: els.append(parse_expr(0)))
        return A.Arr(els)

    def parse_obj() -> A.Node:
        adv()
        entries: list[tuple[str, A.Node]] = []

        def entry() -> None:
            kt = cur()
            adv()
            if kt.t in _KEY_TOKENS:
                key = _key_text(kt)
            elif kt.t == T.STATE_VAR:
                key = str(kt.v)[1:]
            else:
                key = "?"
            eat(T.COLON)
            entries.append((key, parse_expr(0)))

        parse_list(T.RBRACE, entry)
        return A.Obj(entries)

    return parse_expr(0)

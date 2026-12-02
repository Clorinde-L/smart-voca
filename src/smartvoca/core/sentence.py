#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - smart-voca - 예문에서 영단어 자리를 찾아 빈칸으로 바꾼다 (ADR-35)
# 파일 위치: src/smartvoca/core/sentence.py
"""예문 빈칸.

예문에는 영단어가 바뀐 꼴로 들어 있을 수 있다(apply → applied, relocate → relocating).
그래서 먼저 그대로 찾고, 없으면 첫 낱말의 줄기(끝의 e·y 를 뗀 것) 뒤에 굴절 어미(-s, -ed, -ing …)가
붙은 꼴을 찾는다. 아무 글자나 붙이면 car 가 cargo 에 걸리므로 어미를 정해 둔다. 끝 자음을 겹쳐 쓰는 꼴
(stop → stopped)도 받는다.
사용자가 적은 예문은 등록할 때 이 규칙으로 찾을 수 있는지 검사한다(core/validation.py).
"""
from __future__ import annotations

import re

BLANK = "_____"
_SUFFIXES = "s|es|d|ed|ing|ies|ied|ying|er|ers|est|ier|iest"


def _pattern(word: str, inflect: bool) -> re.Pattern[str]:
    tokens = word.split()
    first = re.escape(tokens[0])
    if inflect:
        head = tokens[0]
        stem = head[:-1] if len(head) > 3 and head[-1] in "eyEY" else head
        first = re.escape(stem) + "(?:%s)?(?:%s)" % (re.escape(head[-1]), _SUFFIXES)
    rest = "".join(r"\s+" + re.escape(token) for token in tokens[1:])
    return re.compile(r"(?<![A-Za-z])" + first + rest + r"(?![A-Za-z])", re.IGNORECASE)


def find_blank(sentence: str, word: str) -> tuple[int, int] | None:
    """예문 안 영단어 자리 (시작, 끝). 그대로 쓴 곳을 먼저, 없으면 바뀐 꼴. 못 찾으면 None."""
    if not sentence or not word.strip():
        return None
    for inflect in (False, True):
        match = _pattern(word, inflect).search(sentence)
        if match:
            return match.span()
    return None


def make_blank(sentence: str, word: str) -> tuple[str, str] | None:
    """(빈칸을 넣은 예문, 빈칸에 들어갈 글). 영단어를 찾지 못하면 None."""
    span = find_blank(sentence, word)
    if span is None:
        return None
    start, end = span
    filled = sentence[start:end]
    # 문장 첫머리라 대문자로 쓴 것은 단어장 꼴(소문자)로 돌린다. 보기 가운데 정답만 대문자면 티가 난다
    if filled[:1].isupper() and word[:1].islower():
        filled = filled[:1].lower() + filled[1:]
    return sentence[:start] + BLANK + sentence[end:], filled

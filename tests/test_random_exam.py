#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - smart-voca - 실력 시험 고정 구성과 최근 학습 일차 테스트 (ADR-36)
# 파일 위치: tests/test_random_exam.py
from __future__ import annotations

import random
from collections import Counter

import pytest
from conftest import make_words, right_answers

from smartvoca.core.exam import RANDOM_EXAM_PLAN, build_mixed_exam, grade_exam, plan_slots
from smartvoca.core.models import RANDOM_EXAM_SIZE, SELECTABLE_FORMATS, DayStatus, Direction, QuestionFormat, Word
from smartvoca.core.schedule import recent_day
from smartvoca.core.validation import parse_format

EN_KO, KO_EN, SENTENCE = Direction.EN_KO, Direction.KO_EN, Direction.SENTENCE
CHOICE, SHORT, OX = QuestionFormat.CHOICE, QuestionFormat.SHORT, QuestionFormat.OX


def words_with_examples(count: int, with_example: int) -> list[Word]:
    """앞의 with_example 개만 예문이 있는 단어."""
    return [
        Word(i, word.word, word.meaning, word.id, f"I like {word.word} a lot." if i < with_example else "")
        for i, word in enumerate(make_words(count))
    ]


# ── 구성 ────────────────────────────────────────────────────
def test_구성은_25문제이고_모든_유형과_형식이_나온다():
    assert sum(count for _, _, count in RANDOM_EXAM_PLAN) == RANDOM_EXAM_SIZE == 25
    assert {direction for direction, _, _ in RANDOM_EXAM_PLAN} == {EN_KO, KO_EN, SENTENCE}
    assert {fmt for _, fmt, _ in RANDOM_EXAM_PLAN} == set(SELECTABLE_FORMATS)


def test_유형에_어울리는_형식만_짝짓는다():
    """영→한은 4지선다만(OX 는 반을 찍어 맞히고, 뜻 단답형은 채점이 모호하다)."""
    pairs = {(direction, fmt) for direction, fmt, _ in RANDOM_EXAM_PLAN}
    assert pairs == {(EN_KO, CHOICE), (KO_EN, CHOICE), (KO_EN, SHORT), (SENTENCE, CHOICE), (SENTENCE, OX)}


def test_25문제면_계획한_수와_같고_영역_순서대로다():
    slots = plan_slots(25)
    assert Counter(slots) == Counter({(d, f): n for d, f, n in RANDOM_EXAM_PLAN})
    order = [(d, f) for d, f, _ in RANDOM_EXAM_PLAN]
    assert slots == sorted(slots, key=order.index)


@pytest.mark.parametrize("count", [1, 3, 5, 7, 12, 20])
def test_문제가_적어도_한_영역에_몰리지_않는다(count):
    slots = plan_slots(count)
    assert len(slots) == count
    assert len(set(slots)) == min(count, len(RANDOM_EXAM_PLAN))
    got = Counter(slots)
    for direction, fmt, planned in RANDOM_EXAM_PLAN:  # 계획 비율에서 한 문제 넘게 벗어나지 않는다
        assert abs(got[(direction, fmt)] - count * planned / RANDOM_EXAM_SIZE) <= 1


def test_25개를_넘게_달라고_해도_25문제():
    assert len(plan_slots(100)) == RANDOM_EXAM_SIZE


# ── 시험지 ──────────────────────────────────────────────────
def test_실력_시험지는_구성대로_나오고_단어가_겹치지_않는다():
    wordbook = words_with_examples(60, with_example=60)
    exam = build_mixed_exam(wordbook[:25], wordbook, random.Random(3))
    got = Counter((q.direction, q.format) for q in exam.questions)
    assert got == Counter({(d, f): n for d, f, n in RANDOM_EXAM_PLAN})
    assert len({q.target.id for q in exam.questions}) == 25
    assert grade_exam(exam, right_answers(exam)).correct_count == 25


def test_예문이_있는_단어가_문장_빈칸에_간다():
    wordbook = words_with_examples(60, with_example=30)
    exam = build_mixed_exam(wordbook[:25], wordbook, random.Random(5))  # 앞 25개는 모두 예문이 있다
    for question in exam.questions:
        if question.direction is SENTENCE:
            assert question.target.example
    targets = wordbook[20:45]  # 예문 있는 단어 10개, 없는 단어 15개: 문장 빈칸 9자리는 모두 채운다
    exam = build_mixed_exam(targets, wordbook, random.Random(5))
    sentence = [q for q in exam.questions if q.direction is SENTENCE]
    assert len(sentence) == 9 and all(q.target.example for q in sentence)


def test_예문이_모자라면_남는_문장_빈칸_자리는_영한_4지선다로():
    wordbook = words_with_examples(60, with_example=4)
    exam = build_mixed_exam(wordbook[:25], wordbook, random.Random(7))
    got = Counter((q.direction, q.format) for q in exam.questions)
    assert got[(SENTENCE, CHOICE)] + got[(SENTENCE, OX)] == 4
    assert got[(EN_KO, CHOICE)] == 8 + 5
    assert len(exam.questions) == 25


def test_같은_시드면_같은_실력_시험지():
    wordbook = words_with_examples(60, with_example=60)
    first = build_mixed_exam(wordbook[:25], wordbook, random.Random(9))
    second = build_mixed_exam(wordbook[:25], wordbook, random.Random(9))
    assert first == second


def test_섞기_형식은_사용자가_고를_수_없다():
    assert parse_format("mix") is None
    assert parse_format("choice") is CHOICE


# ── 최근 학습 일차 ──────────────────────────────────────────
A, M, D = DayStatus.AVAILABLE, DayStatus.MEMORIZED, DayStatus.DONE


@pytest.mark.parametrize(
    ("statuses", "last_day", "expected"),
    [
        ([A, A, A], None, 1),        # 처음이면 1일차
        ([A, A, M, A], 3, 3),        # 3일차를 하다 왔으면 3일차
        ([D, A, A, A], 3, 3),        # 앞 일차가 남아 있어도 최근 것
        ([A, A, D, A], 3, 4),        # 최근 일차를 끝냈으면 그 뒤
        ([A, D, D, D], 3, 1),        # 뒤에 남은 일차가 없으면 가장 앞
        ([D, D, D], 2, None),        # 모두 끝냈으면 없음
        ([A, A], 9, 1),              # 일차를 다시 나눠 없는 일차면 가장 앞
    ],
)
def test_최근_학습_일차(statuses, last_day, expected):
    assert recent_day(statuses, last_day) == expected

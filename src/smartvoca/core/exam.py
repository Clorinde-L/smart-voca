#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-11 - smart-voca - 시험지 생성(형식·방향), 가중 출제, 채점 (PR-05, PR-06)
# 파일 위치: src/smartvoca/core/exam.py
# 2026-12-02 문장 빈칸 유형 (ADR-35), 실력 시험 고정 구성 (ADR-36)
"""시험 로직. 일차 시험·오답 시험·실력 시험이 함께 쓴다.

2026-11-25 형식(4지선다·단답형·OX)과 방향(영→한·한→영·섞기), 가중 출제를 넣었다 (ADR-27,
VOCA-FR-021~024). 2026-12-02 문장 빈칸 유형을 더했다 (ADR-35). 같은 날 실력 시험은 고르지 않고
모든 유형·형식을 정해진 구성(RANDOM_EXAM_PLAN)대로 섞어 낸다 (ADR-36). 난수는 인자로 받은 random.Random 으로만 쓴다.
같은 시드와 같은 입력이면 같은 시험지가 나오므로 테스트에서 결과를 재현할 수 있다 (NFR-04).
"""
from __future__ import annotations

import random
import re
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence

from .models import (
    CHOICE_COUNT,
    RANDOM_EXAM_SIZE,
    Answer,
    Direction,
    Exam,
    ExamResult,
    ItemResult,
    Question,
    QuestionFormat,
    Word,
    WordStat,
)
from .sentence import make_blank

OX_CHOICES = ("O", "X")


# ── 시험지 만들기 ───────────────────────────────────────────
def resolve_direction(direction: Direction, rng: random.Random, target: Word | None = None) -> Direction:
    """이 문제의 실제 유형 (VOCA-FR-023, ADR-35).

    - 섞기: 영→한·한→영, 그리고 예문이 있으면 문장 빈칸까지 셋 중 하나
    - 문장 빈칸인데 예문이 없거나 예문에서 단어를 못 찾으면 영→한
    """
    has_sentence = target is not None and make_blank(target.example, target.word) is not None
    if direction is Direction.MIX:
        options = (Direction.EN_KO, Direction.KO_EN) + ((Direction.SENTENCE,) if has_sentence else ())
        return rng.choice(options)
    if direction is Direction.SENTENCE and not has_sentence:
        return Direction.EN_KO
    return direction


_POS = re.compile(r"\[([^\]]*)\]")


def part_of_speech(meaning: str) -> str:
    """뜻의 첫 품사 표시. "[동] 옮기다" → "동". 없으면 빈 글."""
    match = _POS.match(meaning.strip())
    return match.group(1) if match else ""


def _distractors(
    pool: Sequence[str], count: int, excluded: Collection[str], rng: random.Random
) -> list[str]:
    """pool 에서 excluded 가 아닌 것을 count 개 뽑는다.

    count + len(excluded) 개를 뽑아 걸러 내면, 다시 뽑는 반복 없이 늘 count 개가 남는다.
    """
    sample_size = min(len(pool), count + len(excluded))
    picked = [item for item in rng.sample(pool, sample_size) if item not in excluded][:count]
    if len(picked) < count:
        raise ValueError(f"보기를 만들 단어가 부족합니다 (서로 다른 뜻·단어가 {count + 1}개 이상 필요)")
    return picked


class _Pools:
    """보기 후보. 뜻은 중복 없이, 단어는 뜻이 같은 단어끼리 묶어 둔다.

    오답 보기를 "다른 단어"가 아니라 "다른 뜻"에서 뽑는 이유: 뜻이 같은 단어가 있어도
    보기에 같은 문장이 두 번 나오거나 정답이 둘이 되지 않게 하기 위함이다 (ADR-04).
    """

    def __init__(self, wordbook: Sequence[Word]):
        self.meanings = list(dict.fromkeys(word.meaning for word in wordbook))
        self.words = [word.word for word in wordbook]
        self.words_by_meaning: dict[str, set[str]] = defaultdict(set)
        self.words_by_pos: dict[str, list[str]] = defaultdict(list)
        for word in wordbook:
            self.words_by_meaning[word.meaning].add(word.word)
            self.words_by_pos[part_of_speech(word.meaning)].append(word.word)

    def for_question(self, target: Word, direction: Direction, answer: str) -> tuple[list[str], set[str]]:
        """(보기 후보, 정답과 같은 것으로 칠 값들)."""
        if direction is Direction.EN_KO:
            return self.meanings, {target.meaning}
        same = self.words_by_meaning[target.meaning] | {target.word, answer}
        if direction is Direction.SENTENCE:
            # 빈칸 보기는 품사가 같은 단어에서 고른다. 품사가 다르면 문장 꼴만 보고도 지울 수 있어서다.
            # 같은 품사가 모자라면 전체 단어에서 고른다
            same_pos = self.words_by_pos[part_of_speech(target.meaning)]
            if len(same_pos) >= CHOICE_COUNT + len(same):
                return same_pos, same
        return self.words, same


def _make_question(
    target: Word, direction: Direction, question_format: QuestionFormat, pools: _Pools, rng: random.Random
) -> Question:
    """문제 1개. direction 은 이미 정해진 실제 유형(MIX 아님)이다."""
    if direction is Direction.EN_KO:
        prompt, answer = target.word, target.meaning
    elif direction is Direction.SENTENCE:
        prompt, answer = make_blank(target.example, target.word)
    else:
        prompt, answer = target.meaning, target.word
    pool, same_as_answer = pools.for_question(target, direction, answer)

    if question_format is QuestionFormat.CHOICE:
        choices = [answer, *_distractors(pool, CHOICE_COUNT - 1, same_as_answer, rng)]
        rng.shuffle(choices)
        return Question(
            target, direction, question_format, prompt, answer,
            choices=tuple(choices), answer_index=choices.index(answer),
        )
    if question_format is QuestionFormat.OX:
        # 절반은 맞는 짝, 절반은 다른 뜻(단어)을 보여 준다
        is_match = rng.random() < 0.5
        shown = answer if is_match else _distractors(pool, 1, same_as_answer, rng)[0]
        return Question(
            target, direction, question_format, prompt, answer,
            choices=OX_CHOICES, answer_index=0 if is_match else 1, shown=shown,
        )
    if question_format is QuestionFormat.SHORT:
        return Question(target, direction, question_format, prompt, answer)
    raise ValueError(f"문제 하나에 쓸 수 없는 형식입니다: {question_format.label}")


def build_exam(
    targets: Sequence[Word],
    wordbook: Sequence[Word],
    rng: random.Random,
    direction: Direction = Direction.EN_KO,
    question_format: QuestionFormat = QuestionFormat.CHOICE,
) -> Exam:
    """일차·오답 시험. targets 의 단어마다 고른 유형·형식으로 문제를 하나씩 만든다.
    문제 순서는 섞는다 (FR-14, VOCA-FR-023·024)."""
    if not targets:
        raise ValueError("출제할 단어가 없습니다")
    pools = _Pools(wordbook)
    questions = []
    for target in rng.sample(list(targets), len(targets)):  # 문제 순서 섞기 (원본은 그대로)
        actual = resolve_direction(direction, rng, target)
        questions.append(_make_question(target, actual, question_format, pools, rng))
    return Exam(tuple(questions))


# ── 실력 시험: 정해진 구성 (ADR-36) ─────────────────────────
# 실제 시험지처럼 유형·형식을 고르지 않고 모두 섞어 낸다. 유형마다 어울리는 형식만 짝짓는다.
# - 영→한: 4지선다. 뜻은 길고 여러 개라 단답형은 채점이 모호하고, OX 는 반은 찍어도 맞는다
# - 한→영: 4지선다와 단답형. 철자까지 떠올리는 연습은 한→영 단답형이 가장 알맞다
# - 문장 빈칸: 4지선다(토익 Part 5 꼴)와 OX(이 단어가 빈칸에 맞는가)
# 순서대로 영역을 나눠 낸다. 같은 영역 안의 단어 순서는 무작위다. 수를 모두 더하면 RANDOM_EXAM_SIZE 다.
RANDOM_EXAM_PLAN: tuple[tuple[Direction, QuestionFormat, int], ...] = (
    (Direction.EN_KO, QuestionFormat.CHOICE, 8),
    (Direction.KO_EN, QuestionFormat.CHOICE, 4),
    (Direction.KO_EN, QuestionFormat.SHORT, 4),
    (Direction.SENTENCE, QuestionFormat.CHOICE, 6),
    (Direction.SENTENCE, QuestionFormat.OX, 3),
)


def plan_slots(count: int) -> list[tuple[Direction, QuestionFormat]]:
    """문제 수가 count 일 때 문제마다의 (유형, 형식). 영역 순서대로 돌려준다.

    영역을 돌아가며 한 칸씩 채운다. 그래서 단어가 모자라 25문제보다 적게 내도
    한 영역만 나오지 않고, 25문제면 RANDOM_EXAM_PLAN 의 수와 꼭 같다.
    """
    remaining = [plan_count for _, _, plan_count in RANDOM_EXAM_PLAN]
    taken = [0] * len(RANDOM_EXAM_PLAN)
    for _ in range(min(count, RANDOM_EXAM_SIZE)):
        # 계획 대비 가장 덜 채운 영역부터 (같으면 앞 영역)
        section = min(
            (i for i, left in enumerate(remaining) if left),
            key=lambda i: taken[i] / RANDOM_EXAM_PLAN[i][2],
        )
        taken[section] += 1
        remaining[section] -= 1
    return [
        (direction, question_format)
        for (direction, question_format, _), times in zip(RANDOM_EXAM_PLAN, taken)
        for _ in range(times)
    ]


def build_mixed_exam(targets: Sequence[Word], wordbook: Sequence[Word], rng: random.Random) -> Exam:
    """실력 시험. targets(가중 출제로 고른 단어)에 RANDOM_EXAM_PLAN 의 유형·형식을 나눠 준다.

    문장 빈칸 자리는 예문에서 빈칸을 만들 수 있는 단어에게 먼저 준다.
    그런 단어가 모자라면 남는 문장 빈칸 자리는 영→한 4지선다로 바꾼다.
    """
    if not targets:
        raise ValueError("출제할 단어가 없습니다")
    pools = _Pools(wordbook)
    slots = plan_slots(len(targets))
    words = rng.sample(list(targets), len(targets))
    with_sentence = [word for word in words if make_blank(word.example, word.word) is not None]
    sentence_slots = sum(direction is Direction.SENTENCE for direction, _ in slots)
    sentence_words = with_sentence[:sentence_slots]
    picked = {id(word) for word in sentence_words}
    other_words = iter([word for word in words if id(word) not in picked])
    sentence_iter = iter(sentence_words)

    questions = []
    for direction, question_format in slots:
        if direction is Direction.SENTENCE:
            target = next(sentence_iter, None)
            if target is None:  # 예문이 있는 단어가 모자라다
                questions.append(_make_question(next(other_words), Direction.EN_KO, QuestionFormat.CHOICE, pools, rng))
                continue
        else:
            target = next(other_words)
        questions.append(_make_question(target, direction, question_format, pools, rng))
    return Exam(tuple(questions))


# ── 가중 출제 (VOCA-FR-022) ─────────────────────────────────
def word_weight(stat: WordStat | None) -> float:
    """출제 가중치. 시험 본 적 없는 단어·오래된 단어·자주 틀린 단어일수록 크다 (ADR-27).

    1 + 3·(본 적 없음) + min(지난 날, 30)/10 + 2·min(누적 오답, 5)
    """
    stat = stat or WordStat()
    weight = 1.0
    if stat.test_count == 0:
        weight += 3.0
    elif stat.days_since_test is not None:
        weight += min(stat.days_since_test, 30.0) / 10.0
    weight += 2.0 * min(stat.wrong_count, 5)
    return weight


def pick_weighted(
    words: Sequence[Word], stats: Mapping[int, WordStat], count: int, rng: random.Random
) -> list[Word]:
    """가중치에 비례해 겹치지 않게 count 개를 뽑는다.

    Efraimidis–Spirakis 방법: 단어마다 u^(1/가중치) (u 는 0~1 난수)를 열쇠로 매겨 큰 순으로 고른다.
    가중치가 큰 단어일수록 열쇠가 1 에 가까워져 뽑힐 가능성이 커지지만, 작은 단어도 뽑힐 수 있다.
    """
    if count < 1:
        raise ValueError("문제 수는 1 이상이어야 합니다")
    keys = [rng.random() ** (1.0 / word_weight(stats.get(word.id))) for word in words]
    order = sorted(range(len(words)), key=lambda i: keys[i], reverse=True)
    return [words[i] for i in order[: min(count, len(words))]]


# ── 채점 ───────────────────────────────────────────────────
_POS_TAG = re.compile(r"\[[^\]]*\]")       # [명] [동] 같은 품사 표시
_PARENTHESES = re.compile(r"\([^)]*\)")    # (잡지의) 같은 덧붙임
_SEPARATORS = re.compile(r"[;,/·]")
_IGNORED = re.compile(r"[\s()~.\-]")


def _squash(text: str) -> str:
    """비교용으로 띄어쓰기·괄호·물결표를 지우고 소문자로."""
    return _IGNORED.sub("", text).casefold()


def meaning_parts(meaning: str) -> set[str]:
    """뜻 칸을 정답으로 받을 조각들로 나눈다.

    "[명] 문제, 쟁점; (잡지의) 호 [동] 발행하다" → {문제, 쟁점, 잡지의호, 호, 발행하다}
    """
    parts = set()
    for piece in _SEPARATORS.split(_POS_TAG.sub(";", meaning)):
        for variant in (piece, _PARENTHESES.sub("", piece)):
            key = _squash(variant)
            if key:
                parts.add(key)
    return parts


def is_short_answer_correct(question: Question, given: str) -> bool:
    """단답형 채점 (ADR-27).

    - 한→영: 대소문자·앞뒤 공백을 무시하고 영단어와 같으면 정답
    - 문장 빈칸: 예문에 쓰인 꼴(applied)이나 단어장의 꼴(apply) 둘 다 정답 (ADR-35)
    - 영→한: 뜻 조각 중 하나와 같거나 뜻 칸 전체와 같으면 정답 (띄어쓰기·괄호 무시)
    """
    if not given.strip():
        return False
    typed = " ".join(given.split()).casefold()
    if question.direction is Direction.KO_EN:
        return typed == question.answer.casefold()
    if question.direction is Direction.SENTENCE:
        return typed in {question.answer.casefold(), question.target.word.casefold()}
    key = _squash(given)
    return key in meaning_parts(question.answer) or key == _squash(question.answer)


def grade_exam(exam: Exam, answers: Sequence[Answer]) -> ExamResult:
    """채점한다. 답하지 않은 문제가 있으면 채점하지 않는다 (FR-15, FR-16, VOCA-FR-025).

    학습 기록은 바꾸지 않는다. 반영은 부른 쪽(AppSession)이 한다.
    """
    if len(answers) != len(exam.questions):
        raise ValueError("답의 수가 문제 수와 다릅니다")
    items = []
    for number, (question, answer) in enumerate(zip(exam.questions, answers), start=1):
        if question.format is QuestionFormat.SHORT:
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError(f"{number}번 문제에 답하지 않았습니다")
            given = answer.strip()
            correct = is_short_answer_correct(question, given)
        else:
            if not isinstance(answer, int) or not 0 <= answer < len(question.choices):
                raise ValueError(f"{number}번 문제에 답하지 않았습니다")
            given = question.choices[answer]
            correct = answer == question.answer_index
        items.append(ItemResult(question, given, correct))
    return ExamResult(tuple(items))

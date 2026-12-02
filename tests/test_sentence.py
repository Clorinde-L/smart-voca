#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - smart-voca - 예문 빈칸 문제 테스트: 빈칸 찾기, 출제·채점, 입력 검사, CSV·DB (ADR-35)
# 파일 위치: tests/test_sentence.py
from __future__ import annotations

import random
import sqlite3
from contextlib import closing

import pytest
from conftest import write_csv

from smartvoca.core.exam import build_exam, grade_exam, is_short_answer_correct, resolve_direction
from smartvoca.core.models import SELECTABLE_FORMATS, Direction, QuestionFormat, Word, WordEntry
from smartvoca.core.sentence import BLANK, find_blank, make_blank
from smartvoca.core.validation import check_word_input
from smartvoca.storage import db, repository
from smartvoca.storage.wordbook_csv import parse_wordbook_text, wordbook_csv_text

NOW = "2026-12-02T09:00:00"


# ── 빈칸 찾기 ───────────────────────────────────────────────
@pytest.mark.parametrize(
    ("sentence", "word", "blanked", "filled"),
    [
        ("The firm will relocate next year.", "relocate", f"The firm will {BLANK} next year.", "relocate"),
        ("We applied for the permit.", "apply", f"We {BLANK} for the permit.", "applied"),
        ("They are relocating the office.", "relocate", f"They are {BLANK} the office.", "relocating"),
        ("Sales stopped in May.", "stop", f"Sales {BLANK} in May.", "stopped"),
        # 문장 첫머리의 대문자는 단어장 꼴로 돌린다 (보기에서 정답만 대문자면 티가 난다)
        ("Executive staff met today.", "executive", f"{BLANK} staff met today.", "executive"),
        ("Please carry out the plan.", "carry out", f"Please {BLANK} the plan.", "carry out"),
    ],
)
def test_예문에서_영단어_자리를_빈칸으로_바꾼다(sentence, word, blanked, filled):
    assert make_blank(sentence, word) == (blanked, filled)


def test_그대로_쓴_곳을_바뀐_꼴보다_먼저_찾는다():
    # "uses" 보다 뒤에 있는 "use" 를 고른다
    assert find_blank("He uses it, so use it too.", "use") == (15, 18)


def test_다른_낱말_속은_빈칸으로_보지_않는다():
    assert find_blank("The cargo arrived.", "car") is None
    assert make_blank("", "agenda") is None


# ── 출제 ───────────────────────────────────────────────────
def sentence_words(count: int = 12) -> list[Word]:
    """품사가 둘(동·명)로 나뉜 단어. 홀수 번째에만 예문이 있다."""
    words = []
    for i in range(count):
        pos = "동" if i % 2 == 0 else "명"
        example = f"Our team will w{i} the plan soon." if i % 2 == 1 or i < 4 else ""
        words.append(Word(i, f"w{i}", f"[{pos}] 뜻{i}", i + 1, example, f"해석{i}" if example else ""))
    return words


@pytest.mark.parametrize("question_format", SELECTABLE_FORMATS)
def test_문장_빈칸은_예문을_빈칸으로_내고_영단어를_답으로_한다(question_format):
    words = sentence_words()
    targets = [w for w in words if w.example]
    exam = build_exam(targets, words, random.Random(5), Direction.SENTENCE, question_format)
    for q in exam.questions:
        assert q.direction is Direction.SENTENCE
        assert BLANK in q.prompt and q.target.word not in q.prompt
        assert q.answer == q.target.word
        if question_format is QuestionFormat.CHOICE:
            assert len(set(q.choices)) == 4 and q.choices[q.answer_index] == q.answer
        if question_format is QuestionFormat.OX:
            assert q.shown == q.answer if q.answer_index == 0 else q.shown != q.answer


def test_빈칸_보기는_품사가_같은_단어에서_고른다():
    words = sentence_words(30)
    target = words[1]  # [명]
    exam = build_exam([target], words, random.Random(2), Direction.SENTENCE, QuestionFormat.CHOICE)
    nouns = {w.word for w in words if w.meaning.startswith("[명]")}
    assert set(exam.questions[0].choices) <= nouns


def test_예문이_없으면_영한으로_낸다():
    words = sentence_words()
    no_example = words[4]
    assert not no_example.example
    assert resolve_direction(Direction.SENTENCE, random.Random(1), no_example) is Direction.EN_KO
    exam = build_exam([no_example], words, random.Random(1), Direction.SENTENCE, QuestionFormat.CHOICE)
    assert exam.questions[0].direction is Direction.EN_KO


def test_섞기는_예문이_있는_단어에서만_문장_빈칸을_고른다():
    words = sentence_words()
    rng = random.Random(7)
    with_example = {resolve_direction(Direction.MIX, rng, words[1]) for _ in range(60)}
    without = {resolve_direction(Direction.MIX, rng, words[4]) for _ in range(60)}
    assert with_example == {Direction.EN_KO, Direction.KO_EN, Direction.SENTENCE}
    assert without == {Direction.EN_KO, Direction.KO_EN}


def test_문장_빈칸_단답형은_바뀐_꼴과_기본형_모두_정답이다():
    word = Word(0, "apply", "[동] 지원하다", 1, "She applied for the job.", "그녀는 그 일자리에 지원했다.")
    words = [word, *sentence_words()]
    question = build_exam([word], words, random.Random(1), Direction.SENTENCE, QuestionFormat.SHORT).questions[0]
    assert question.answer == "applied"
    assert is_short_answer_correct(question, " Applied ")
    assert is_short_answer_correct(question, "apply")
    assert not is_short_answer_correct(question, "applies")
    result = grade_exam(build_exam([word], words, random.Random(1), Direction.SENTENCE, QuestionFormat.SHORT), ["apply"])
    assert result.correct_count == 1


# ── 입력 검사 ───────────────────────────────────────────────
def test_예문은_선택이고_적으면_영단어가_들어_있어야_한다():
    assert check_word_input("agenda", "[명] 안건") == []
    assert check_word_input("agenda", "[명] 안건", "Review the agenda.", "안건을 검토하라.") == []
    assert check_word_input("apply", "[동] 지원하다", "She applied twice.") == []
    assert "들어 있어야" in check_word_input("agenda", "[명] 안건", "Review the memo.")[0]
    assert "해석만" in check_word_input("agenda", "[명] 안건", "", "안건")[0]
    assert "300자" in check_word_input("agenda", "[명] 안건", "agenda " * 60)[0]


# ── CSV ────────────────────────────────────────────────────
def test_CSV_는_예문_열을_받고_예전_두_열도_받는다():
    text = "word,meaning,example,example_ko\nagenda,안건,Review the agenda.,안건을 검토하라.\nmemo,메모,,\n"
    parsed, issues = parse_wordbook_text(text)
    assert issues == []
    assert parsed.entries == (WordEntry("agenda", "안건", "Review the agenda.", "안건을 검토하라."), WordEntry("memo", "메모"))
    parsed, issues = parse_wordbook_text("영단어,뜻,예문\nagenda,안건,The agenda is long.\n")
    assert issues == [] and parsed.entries[0].example == "The agenda is long."


def test_CSV_예문에_영단어가_없으면_그_줄을_알린다():
    parsed, issues = parse_wordbook_text("word,meaning,example,example_ko\nagenda,안건,Read the memo.,메모\n")
    assert parsed is None and issues[0].rule == "V-07" and issues[0].line_no == 2


def test_예문이_있으면_네_열로_내보내고_다시_읽으면_같다():
    words = [Word(0, "agenda", "안건", 1, "Review the agenda.", "안건을 검토하라."), Word(1, "memo", "메모", 2)]
    text = wordbook_csv_text(words)
    assert text.startswith("word,meaning,example,example_ko\r\n")
    parsed, issues = parse_wordbook_text(text)
    assert issues == [] and parsed.entries == tuple(WordEntry(w.word, w.meaning, w.example, w.example_ko) for w in words)


# ── DB ─────────────────────────────────────────────────────
def test_예전_DB_에는_예문_열을_붙이고_기본_단어장_예문을_채운다(tmp_path):
    """서버의 /data/voca.db 는 재배포해도 남는다. 예문 열이 없는 DB 를 켜면 열을 붙이고 예문을 채운다."""
    path = tmp_path / "voca.db"
    with closing(sqlite3.connect(path)) as conn:  # 예문 열이 없던 때(SCHEMA_VERSION 2)의 word 테이블
        conn.executescript(
            "CREATE TABLE word (id INTEGER PRIMARY KEY, word TEXT NOT NULL UNIQUE COLLATE NOCASE, meaning TEXT NOT NULL,"
            " created_at TEXT NOT NULL, updated_at TEXT NOT NULL);"
            f"INSERT INTO word (word, meaning, created_at, updated_at) VALUES ('Agenda', '고친 뜻', '{NOW}', '{NOW}');"
            f"INSERT INTO word (word, meaning, created_at, updated_at) VALUES ('mine', '내 단어', '{NOW}', '{NOW}');"
            "PRAGMA user_version = 2;"
        )
    csv_path = write_csv(tmp_path / "d.csv", ["word,meaning,example,example_ko", "agenda,안건,Review the agenda.,안건을 검토하라."])
    assert db.init_db(path, csv_path, NOW) == 0  # 기본 단어는 다시 넣지 않는다
    with db.transaction(path) as conn:
        words = {w.word: w for w in repository.list_words(conn)}
    assert words["Agenda"].example == "Review the agenda." and words["Agenda"].meaning == "고친 뜻"
    assert words["mine"].example == ""

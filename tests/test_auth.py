#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - smart-voca - 계정 테스트: 비밀번호 해시, 가입 입력 검사, 가입·로그인, 계정별 기록, 예전 DB 이전 (VOCA-FR-041 ~ 043, 062)
# 파일 위치: tests/test_auth.py
from __future__ import annotations

import random
import sqlite3
from contextlib import closing

import pytest
from conftest import small_csv

from smartvoca.core import auth
from smartvoca.core.models import DEFAULT_USER_ID, Settings
from smartvoca.session import AccountInputError, AppSession
from smartvoca.storage import db

NOW = "2026-12-02T09:00:00"


def user_rows(path) -> list[sqlite3.Row]:
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute("SELECT id, name, password_hash FROM app_user ORDER BY id").fetchall()


# ── 비밀번호 해시 (VOCA-FR-042) ─────────────────────────────
def test_비밀번호는_평문이_아닌_소금친_해시로_만든다():
    first, second = auth.hash_password("secret123"), auth.hash_password("secret123")
    assert "secret123" not in first
    assert first != second  # 계정마다 소금이 달라 같은 비밀번호라도 해시가 다르다
    algorithm, iterations, salt, digest = first.split("$")
    assert algorithm == "pbkdf2_sha256" and int(iterations) == auth.PBKDF2_ITERATIONS
    assert len(bytes.fromhex(salt)) == auth.SALT_BYTES and len(bytes.fromhex(digest)) == 32


def test_해시로_비밀번호를_확인한다():
    stored = auth.hash_password("secret123")
    assert auth.verify_password("secret123", stored)
    assert not auth.verify_password("secret124", stored)
    assert not auth.verify_password("", stored)


@pytest.mark.parametrize("stored", [None, "", "plain-text", "md5$1$00$00", "pbkdf2_sha256$x$00$00"])
def test_해시가_없거나_형식이_틀리면_로그인할_수_없다(stored):
    assert not auth.verify_password("anything", stored)


def test_반복_횟수를_바꿔도_예전_해시를_확인한다(monkeypatch):
    old = auth.hash_password("secret123")
    monkeypatch.setattr(auth, "PBKDF2_ITERATIONS", 2_000)
    assert auth.verify_password("secret123", old)


@pytest.mark.parametrize(
    ("name", "password", "confirm", "expected"),
    [
        ("kim_01", "abcd1234", "abcd1234", []),
        ("", "abcd1234", "abcd1234", ["아이디를 입력"]),
        ("ab", "abcd1234", "abcd1234", ["아이디는"]),
        ("1kim", "abcd1234", "abcd1234", ["아이디는"]),
        ("kim-01", "abcd1234", "abcd1234", ["아이디는"]),
        ("a" * 21, "abcd1234", "abcd1234", ["아이디는"]),
        ("kim", "", "", ["비밀번호를 입력"]),
        ("kim", "short", "short", ["비밀번호는 8~64자"]),
        ("kim", "x" * 65, "x" * 65, ["비밀번호는 8~64자"]),
        ("kim", "abcd1234", "abcd1235", ["비밀번호 확인"]),
    ],
)
def test_가입_입력_검사(name, password, confirm, expected):
    problems = auth.check_signup_input(name, password, confirm)
    assert len(problems) == len(expected)
    for problem, start in zip(problems, expected):
        assert start in problem


# ── 가입·로그인 (VOCA-FR-041) ───────────────────────────────
@pytest.fixture
def accounts(tmp_path, clock) -> AppSession:
    return AppSession.open(tmp_path / "voca.db", small_csv(tmp_path / "s.csv", 45), random.Random(1), clock)


def test_처음_켜면_시연용_test_계정이_생긴다(accounts):
    user = accounts.login(db.TEST_USER_NAME, db.TEST_USER_PASSWORD)
    assert user is not None and user.name == "test" and user.id != DEFAULT_USER_ID
    rows = user_rows(accounts.db_path)
    assert [row["name"] for row in rows] == ["guest", "test"]
    assert db.TEST_USER_PASSWORD not in rows[1]["password_hash"]


def test_다시_켜도_test_계정을_또_만들지_않는다(accounts, tmp_path):
    AppSession.open(accounts.db_path, None)
    assert [row["name"] for row in user_rows(accounts.db_path)] == ["guest", "test"]


def test_예전_기록의_guest_는_비밀번호가_없어_로그인할_수_없다(accounts):
    assert user_rows(accounts.db_path)[0]["password_hash"] is None
    assert accounts.login("guest", "") is None
    assert accounts.login("guest", "anything1") is None


def test_가입하면_해시만_저장하고_그_비밀번호로_로그인한다(accounts):
    user = accounts.register("  Kim_01 ", "abcd1234", "abcd1234")
    assert user.name == "kim_01"  # 앞뒤 공백을 지우고 소문자로
    stored = next(row for row in user_rows(accounts.db_path) if row["name"] == "kim_01")
    assert stored["password_hash"].startswith("pbkdf2_sha256$") and "abcd1234" not in stored["password_hash"]
    assert accounts.login("KIM_01", "abcd1234") == user
    assert accounts.login("kim_01", "abcd12345") is None
    assert accounts.login("nobody", "abcd1234") is None
    assert accounts.find_user(user.id) == user
    assert accounts.find_user(9999) is None


def test_같은_아이디로는_가입할_수_없다(accounts):
    accounts.register("kim", "abcd1234", "abcd1234")
    with pytest.raises(AccountInputError) as error:
        accounts.register("KIM", "zzzz9999", "zzzz9999")
    assert "이미 사용 중" in error.value.problems[0]


def test_입력이_틀리면_가입하지_않는다(accounts):
    with pytest.raises(AccountInputError):
        accounts.register("kim", "abcd1234", "different")
    assert [row["name"] for row in user_rows(accounts.db_path)] == ["guest", "test"]


# ── 계정별 기록·설정 (VOCA-FR-043, 062) ─────────────────────
def test_암기_기록과_오답_통계는_계정마다_따로다(accounts):
    kim = accounts.for_user(accounts.register("kim", "abcd1234", "abcd1234").id)
    lee = accounts.for_user(accounts.register("lee", "abcd1234", "abcd1234").id)
    kim.complete_memorize(1, kim.day_cards(1))
    assert kim.summary().memorized_words == 20
    assert lee.summary().memorized_words == 0
    assert lee.summary().current_day == 1
    assert kim.stats().summary.memorized_words == 20 and lee.stats().exam_count == 0


def test_설정은_계정마다_따로_저장된다(accounts):
    kim = accounts.for_user(accounts.register("kim", "abcd1234", "abcd1234").id)
    lee = accounts.for_user(accounts.register("lee", "abcd1234", "abcd1234").id)
    kim.save_settings(Settings(day_size=10))
    assert kim.settings().day_size == 10
    assert lee.settings() == Settings()
    assert len(kim.days()) == 5 and len(lee.days()) == 3  # 45 단어: 10개씩 5일차 / 20개씩 3일차


def test_단어장은_모든_계정이_함께_쓴다(accounts):
    kim = accounts.for_user(accounts.register("kim", "abcd1234", "abcd1234").id)
    lee = accounts.for_user(accounts.register("lee", "abcd1234", "abcd1234").id)
    kim.add_word("zebra", "얼룩말")
    assert any(word.word == "zebra" for word in lee.words())


# ── 예전 DB 이전 ────────────────────────────────────────────
OLD_APP_USER = "CREATE TABLE app_user (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)"


def test_비밀번호_열이_없던_예전_DB_도_기록을_지키며_이어_쓴다(tmp_path):
    """서버의 /data/voca.db 는 재배포해도 남는다. 로그인 이전 버전으로 만든 DB 에 열을 붙인다."""
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(OLD_APP_USER + ";" + db.SCHEMA)  # app_user 는 예전 모양으로 먼저 만들어 둔다
        conn.execute("INSERT INTO app_user (id, name, created_at) VALUES (1, 'guest', ?)", (NOW,))
        conn.execute(
            "INSERT INTO study_log (user_id, word, day_no, kind, studied_at) VALUES (1, 'old', 1, 'new', ?)", (NOW,)
        )
        conn.execute("PRAGMA user_version = 1")
        conn.commit()

    assert db.init_db(path, small_csv(tmp_path / "s.csv", 5), NOW) == 0  # 처음이 아니므로 단어장은 넣지 않는다
    rows = user_rows(path)
    assert [row["name"] for row in rows] == ["guest", "test"]
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM study_log WHERE user_id = 1").fetchone()[0] == 1
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert AppSession(path).login("test", db.TEST_USER_PASSWORD) is not None

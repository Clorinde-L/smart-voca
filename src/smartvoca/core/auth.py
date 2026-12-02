#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - smart-voca - 계정: 비밀번호 해시 만들기·확인, 아이디·비밀번호 입력 검사 (VOCA-FR-041, 042, ADR-33)
# 파일 위치: src/smartvoca/core/auth.py
"""비밀번호는 평문으로 두지 않고 PBKDF2-SHA256 해시로 저장한다 (VOCA-FR-042).

표준 라이브러리(hashlib)만 쓴다. core 는 Flask·werkzeug 를 모른다는 계층 규칙(NFR-03)을 지키기 위함이다.

저장 형식: "pbkdf2_sha256$반복횟수$소금(hex)$해시(hex)".
- 소금(salt): 계정마다 무작위 16바이트. 같은 비밀번호라도 해시가 달라져, 미리 계산해 둔 표로 거꾸로 찾을 수 없다.
- 반복 횟수를 문자열에 함께 적는 이유: 나중에 횟수를 늘려도 예전에 만든 해시를 그대로 확인할 수 있다.
  테스트는 PBKDF2_ITERATIONS 를 작게 바꿔 빨리 돈다(tests/conftest.py).
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets

HASH_ALGORITHM = "pbkdf2_sha256"
PBKDF2_ITERATIONS = 600_000   # OWASP 권장(2023) PBKDF2-HMAC-SHA256 반복 횟수
SALT_BYTES = 16

USER_NAME_PATTERN = re.compile(r"[a-z][a-z0-9_]{2,19}")   # 영문 소문자로 시작, 3~20자
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 64


def hash_password(password: str, iterations: int | None = None) -> str:
    iterations = iterations or PBKDF2_ITERATIONS
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"{HASH_ALGORITHM}${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    """비밀번호가 저장된 해시와 맞는가. 해시가 없거나(로그인할 수 없는 계정) 형식이 틀리면 False."""
    try:
        algorithm, iterations, salt_hex, digest_hex = (stored or "").split("$")
        if algorithm != HASH_ALGORITHM:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
    except ValueError:
        return False
    # compare_digest: 앞 글자부터 비교하다 멈추는 == 와 달리 걸리는 시간이 같아, 시간 차로 해시를 알아낼 수 없다
    return hmac.compare_digest(digest.hex(), digest_hex)


def normalize_user_name(name: str) -> str:
    """아이디는 앞뒤 공백을 지우고 소문자로 다룬다. 'Test' 와 'test' 를 같은 계정으로 보기 위함이다."""
    return name.strip().lower()


def check_signup_input(name: str, password: str, password_confirm: str) -> list[str]:
    """회원 가입 입력의 문제 목록. 비어 있으면 통과다 (아이디 중복 검사는 DB 가 한다).

    name 은 normalize_user_name 을 거친 값을 준다.
    """
    problems = []
    if not name:
        problems.append("아이디를 입력해 주세요.")
    elif not USER_NAME_PATTERN.fullmatch(name):
        problems.append("아이디는 영문 소문자로 시작하는 3~20자의 영문 소문자·숫자·밑줄(_)로 입력해 주세요.")
    if not password:
        problems.append("비밀번호를 입력해 주세요.")
    elif not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        problems.append(f"비밀번호는 {PASSWORD_MIN_LENGTH}~{PASSWORD_MAX_LENGTH}자로 입력해 주세요.")
    elif password != password_confirm:
        problems.append("비밀번호 확인이 비밀번호와 다릅니다.")
    return problems

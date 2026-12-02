#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - smart-voca - 로그인 화면 흐름 테스트: 로그인 필수, 가입, 로그인 실패, 로그아웃, 계정별 기록 (VOCA-FR-041, 043)
# 파일 위치: tests/test_web_auth.py
from __future__ import annotations

import random
import re

import pytest
from conftest import Clock, small_csv

from smartvoca.session import AppSession
from smartvoca.storage.db import TEST_USER_NAME, TEST_USER_PASSWORD
from smartvoca.web.app import create_app
from smartvoca.web.common import EXTENSION_KEY, STATE_COOKIE_KEY, USER_COOKIE_KEY


@pytest.fixture
def app(tmp_path):
    session = AppSession.open(tmp_path / "voca.db", small_csv(tmp_path / "s.csv", 45), random.Random(1), Clock())
    flask_app = create_app(session, secret_key="test")
    flask_app.testing = True
    return flask_app


@pytest.fixture
def browser(app):
    return app.test_client()


def html(response) -> str:
    return response.get_data(as_text=True)


def visible_text(response) -> str:
    """태그를 걷어 낸 화면 글자 (공백은 하나로)."""
    return " ".join(re.sub(r"<[^>]+>", " ", html(response)).split())


def login(browser, name=TEST_USER_NAME, password=TEST_USER_PASSWORD):
    return browser.post("/login", data={"name": name, "password": password})


def signup(browser, name, password="abcd1234", confirm=None):
    return browser.post(
        "/signup", data={"name": name, "password": password, "password_confirm": confirm or password}
    )


def cookie_of(browser) -> dict:
    with browser.session_transaction() as cookie:
        return dict(cookie)


# ── 로그인 필수 ─────────────────────────────────────────────
@pytest.mark.parametrize("path", ["/", "/days", "/stats", "/settings", "/wordbook", "/wrong"])
def test_로그인하지_않으면_로그인_화면으로_보낸다(browser, path):
    response = browser.get(path)
    assert response.status_code == 302 and response.headers["Location"] == "/login"


def test_로그인하지_않으면_기록을_바꾸는_요청도_막는다(browser):
    assert browser.post("/study/today").headers["Location"] == "/login"
    assert browser.post("/settings", data={"day_size": "10"}).headers["Location"] == "/login"


def test_로그인_화면에는_메뉴가_없고_CSS_는_받을_수_있다(browser):
    page = html(browser.get("/login"))
    assert 'data-testid="login-form"' in page and 'data-testid="nav-home"' not in page
    assert 'data-testid="logout"' not in page
    assert browser.get("/static/style.css").status_code == 200


def test_없는_주소는_로그인과_상관없이_404(browser):
    assert browser.get("/no-such-page").status_code == 404


# ── 로그인·로그아웃 ─────────────────────────────────────────
def test_test_계정으로_로그인하면_홈과_아이디가_보인다(browser):
    response = login(browser)
    assert response.status_code == 302 and response.headers["Location"] == "/"
    page = html(browser.get("/"))
    assert 'data-testid="nav-home"' in page
    assert 'data-testid="user-name">test<' in page
    assert "test님, 반갑습니다." in page


def test_비밀번호가_틀리면_어느_쪽이_틀렸는지_알리지_않는다(browser):
    for name, password in ((TEST_USER_NAME, "wrong-pass"), ("nobody", TEST_USER_PASSWORD)):
        response = login(browser, name, password)
        assert response.status_code == 401
        page = html(response)
        assert "아이디 또는 비밀번호가 맞지 않습니다." in page
        assert f'value="{name}"' in page  # 아이디는 칸에 남기고
        assert password not in page        # 비밀번호는 남기지 않는다
    assert browser.get("/").headers["Location"] == "/login"


def test_로그인한_뒤_로그인_화면에_가면_홈으로(browser):
    login(browser)
    assert browser.get("/login").headers["Location"] == "/"
    assert browser.get("/signup").headers["Location"] == "/"


def test_로그아웃하면_다시_로그인해야_한다(browser):
    login(browser)
    response = browser.post("/logout")
    assert response.headers["Location"] == "/login"
    assert "로그아웃했습니다." in html(browser.get("/login"))
    assert browser.get("/").headers["Location"] == "/login"


def test_로그아웃은_GET_으로_받지_않는다(browser):
    login(browser)
    assert browser.get("/logout").status_code == 405
    assert browser.get("/").status_code == 200


def test_로그인하면_화면_상태_ID_를_새로_받는다(browser):
    """로그인 전에 받은(누가 심어 둔) 상태 ID 를 로그인 뒤에 이어 쓰지 않는다 (세션 고정 방지)."""
    with browser.session_transaction() as cookie:
        cookie[STATE_COOKIE_KEY] = "planted-id"
    login(browser)
    assert cookie_of(browser).get(STATE_COOKIE_KEY) != "planted-id"


def test_쿠키의_계정이_DB_에_없으면_로그아웃된다(browser):
    with browser.session_transaction() as cookie:
        cookie[USER_COOKIE_KEY] = 9999
    assert browser.get("/").headers["Location"] == "/login"
    assert USER_COOKIE_KEY not in cookie_of(browser)


def test_다른_사이트에서_보낸_로그인_요청은_거절한다(browser):
    headers = {"Origin": "http://evil.example"}
    assert browser.post("/login", data={"name": "test", "password": TEST_USER_PASSWORD}, headers=headers).status_code == 403


# ── 회원 가입 ───────────────────────────────────────────────
def test_가입하면_바로_로그인되어_1일차부터_시작한다(browser):
    response = signup(browser, "kim_01")
    assert response.status_code == 302 and response.headers["Location"] == "/"
    page = html(browser.get("/"))
    assert 'data-testid="user-name">kim_01<' in page
    assert "가입을 환영합니다" in page
    assert 'data-testid="today">1일차<' in page


def test_가입_입력이_틀리면_이유를_보여_주고_아이디를_남긴다(browser):
    response = signup(browser, "kim_01", "abcd1234", "abcd9999")
    assert response.status_code == 400
    page = html(response)
    assert "비밀번호 확인이 비밀번호와 다릅니다." in page and 'value="kim_01"' in page
    assert browser.get("/").headers["Location"] == "/login"


def test_이미_있는_아이디로는_가입할_수_없다(browser):
    response = signup(browser, "test")
    assert response.status_code == 400
    assert "이미 사용 중인 아이디" in html(response)


# ── 계정별 기록 (VOCA-FR-043) ───────────────────────────────
def test_한_계정의_학습_기록이_다른_계정에_보이지_않는다(app):
    kim, lee = app.test_client(), app.test_client()
    signup(kim, "kim")
    signup(lee, "lee")
    kim.post("/study/today")
    states = app.extensions[EXTENSION_KEY].states
    study = states.get(cookie_of(kim)[STATE_COOKIE_KEY]).cards
    while study.deck.can_next:  # 1일차 카드 20장을 끝까지 넘기면 암기 기록이 남는다
        kim.post("/cards/next")
    assert "외운 단어 → 20 / 45" in visible_text(kim.get("/"))
    assert "외운 단어 → 0 / 45" in visible_text(lee.get("/"))
    # 다시 로그인해도 각자의 기록이 이어진다
    kim.post("/logout")
    login(kim, "kim", "abcd1234")
    assert "외운 단어 → 20 / 45" in visible_text(kim.get("/"))

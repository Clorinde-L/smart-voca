#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - smart-voca - S-12 로그인, S-13 회원 가입, 로그아웃 (VOCA-FR-041, ADR-33)
# 파일 위치: src/smartvoca/web/routes_auth.py
"""계정 화면. 아이디·비밀번호 확인과 해시 저장은 AppSession(→ core/auth.py)이 하고, 여기서는 쿠키만 다룬다.

로그인에 실패하면 "아이디 또는 비밀번호가 틀렸다"고만 알린다. 어느 쪽이 틀렸는지 알려 주면
없는 아이디를 하나씩 넣어 보며 가입한 아이디를 알아낼 수 있기 때문이다.
"""
from __future__ import annotations

from flask import flash, redirect, render_template, request, url_for

from ..session import AccountInputError
from .common import base_session, bp, current_user, log_in, log_out


@bp.get("/login")
def login():
    if current_user() is not None:
        return redirect(url_for("main.home"))
    return render_template("login.html", name="")


@bp.post("/login")
def login_submit():
    name = request.form.get("name", "")
    user = base_session().login(name, request.form.get("password", ""))
    if user is None:
        flash("아이디 또는 비밀번호가 맞지 않습니다.", "error")
        # 실패하면 다시 그린다(리다이렉트하지 않음): 입력한 아이디를 칸에 남겨 두기 위함이다. 비밀번호는 비운다
        return render_template("login.html", name=name.strip()), 401
    log_in(user)
    flash(f"{user.name}님, 반갑습니다.", "info")
    return redirect(url_for("main.home"))


@bp.get("/signup")
def signup():
    if current_user() is not None:
        return redirect(url_for("main.home"))
    return render_template("signup.html", name="")


@bp.post("/signup")
def signup_submit():
    name = request.form.get("name", "")
    try:
        user = base_session().register(
            name, request.form.get("password", ""), request.form.get("password_confirm", "")
        )
    except AccountInputError as error:
        for problem in error.problems:
            flash(problem, "error")
        return render_template("signup.html", name=name.strip()), 400
    except Exception as error:  # noqa: BLE001  DB 를 쓰지 못함
        flash(f"가입하지 못했습니다. ({error})", "error")
        return render_template("signup.html", name=name.strip()), 500
    log_in(user)  # 가입하면 바로 로그인한 상태로
    flash(f"{user.name}님, 가입을 환영합니다. 1일차부터 시작해 보세요.", "info")
    return redirect(url_for("main.home"))


@bp.post("/logout")
def logout():
    # POST 로만 받는다: GET 이면 다른 사이트가 <img src=".../logout"> 만으로 로그아웃시킬 수 있다
    log_out()
    flash("로그아웃했습니다.", "info")
    return redirect(url_for("main.login"))

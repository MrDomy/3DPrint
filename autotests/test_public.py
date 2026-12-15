from pathlib import Path
from urllib.parse import urljoin

import allure
import pytest
from playwright.sync_api import expect

URL = (Path(__file__).resolve().parents[1] / "link.txt").read_text().strip()
pytestmark = [pytest.mark.ui, pytest.mark.public, allure.feature("Публичные формы")]


@pytest.fixture
def registration(page):
    page.goto(urljoin(URL, "/register"), timeout=90000)
    expect(page.get_by_text("Регистрация клиента")).to_be_visible(timeout=60000)
    return page.locator("form")


@allure.testcase("TC-002")
def test_consent(registration):
    form = registration
    form.locator("input").first.fill("Тест Тестов")
    form.locator("[type=email]").fill("qa@example.org")
    form.locator("[type=password]").fill("Example!2026")
    consent = form.get_by_role("checkbox")
    submit = form.get_by_role("button", name="Зарегистрироваться")
    expect(consent).not_to_be_checked()
    expect(submit).to_be_disabled()
    expect(form).to_contain_text("согласие на обработку персональных данных")
    consent.check()
    expect(submit).to_be_enabled()
    consent.uncheck()
    expect(submit).to_be_disabled()


@allure.testcase("TC-004")
def test_fields(registration):
    form = registration
    for field in [
        form.locator("input").first,
        form.locator("[type=email]"),
        form.locator("[type=password]"),
    ]:
        assert field.evaluate("e => e.validity.valueMissing")
    email = form.locator("[type=email]")
    email.fill("invalid")
    assert email.evaluate("e => e.validity.typeMismatch")
    password = form.locator("[type=password]")
    password.fill("short")
    assert password.evaluate("e => e.validity.tooShort")
    form.get_by_role("combobox").select_option("ORGANIZATION")
    expect(form.get_by_text("Название организации")).to_be_visible()
    form.get_by_role("combobox").select_option("INDIVIDUAL")
    expect(form.get_by_text("Название организации")).to_have_count(0)


@allure.testcase("TC-008")
def test_recovery_link(page):
    page.goto(urljoin(URL, "/login"), timeout=90000)
    page.get_by_role("link", name="Забыли пароль?").click(timeout=60000)
    expect(page.get_by_text("Восстановление пароля")).to_be_visible()
    expect(page.get_by_role("button", name="Отправить ссылку")).to_be_visible()


@allure.testcase("TC-010")
@pytest.mark.parametrize("route", ["/orders/new", "/manager", "/notifications"])
def test_guest(page, route):
    page.goto(urljoin(URL, route), timeout=90000)
    expect(page).to_have_url(urljoin(URL, "/login"), timeout=60000)
    expect(page.get_by_text("Вход в личный кабинет")).to_be_visible()

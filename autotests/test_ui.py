import json
import re
from pathlib import Path
from uuid import uuid4

import allure
import pytest
from playwright.sync_api import expect


@pytest.fixture
def registration(page):
    page.goto("/register", timeout=90000)
    expect(page.get_by_text("Регистрация клиента")).to_be_visible(timeout=60000)
    return page


def fill_registration(page, name, email, password):
    page.get_by_label("ФИО").fill(name)
    page.get_by_label("Электронная почта").fill(email)
    page.get_by_label("Пароль").fill(password)


@allure.testcase("TC-001")
@allure.title("Корректные данные для регистрации — {client_type}")
@pytest.mark.parametrize("client_type", ["Физическое лицо", "Юридическое лицо"])
def test_valid_registration_form(registration, client_type):
    page = registration
    fill_registration(page, "Иван Тестов", "ivan@example.org", "Print!42")
    page.get_by_label("Тип клиента").select_option(label=client_type)
    if client_type == "Юридическое лицо":
        page.get_by_label("Название организации").fill("Тестовая компания")

    page.get_by_role("checkbox").check()
    expect(page.get_by_role("button", name="Зарегистрироваться")).to_be_enabled()
    expect(page.locator("form:valid")).to_be_visible()


@allure.testcase("TC-002")
@allure.title("Без согласия регистрация заблокирована")
def test_consent(registration):
    page = registration
    fill_registration(page, "Иван Тестов", "ivan@example.org", "Print!42")
    consent = page.get_by_role("checkbox")
    submit = page.get_by_role("button", name="Зарегистрироваться")

    expect(consent).not_to_be_checked()
    expect(submit).to_be_disabled()
    consent.check()
    expect(submit).to_be_enabled()
    consent.uncheck()
    expect(submit).to_be_disabled()


@allure.testcase("TC-004")
@allure.title("Регистрация — {case}")
@pytest.mark.parametrize(
    "case, name, email, password, invalid_field",
    [
        ("Пустое ФИО", "", "ivan@example.org", "Print!42", "ФИО"),
        ("Пустая почта", "Иван", "", "Print!42", "Электронная почта"),
        ("Почта без @", "Иван", "ivan.example.org", "Print!42", "Электронная почта"),
        ("Почта без домена", "Иван", "ivan@", "Print!42", "Электронная почта"),
        ("Пустой пароль", "Иван", "ivan@example.org", "", "Пароль"),
        ("Пароль из 7 символов", "Иван", "ivan@example.org", "Print!4", "Пароль"),
    ],
)
def test_invalid_registration(registration, case, name, email, password, invalid_field):
    page = registration
    fill_registration(page, name, email, password)
    page.get_by_role("checkbox").check()
    page.get_by_role("button", name="Зарегистрироваться").click()

    field = page.get_by_label(invalid_field)
    expect(field).to_be_focused()
    assert field.evaluate("input => input.validationMessage") != ""


@allure.testcase("TC-004")
@allure.title("Название организации обязательно только для юридического лица")
def test_company_name(registration):
    page = registration
    fill_registration(page, "Иван Тестов", "ivan@example.org", "Print!42")
    page.get_by_role("checkbox").check()
    client_type = page.get_by_label("Тип клиента")
    company = page.get_by_label("Название организации")

    client_type.select_option(label="Юридическое лицо")
    page.get_by_role("button", name="Зарегистрироваться").click()
    expect(company).to_be_focused()
    expect(page.locator("form:invalid")).to_be_visible()

    client_type.select_option(label="Физическое лицо")
    expect(company).to_be_hidden()
    expect(page.locator("form:valid")).to_be_visible()


@allure.testcase("TC-005")
@allure.title("Форма входа — {case}")
@pytest.mark.parametrize(
    "case, email, password, valid",
    [
        ("Заполнены оба поля", "ivan@example.org", "Print!42", True),
        ("Пустая почта", "", "Print!42", False),
        ("Некорректная почта", "ivan", "Print!42", False),
        ("Пустой пароль", "ivan@example.org", "", False),
    ],
)
def test_login_form(page, case, email, password, valid):
    page.goto("/login", timeout=90000)
    page.get_by_label("Электронная почта").fill(email)
    page.get_by_label("Пароль").fill(password)
    if valid:
        expect(page.locator("form:valid")).to_be_visible()
    else:
        page.get_by_role("button", name="Войти").click()
        expect(page.locator("input:invalid")).to_be_focused()


@allure.testcase("TC-008")
@allure.title("Восстановление пароля — переходы и проверка почты")
def test_recovery(page, base_url):
    page.goto("/login", timeout=90000)
    page.get_by_role("link", name="Забыли пароль?").click()
    expect(page).to_have_url(base_url + "/forgot-password")

    email = page.get_by_label("Электронная почта")
    email.fill("invalid")
    page.get_by_role("button", name="Отправить ссылку").click()
    expect(page.locator("input:invalid")).to_be_focused()
    email.fill("ivan@example.org")
    expect(page.locator("form:valid")).to_be_visible()

    page.get_by_role("link", name="Вернуться ко входу").click()
    expect(page).to_have_url(base_url + "/login")


@allure.testcase("TC-010")
@allure.title("Гостя перенаправляют со страницы {route} на вход")
@pytest.mark.parametrize(
    "route", ["/orders/new", "/orders", "/manager", "/notifications"]
)
def test_guest(page, base_url, route):
    page.goto(route, timeout=90000)
    expect(page).to_have_url(base_url + "/login", timeout=60000)
    expect(page.get_by_text("Вход в личный кабинет")).to_be_visible()


# Все проверки аккаунта используют одного нового клиента за прогон.
@pytest.fixture(scope="module")
def account(browser, base_url):
    email = f"qa-{uuid4().hex}@example.org"
    password = "Print!" + uuid4().hex
    page = browser.new_page(base_url=base_url)
    try:
        page.goto("/register", timeout=90000)
        fill_registration(page, "Иван Тестов", email, password)
        page.get_by_role("checkbox").check()
        page.get_by_role("button", name="Зарегистрироваться").click()
        expect(page).to_have_url(base_url + "/orders", timeout=120000)
        expect(page.get_by_role("link", name="Мои заказы")).to_be_visible()
        cookies = page.context.cookies()
    except Exception:
        allure.attach(page.screenshot(), "Регистрация", allure.attachment_type.PNG)
        raise
    finally:
        page.close()
    return email, password, cookies


def login(page, base_url, account):
    email, password, _ = account
    page.goto("/login", timeout=90000)
    page.get_by_label("Электронная почта").fill(email)
    page.get_by_label("Пароль").fill(password)
    page.get_by_role("button", name="Войти").click()
    expect(page).to_have_url(base_url + "/orders", timeout=30000)


@pytest.mark.account
@allure.testcase("TC-001")
@allure.testcase("TC-005")
@allure.title("Вход нового клиента и выход из личного кабинета")
def test_login_logout(page, base_url, account):
    login(page, base_url, account)
    expect(page.get_by_text("Иван Тестов", exact=True)).to_be_visible()

    page.get_by_role("button", name="Выйти").click()
    expect(page).to_have_url(base_url + "/login", timeout=30000)


@pytest.mark.account
@allure.testcase("TC-003")
@allure.title("Повторная регистрация с занятым email")
def test_duplicate_email(registration, account):
    email, password, _ = account
    page = registration
    fill_registration(page, "Другой Клиент", email, password)
    page.get_by_role("checkbox").check()
    page.get_by_role("button", name="Зарегистрироваться").click()
    expect(page.get_by_role("alert")).to_contain_text(
        re.compile("уже|занят|существует", re.IGNORECASE), timeout=30000
    )


@pytest.mark.account
@allure.testcase("TC-006")
@allure.title("Вход с неверным паролем отклонён")
def test_wrong_password(page, base_url, account):
    email, password, _ = account
    page.goto("/login", timeout=90000)
    page.get_by_label("Электронная почта").fill(email)
    page.get_by_label("Пароль").fill(password + "wrong")
    page.get_by_role("button", name="Войти").click()
    expect(page.get_by_role("alert")).to_contain_text(
        re.compile("неверн|неправильн|парол", re.IGNORECASE), timeout=30000
    )
    expect(page).to_have_url(base_url + "/login")


FILES = Path(__file__).parent / "files"


@pytest.fixture
def new_order(page, account):
    # Продолжаем сессию регистрации в отдельном контексте каждого теста.
    _, _, cookies = account
    page.context.add_cookies(cookies)
    page.goto("/orders", timeout=90000)
    page.get_by_role("link", name="Новый заказ", exact=True).click()
    expect(page.get_by_text("Загрузка 3D-модели")).to_be_visible(timeout=30000)
    return page


def upload_cube(page):
    page.locator("input[type=file]").set_input_files(FILES / "cube.stl")
    expect(page.get_by_text("cube.stl", exact=False)).to_contain_text(
        "20.0 × 20.0 × 20.0 мм", timeout=45000
    )
    expect(page.get_by_role("button", name="Далее")).to_be_enabled(timeout=45000)


@pytest.mark.account
@allure.testcase("TC-011")
@allure.title("STL — загрузка куба 20 мм и 3D-просмотр")
def test_stl_preview(new_order):
    page = new_order
    upload_cube(page)
    expect(page.locator("canvas")).to_be_visible(timeout=15000)
    expect(page.get_by_text("cube.stl", exact=False)).to_contain_text(
        re.compile(r"\s8(?:[.,]0+)?\s+см³")
    )


@pytest.mark.account
@allure.testcase("TC-016")
@allure.title("Повреждённый STL отклоняется, исходная модель остаётся в черновике")
def test_broken_stl(new_order):
    page = new_order
    upload_cube(page)
    page.locator("input[type=file]").set_input_files(FILES / "broken.stl")
    expect(page.get_by_role("alert")).to_contain_text(
        re.compile("файл|модел|STL", re.IGNORECASE), timeout=30000
    )
    expect(page.get_by_text("cube.stl", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="Далее")).to_be_enabled()


def select_first_option(page, label):
    field = page.get_by_role("combobox", name=label)
    option = field.locator("option:enabled").first
    expect(option).to_be_attached(timeout=15000)
    field.select_option(value=option.get_attribute("value"))


def submit_order(page):
    upload_cube(page)
    next_step = page.get_by_role("button", name="Далее")
    next_step.click()
    select_first_option(page, "Технология")
    select_first_option(page, "Материал")
    select_first_option(page, "Качество печати")
    page.locator("label").filter(has_text="Цвет").get_by_role("button").first.click()
    next_step.click()
    pickup = page.get_by_role("radio", name=re.compile("самовывоз", re.IGNORECASE))
    pickup.click()
    expect(pickup).to_be_checked(timeout=15000)
    select_first_option(page, "Пункт выдачи")
    next_step.click()
    page.get_by_role("button", name="Подтвердить заказ").click()
    expect(page.get_by_role("heading", name=re.compile("^Заказ "))).to_be_visible(
        timeout=30000
    )


def order_status(page):
    # Статус рядом с номером заказа. Шкала ниже содержит и будущие этапы.
    return page.locator("h1 + span")


@pytest.mark.account
@allure.testcase("TC-025")
@allure.title("Оформление заказа с самовывозом — до одобрения оплата недоступна")
def test_submit_order(new_order):
    page = new_order
    submit_order(page)
    expect(order_status(page)).to_have_text("Проверен", timeout=45000)
    expect(page.get_by_text("Самовывоз из пункта выдачи", exact=True)).to_be_visible()
    expect(page.get_by_text("cube.stl", exact=False).first).to_be_visible()
    expect(page.get_by_role("button", name="Оплатить (заглушка)")).to_have_count(0)


def approve_order(browser, base_url, client):
    config = Path.home() / ".config/3dprint/manager.json"
    credentials = json.loads(config.read_text())
    assert credentials["site"] == base_url, "Проверьте адрес стенда для менеджера"
    manager = browser.new_page(base_url=base_url)
    try:
        manager.goto("/login")
        manager.get_by_label("Электронная почта").fill(credentials["email"])
        manager.get_by_label("Пароль").fill(credentials["password"])
        manager.get_by_role("button", name="Войти").click()
        expect(manager).to_have_url(base_url + "/manager", timeout=30000)

        # Открываем только заказ, созданный в этом тесте.
        order_id = client.url.split("/orders/")[-1]
        manager.goto(f"/manager/orders/{order_id}")
        expect(manager.locator("h1")).to_have_text(client.locator("h1").inner_text())
        expect(order_status(manager)).to_have_text("Проверен")
        manager.get_by_role("button", name="Одобрить и отправить на оплату").click()
        manager.get_by_role("button", name="Подтвердить", exact=True).click()
        expect(order_status(manager)).to_have_text("Ожидает оплаты", timeout=30000)
    finally:
        manager.close()


@pytest.mark.account
@allure.testcase("TC-028")
@allure.testcase("TC-029")
@allure.title("Оплата заглушкой и защита от повторной оплаты в интерфейсе")
def test_payment(new_order, browser, base_url):
    page = new_order
    with allure.step("Клиент оформляет заказ с самовывозом"):
        submit_order(page)
        expect(order_status(page)).to_have_text("Проверен", timeout=45000)
        number = page.locator("h1").inner_text()
        allure.dynamic.parameter("Заказ", number)
        total = page.get_by_text("Итого", exact=True).locator("..").locator("span").last
        amount = total.inner_text()
        assert int(re.sub(r"\D", "", amount)) > 0
        allure.dynamic.parameter("Сумма", amount)

    with allure.step("Менеджер одобряет этот заказ"):
        approve_order(browser, base_url, page)
        page.reload()
        expect(order_status(page)).to_have_text("Ожидает оплаты", timeout=30000)
        expect(total).to_have_text(amount)

    with allure.step("Клиент оплачивает через учебную заглушку"):
        pay = page.get_by_role("button", name="Оплатить (заглушка)", exact=True)
        pay.click()
        expect(order_status(page)).to_have_text("Оплачен", timeout=30000)
        expect(total).to_have_text(amount)
        expect(pay).to_have_count(0)

    with allure.step("После обновления страницы повторная оплата недоступна"):
        page.reload()
        expect(page.locator("h1")).to_have_text(number)
        expect(order_status(page)).to_have_text("Оплачен")
        expect(total).to_have_text(amount)
        expect(pay).to_have_count(0)
        history = page.get_by_role("listitem").filter(has_text="→ «Оплачен»")
        expect(history).to_have_count(1)
        allure.attach(
            page.screenshot(full_page=True),
            "Оплаченный заказ",
            allure.attachment_type.PNG,
        )

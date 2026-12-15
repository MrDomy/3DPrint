import re
from time import monotonic

import allure
import pytest
from playwright.sync_api import expect

from samples import FILES, file

pytestmark = [pytest.mark.ui, allure.feature("ARH · демонстрационный портал")]


@pytest.fixture(autouse=True)
def dashboard(page, frontend):
    page.goto(frontend)
    expect(page.get_by_role("heading", name="Новый заказ на печать")).to_be_visible(
        timeout=15000
    )


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def upload(page, ext="stl"):
    page.locator("input[type=file]").set_input_files(file("detail." + ext, FILES[ext]))
    expect(page.get_by_text("Готово", exact=True)).to_be_visible()
    expect(button(page, "Оформить заказ")).to_be_enabled()


def total(page, amount):
    expect(
        page.locator(".price-card").get_by_text(f"{amount} ₽", exact=True)
    ).to_be_visible()


def orders(page):
    return page.evaluate("JSON.parse(localStorage.getItem('3dprint.mock-orders'))")


@allure.testcase("TC-011")
def test_upload(page):
    expect(button(page, "Оформить заказ")).to_be_disabled()
    upload(page)
    expect(page.get_by_text("detail.stl", exact=True)).to_be_visible()


@allure.testcase("TC-012")
@pytest.mark.parametrize("ext", ["obj", "3mf"])
def test_formats(page, ext):
    upload(page, ext)
    expect(page.get_by_text("detail." + ext, exact=True)).to_be_visible()


@allure.testcase("TC-015")
def test_unsupported(page):
    page.locator("input[type=file]").set_input_files(file("detail.txt", b"test"))
    expect(
        page.get_by_text(re.compile("Поддерживаются форматы STL, OBJ, 3MF"))
    ).to_be_visible()
    expect(button(page, "Оформить заказ")).to_be_disabled()


@allure.testcase("TC-016")
def test_empty_preserves_model(page):
    upload(page)
    page.locator("input[type=file]").set_input_files(file("empty.obj", b""))
    expect(page.get_by_text("Файл пустой.")).to_be_visible()
    expect(page.get_by_text("detail.stl", exact=True)).to_be_visible()


@allure.testcase("TC-017")
def test_units(page):
    upload(page)
    expect(page.locator(".price-card")).to_contain_text("62 × 40 × 28 мм")


@allure.testcase("TC-018")
@pytest.mark.parametrize(
    "name,tech",
    [
        ("PLA", "FDM"),
        ("PETG", "FDM"),
        ("ABS", "FDM"),
        ("Nylon", "SLS"),
        ("Resin", "SLA"),
    ],
)
def test_material(page, name, tech):
    card = page.get_by_role("button", name=re.compile("^" + name + r"\b"))
    card.click()
    expect(card).to_have_attribute("aria-pressed", "true")
    expect(button(page, tech)).to_be_enabled()
    expect(button(page, tech)).to_have_attribute("aria-pressed", "true")


@allure.testcase("TC-019")
@pytest.mark.parametrize("tech", ["SLA", "SLS"])
def test_incompatible(page, tech):
    expect(button(page, tech)).to_be_disabled()
    expect(button(page, tech)).to_have_attribute("title", f"PLA несовместим с {tech}")
    expect(button(page, "FDM")).to_have_attribute("aria-pressed", "true")


@allure.testcase("TC-020")
@pytest.mark.parametrize("option,cost", [("sanding", 350), ("painting", 650)])
def test_finishing(page, option, cost):
    total(page, 450)
    select = page.get_by_role("combobox").filter(
        has=page.locator("option[value=sanding]")
    )
    select.select_option(option)
    total(page, f"{450 + cost:,}".replace(",", " "))
    select.select_option("none")
    total(page, 450)


@allure.testcase("TC-023")
def test_quantity(page):
    total(page, 450)
    expect(button(page, "Уменьшить количество")).to_be_disabled()
    button(page, "Увеличить количество").click()
    total(page, 510)
    expect(page.locator(".price-card")).to_contain_text("2 дн.")
    button(page, "Уменьшить количество").click()
    total(page, 450)


@allure.testcase("TC-025")
def test_create(page):
    upload(page)
    button(page, "Оформить заказ").click()
    row = page.get_by_role("row").filter(has_text="detail.stl")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("Ожидает")
    expect(row).to_contain_text("450 ₽")
    saved = [o for o in orders(page) if o["model"]["name"] == "detail.stl"]
    assert (
        len(saved) == 1
        and saved[0]["status"] == "Pending"
        and saved[0]["price"]["total"] == 450
    )
    expect(row).to_contain_text(saved[0]["id"])


@allure.testcase("TC-031")
@pytest.mark.parametrize(
    "status,name",
    [("Delivered", "prototype_case.obj"), ("In Production", "sensor_housing.stl")],
)
def test_filter(page, status, name):
    page.get_by_role("button", name=re.compile("^Мои заказы")).click()
    page.get_by_role("combobox").select_option(status)
    expect(page.locator("tbody tr")).to_have_count(1)
    expect(page.locator("tbody tr")).to_contain_text(name)


@allure.testcase("TC-035")
def test_repeat(page):
    page.get_by_role("button", name=re.compile("^Мои заказы")).click()
    row = page.get_by_role("row").filter(has_text="prototype_case.obj")
    row.get_by_role("button", name="Повторить").click()
    expect(page.locator(".price-card")).to_contain_text("80 × 52 × 36 мм")
    button(page, "Увеличить количество").click()
    button(page, "Оформить заказ").click()
    expect(row).to_have_count(2)
    copies = [o for o in orders(page) if o["model"]["name"] == "prototype_case.obj"]
    assert sorted(o["quantity"] for o in copies) == [2, 3]
    assert len({o["id"] for o in copies}) == 2


@allure.testcase("TC-038")
def test_manager(page):
    button(page, "АРМ менеджера").click()
    row = page.get_by_role("row").filter(has_text="sensor_housing.stl")
    advance = row.get_by_role("button", name=re.compile("Изменить статус"))
    for status in ("Отправлен", "Доставлен"):
        advance.click()
        expect(row).to_contain_text(status)
    expect(advance).to_be_disabled()
    assert (
        next(o for o in orders(page) if o["model"]["name"] == "sensor_housing.stl")[
            "status"
        ]
        == "Delivered"
    )
    page.get_by_role("button", name=re.compile("^Мои заказы")).click()
    expect(row).to_contain_text("Доставлен")


@allure.testcase("NF-02")
def test_price_time(page):
    total(page, 450)
    start = monotonic()
    button(page, "Увеличить количество").click()
    total(page, 510)
    elapsed = monotonic() - start
    allure.dynamic.parameter("Пересчёт, с", round(elapsed, 3))
    assert elapsed <= 5


@allure.testcase("TC-014")
def test_oversize(page):
    # Создаём объект File в браузере без передачи 50 МБ по протоколу Playwright.
    page.locator("input[type=file]").evaluate("""input => {
        const transfer = new DataTransfer();
        transfer.items.add(new File([new Uint8Array(50 * 1024 * 1024 + 1)], 'big.obj'));
        input.files = transfer.files;
        input.dispatchEvent(new Event('change', {bubbles:true}));
    }""")
    expect(page.get_by_text(re.compile("превышать 50 МБ"))).to_be_visible()
    expect(button(page, "Оформить заказ")).to_be_disabled()


@allure.testcase("TC-015")
def test_ply_outside_supported_formats(page):
    page.locator("input[type=file]").set_input_files(
        file("part.ply", b"ply\nformat ascii 1.0\n")
    )
    expect(page.get_by_role("alert")).to_contain_text("STL, OBJ, 3MF")
    expect(button(page, "Оформить заказ")).to_be_disabled()

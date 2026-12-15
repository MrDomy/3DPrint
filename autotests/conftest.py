from pathlib import Path
from urllib.parse import urlsplit

import allure
import pytest


@pytest.fixture(scope="session")
def base_url():
    link = Path(__file__).resolve().parents[1] / "link.txt"
    url = urlsplit(link.read_text().strip())
    return f"{url.scheme}://{url.netloc}"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item):
    result = yield
    report = result.get_result()
    page = item.funcargs.get("page")
    if report.failed and page and not page.is_closed():
        allure.attach(
            page.screenshot(), "Страница при ошибке", allure.attachment_type.PNG
        )

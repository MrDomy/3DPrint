import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

import allure
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    result = yield
    report = result.get_result()
    page = item.funcargs.get("page")
    if (
        report.failed
        and page
        and not page.is_closed()
        and "gateway" not in item.keywords
    ):
        allure.attach(
            page.screenshot(timeout=4000), "Ошибка UI", allure.attachment_type.PNG
        )


@pytest.fixture(scope="session")
def local_secret():
    return uuid4().hex


@pytest.fixture(scope="session")
def backend(tmp_path_factory, local_secret):
    folder = tmp_path_factory.mktemp("server") / "backend"
    shutil.copytree(
        ROOT / "backend",
        folder,
        ignore=shutil.ignore_patterns(
            "media", "*.sqlite3*", "__pycache__", ".venv", ".env"
        ),
    )
    env = dict(
        os.environ,
        USE_SQLITE="1",
        SECRET_KEY=local_secret,
        ALLOWED_HOSTS="127.0.0.1",
        DEBUG="False",
    )
    subprocess.run(
        [sys.executable, "manage.py", "migrate", "--noinput"],
        cwd=folder,
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    code = """
from config.wsgi import application
from wsgiref.simple_server import make_server
server = make_server("127.0.0.1", 0, application)
print(server.server_port, flush=True)
server.serve_forever()
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        cwd=folder,
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        port = int(proc.stdout.readline())
        yield f"http://127.0.0.1:{port}/api/"
    finally:
        proc.terminate()
        proc.wait()


@pytest.fixture(scope="session")
def frontend():
    folder = Path(os.getenv("ARH_DIR", ROOT / "ARH"))
    url = "http://127.0.0.1:5187"
    proc = subprocess.Popen(
        [
            "node",
            "node_modules/vite/bin/vite.js",
            "--host",
            "127.0.0.1",
            "--port",
            "5187",
            "--strictPort",
        ],
        cwd=folder,
    )
    try:
        for _ in range(100):
            if proc.poll() is not None:
                pytest.fail("Vite завершился. Проверьте npm ci и порт 5187")
            try:
                with urlopen(url, timeout=1):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("Vite не запустился")
        yield url
    finally:
        proc.terminate()
        proc.wait()


@pytest.fixture
def api(playwright, backend):
    client = playwright.request.new_context(base_url=backend)
    yield client
    client.dispose()


@pytest.fixture
def person():
    name = "qa" + uuid4().hex[:12]
    return {
        "username": name,
        "email": name + "@example.org",
        "password": "Print!42" + uuid4().hex,
        "first_name": "Иван",
        "last_name": "Тестов",
    }


@pytest.fixture
def account(api, person):
    assert api.post("users/register/", data=person).status == 201
    return {"username": person["username"], "password": person["password"]}


@pytest.fixture
def client(api, account, playwright, backend):
    login = api.post("users/login/", data=account)
    assert login.status == 200
    ctx = playwright.request.new_context(
        base_url=backend,
        extra_http_headers={"Authorization": "Bearer " + login.json()["access"]},
    )
    yield ctx
    ctx.dispose()


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    return {**browser_context_args, "viewport": {"width": 1366, "height": 768}}


def pytest_collection_modifyitems(items):
    for item in items:
        links = [
            m
            for m in item.iter_markers("allure_link")
            if m.kwargs.get("link_type") == "tms"
        ]
        if links:
            item.add_marker(allure.tag(links[0].args[0]))

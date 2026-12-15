from time import monotonic
from uuid import uuid4

import allure
import pytest

from samples import FILES, OBJ, archive, file

pytestmark = [pytest.mark.api, allure.feature("Django REST API")]
VALIDATE = "validation/validate/"
LIMIT = 50 * 1024**2


@allure.testcase("TC-001")
def test_register(api, person):
    res = api.post("users/register/", data=person)
    assert res.status == 201
    assert res.json()["email"] == person["email"]
    assert res.json()["id"] > 0 and "password" not in res.json()


@allure.testcase("TC-003")
@pytest.mark.parametrize("field", ["username", "email"])
def test_duplicate(api, account, person, field):
    other = uuid4().hex
    if field == "email":
        person.update(username=other, email=person["email"].upper())
    else:
        person.update(email=other + "@example.org")
    res = api.post("users/register/", data=person)
    assert res.status == 400 and res.json()[field]


@allure.testcase("TC-004")
@pytest.mark.parametrize(
    "field,value",
    [
        ("username", ""),
        ("email", ""),
        ("email", "bad"),
        ("first_name", ""),
        ("last_name", ""),
        ("password", ""),
        ("password", "123"),
    ],
)
def test_fields(api, person, field, value):
    res = api.post("users/register/", data={**person, field: value})
    assert res.status == 400 and res.json()[field]


@allure.testcase("TC-005")
def test_login_refresh_and_profile(api, account):
    login = api.post("users/login/", data=account)
    assert login.status == 200
    refresh = api.post("users/refresh/", data={"refresh": login.json()["refresh"]})
    assert refresh.status == 200
    for tokens in (login, refresh):
        headers = {"Authorization": "Bearer " + tokens.json()["access"]}
        res = api.get("users/me/", headers=headers)
        assert res.status == 200
        assert res.json()["username"] == account["username"]
        assert res.json()["role"] == "client" and "password" not in res.json()
    assert api.post("users/logout/", headers=headers).status == 200


@allure.testcase("TC-006")
def test_wrong_password(api, account):
    res = api.post("users/login/", data={**account, "password": "Wrong!123"})
    assert res.status == 401
    assert (
        res.json()["detail"]
        and "access" not in res.json()
        and "refresh" not in res.json()
    )


@allure.testcase("TC-010")
@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "users/me/"),
        ("PATCH", "users/me/"),
        ("POST", "users/logout/"),
        ("GET", "models/"),
        ("POST", "models/"),
        ("DELETE", "models/1/"),
        ("GET", "models/1/download/"),
        ("POST", VALIDATE),
        ("POST", "validation/models/1/validate/"),
    ],
)
def test_anonymous(api, method, path):
    assert api.fetch(path, method=method).status == 401


@allure.testcase("TC-010")
def test_profile(client, account):
    res = client.patch(
        "users/me/",
        data={"first_name": "Анна", "role": "manager", "username": "changed"},
    )
    assert res.status == 200
    profile = client.get("users/me/").json()
    assert profile["first_name"] == "Анна"
    assert profile["role"] == "client" and profile["username"] == account["username"]


def upload(client, name, data, path="models/"):
    return client.post(path, multipart={"file": file(name, data)}, timeout=60000)


def lifecycle(client, extension):
    name, data = "part." + extension, FILES[extension.lower()]
    with allure.step("Проверить формат и габариты до сохранения"):
        res = upload(client, name, data, VALIDATE)
        assert res.status == 200
        assert res.json() == {
            "valid": True,
            "errors": [],
            "dimensions": [10, 20, 30],
            "format": extension.lower(),
        }
        assert client.get("models/").json() == []
    with allure.step("Сохранить и повторно проверить модель"):
        res = upload(client, name, data)
        assert res.status == 201
        model = res.json()
        assert model["original_name"] == name and model["size"] == len(data)
        assert model["status"] == "validated" and model["format"] == extension.lower()
        path = f"models/{model['id']}/"
        assert client.get("models/").json() == [model]
        checked = client.post("validation/" + path + "validate/")
        assert checked.status == 200 and checked.json()["valid"]
        detail = client.get(path).json()
        assert [float(detail[k + "_mm"]) for k in ("width", "height", "depth")] == [
            10,
            20,
            30,
        ]
    with allure.step("Сверить скачанные байты и удалить запись"):
        download = client.get(path + "download/")
        assert download.status == 200 and download.body() == data
        assert name in download.headers["content-disposition"]
        assert client.delete(path).status == 204
        assert client.get(path).status == 404 and client.get("models/").json() == []


@allure.testcase("TC-011")
def test_stl(client):
    lifecycle(client, "stl")


@allure.testcase("TC-012")
@pytest.mark.parametrize("extension", ["obj", "OBJ", "3mf"])
def test_formats(client, extension):
    lifecycle(client, extension)


@allure.testcase("TC-013")
def test_limit(client):
    res = upload(client, "limit.obj", (OBJ + b"#").ljust(LIMIT))
    assert res.status == 201 and res.json()["size"] == LIMIT


@allure.testcase("TC-014")
def test_above_limit(client):
    res = upload(client, "large.obj", (OBJ + b"#").ljust(LIMIT + 1))
    assert res.status == 400 and "50" in str(res.json()["file"])
    assert client.get("models/").json() == []


@allure.testcase("TC-015")
@pytest.mark.parametrize("name", ["part.txt", "part.ply", "part", "part.obj.pdf"])
def test_extension(client, name):
    res = upload(client, name, OBJ)
    assert res.status == 400
    assert all(ext in str(res.json()["file"]) for ext in ["STL", "OBJ", "3MF"])
    assert client.get("models/").json() == []


BAD = {
    "truncated.stl": b"broken",
    "renamed.stl": OBJ,
    "empty.obj": b"",
    "vertices.obj": b"v x 0 1",
    "flat.obj": b"v 1 1 1",
    "encoding.obj": b"\xff",
    "bad.stl": b"solid broken",
    "fake.obj": FILES["stl"],
    "fake.3mf": OBJ,
    "xml.3mf": archive("<bad"),
    "empty.3mf": archive("<model/>"),
    "coords.3mf": archive("<model><vertex/></model>"),
}


@allure.testcase("TC-016")
@pytest.mark.parametrize("name", BAD)
def test_corrupt(client, name):
    for path, field in [(VALIDATE, "errors"), ("models/", "file")]:
        res = upload(client, name, BAD[name], path)
        assert res.status == 400 and res.json()[field]
    assert client.get("models/").json() == []


@allure.testcase("TC-036")
def test_private_model(client, api):
    model = upload(client, "private.obj", OBJ).json()
    path = f"models/{model['id']}/"
    name = uuid4().hex
    login = {"username": name, "password": "QA!" + uuid4().hex}
    assert (
        api.post(
            "users/register/",
            data=dict(
                **login, first_name="А", last_name="Б", email=name + "@example.org"
            ),
        ).status
        == 201
    )
    token = api.post("users/login/", data=login).json()["access"]
    headers = {"Authorization": "Bearer " + token}
    assert api.get("models/", headers=headers).json() == []
    for method, url in [
        ("GET", path),
        ("GET", path + "download/"),
        ("POST", "validation/" + path + "validate/"),
        ("DELETE", path),
    ]:
        assert api.fetch(url, method=method, headers=headers).status == 404
    assert client.get(path + "download/").body() == OBJ


@allure.testcase("NF-02")
def test_validation_time(client):
    start = monotonic()
    res = upload(client, "part.obj", OBJ, VALIDATE)
    elapsed = monotonic() - start
    allure.dynamic.parameter("Проверка, с", round(elapsed, 3))
    assert res.status == 200 and res.json()["valid"] and elapsed <= 10


@allure.testcase("TC-007")
def test_temporary_lockout(api, account):
    """Только одноразовый пользователь из временной SQLite."""
    for attempt in range(1, 6):
        with allure.step(f"Отказ при попытке {attempt}"):
            res = api.post("users/login/", data={**account, "password": "Wrong!123"})
            assert res.status in (401, 403, 429)
    result = api.post("users/login/", data=account)
    assert result.status in (401, 403, 429), (
        f"После пяти отказов вход вернул HTTP {result.status}"
    )
    assert "access" not in result.json()


@allure.testcase("TC-009")
def test_expired_session(api, account, local_secret):
    from datetime import UTC, datetime, timedelta

    import jwt

    tokens = api.post("users/login/", data=account).json()
    for key in ("access", "refresh"):
        claims = jwt.decode(tokens[key], options={"verify_signature": False})
        assert 0 < claims["exp"] - claims["iat"] <= timedelta(days=7).total_seconds()
    # Просроченный токен подписан ключом одноразового сервера.
    claims = jwt.decode(tokens["access"], options={"verify_signature": False})
    claims["exp"] = datetime.now(UTC) - timedelta(seconds=1)
    expired = jwt.encode(claims, local_secret, algorithm="HS256")
    assert (
        api.get("users/me/", headers={"Authorization": "Bearer " + expired}).status
        == 401
    )
    assert api.post("users/login/", data=account).status == 200

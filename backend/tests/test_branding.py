"""Each company's name, colour and logo."""

from conftest import join
from fastapi.testclient import TestClient

from app import main
from app.api import branding

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
JPEG = b"\xff\xd8\xff" + b"\x00" * 100


def test_defaults_and_product_name(client, monkeypatch):
    assert client.get("/branding").json() == {
        "company": "Northwind", "accent": None, "has_logo": False, "product": "Enterprise Knowledge Assistant",
    }
    monkeypatch.setenv("ASSISTANT_PRODUCT_NAME", "DocuAsk")
    assert TestClient(main.app).get("/me").json()["product"] == "DocuAsk"  # shown before sign-in


def test_name_and_colour(client):
    changed = client.put("/branding", json={"company": "Northwind Traders", "accent": "#1F3A93"}).json()
    assert changed["company"] == "Northwind Traders" and changed["accent"] == "#1F3A93"
    assert client.get("/me").json()["workspace"]["name"] == "Northwind Traders"

    assert client.put("/branding", json={"accent": "red"}).status_code == 400
    too_light = client.put("/branding", json={"accent": "#FFE97A"})
    assert too_light.status_code == 400 and "too light" in too_light.json()["detail"]
    assert client.put("/branding", json={"accent": ""}).json()["accent"] is None


def test_contrast():
    assert branding.contrast_with_white("#000000") == 21
    assert round(branding.contrast_with_white("#0F6B6B"), 1) >= 4.5  # the default teal
    assert branding.contrast_with_white("#FFFFFF") == 1


def test_logo(client):
    assert client.get("/branding/logo").status_code == 404
    assert client.put("/branding/logo", files={"file": ("logo.png", PNG)}).status_code == 200
    logo = client.get("/branding/logo")
    assert logo.content == PNG and logo.headers["content-type"] == "image/png"
    assert client.put("/branding/logo", files={"file": ("logo.jpg", JPEG)}).status_code == 200
    assert client.get("/branding/logo").headers["content-type"] == "image/jpeg"

    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    assert client.put("/branding/logo", files={"file": ("logo.svg", svg)}).status_code == 400
    big = client.put("/branding/logo", files={"file": ("big.png", PNG + b"\x00" * branding.MAX_LOGO_BYTES)})
    assert big.status_code == 413

    assert client.delete("/branding/logo").json() == {"has_logo": False}
    assert client.get("/branding/logo").status_code == 404


def test_only_admins_change_branding_and_each_company_has_its_own(client, monkeypatch):
    client.put("/branding/logo", files={"file": ("logo.png", PNG)})
    member = join(client)
    assert member.get("/branding/logo").status_code == 200
    assert member.put("/branding", json={"accent": "#000000"}).status_code == 403
    assert member.put("/branding/logo", files={"file": ("logo.png", PNG)}).status_code == 403
    assert member.delete("/branding/logo").status_code == 403

    monkeypatch.setenv("ASSISTANT_SIGNUP", "open")
    other = TestClient(main.app)
    other.post("/signup", json={"company": "Globex", "name": "G", "email": "g@globex.example", "password": "globex-password"})
    assert other.get("/branding/logo").status_code == 404
    assert other.get("/branding").json()["company"] == "Globex"
    assert TestClient(main.app).get("/branding/logo").status_code == 401

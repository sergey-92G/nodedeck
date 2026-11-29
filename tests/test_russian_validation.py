import asyncio

import httpx

from app import main
from app.database import get_db


def test_setup_validation_is_russian_and_does_not_echo_passwords():
    async def unused_db():
        yield None

    async def run():
        main.app.dependency_overrides[get_db] = unused_db
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=main.app), base_url="http://localhost"
            ) as client:
                payload = {"scan_cidr": "192.168.50.0/24", "username": "x", "password": "secret!", "password_confirm": "secret!"}
                response = await client.post("/api/auth/setup", json=payload)
                assert response.status_code == 422
                errors = response.json()["detail"]
                assert any(error["loc"] == ["body", "username"] for error in errors)
                assert all(error["msg"].startswith("Минимальная длина текста:") for error in errors)
                assert "secret!" not in response.text
                assert all(set(error) == {"loc", "msg", "type"} for error in errors)

                response = await client.post("/api/auth/setup", json={
                    "scan_cidr": "192.168.50.0/24", "username": "owner", "password": "private-password-one",
                    "password_confirm": "private-password-two",
                })
                assert response.status_code == 422
                assert response.json()["detail"][0]["msg"] == "Пароли не совпадают"
                assert "private-password" not in response.text

                response = await client.post("/api/auth/setup", content='{"password":"private"',
                                             headers={"content-type": "application/json"})
                assert response.status_code == 422
                assert response.json()["detail"][0]["msg"] == "Некорректный JSON"
                assert "private" not in response.text
        finally:
            main.app.dependency_overrides.pop(get_db, None)

    asyncio.run(run())

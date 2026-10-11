"""One-time credentials, schema, accounts and synthetic files for isolated acceptance."""

import json
import os
import secrets
import subprocess
import time
import uuid

import cv2
import httpx
import jwt
import numpy as np
from dotenv import dotenv_values
from environment import PYTHON, REPO, ROOT, guard, save
from PIL import Image, ImageDraw


def main():
    guard()
    if (ROOT / "accounts.json").exists():
        raise SystemExit("Accounts already exist; refusing to reseed retained data")
    keys = json.loads((ROOT / "supabase-secrets.json").read_text())
    assert keys["API_URL"] == "http://127.0.0.1:55321"
    assert ":55322/" in keys["DB_URL"]
    env = {
        "APP_ENV": "test",
        "DATABASE_URL": keys["DB_URL"].replace(
            "postgresql://", "postgresql+psycopg://"
        ),
        "FRONTEND_ORIGIN": "http://127.0.0.1:3100,http://127.0.0.1:3101",
        "JWT_TRUSTED_ISSUER": keys["API_URL"] + "/auth/v1",
        "JWT_TRUSTED_AUDIENCE": "authenticated",
        "JWT_SIGNATURE_ALGORITHM": "HS256",
        "JWT_VERIFICATION_KEY": keys["JWT_SECRET"],
        "ACQUISITION_STORAGE_URL": keys["API_URL"],
        "ACQUISITION_STORAGE_SERVICE_KEY": keys["SERVICE_ROLE_KEY"],
        "LISTING_MEDIA_BUCKET": "listing-media",
        "ACQUISITION_STAGING_BUCKET": "acquisition-staging",
        "CONVERSATIONAL_INTAKE_SOURCE_ID": str(uuid.uuid4()),
        "CONVERSATION_DRAFT_SIGNING_KEY": secrets.token_urlsafe(40),
        "MEDIA_ROOT": str(ROOT / "unused-local-media"),
        "MEDIA_READ_URL_TTL_SECONDS": "300",
    }
    # Read only the existing model configuration; all DB/Auth/Storage settings above are new.
    source = dotenv_values(REPO / "apps/api/.env")
    for key in (
        "LLM_PROVIDER",
        "LLM_MODEL",
        "LLM_API_BASE_URL",
        "LLM_API_KEY_ENV",
        "LLM_VISION_MODEL",
        "LLM_ALLOWED_HOSTS",
    ):
        if source.get(key):
            env[key] = source[key]
    key_name = env.get("LLM_API_KEY_ENV", "OPENAI_API_KEY")
    if source.get(key_name):
        env[key_name] = source[key_name]
    save(ROOT / "backend-env.json", env)
    api = ROOT / "app/apps/api"
    clean_env = {
        k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR") if k in os.environ
    }
    with (ROOT / "logs/migrations.log").open("w") as log:
        # Historical unused migration branches exist; use the SPEC-034 canonical chain.
        subprocess.run(
            [str(PYTHON), "-m", "alembic", "upgrade", "20261011_0036"],
            cwd=api,
            env=clean_env | env | {"PYTHONPATH": str(api / "src")},
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    from sqlalchemy import create_engine, text

    engine = create_engine(env["DATABASE_URL"])
    with engine.begin() as connection:
        # Some historical migrations seed sources. Keep all acquisition inactive here.
        connection.execute(
            text("UPDATE acquisition_sources SET enabled=false, schedule_enabled=false")
        )
        connection.execute(
            text(
                "INSERT INTO listing_sources(id,name,source_type) VALUES (:id,:name,'manual')"
            ),
            {
                "id": env["CONVERSATIONAL_INTAKE_SOURCE_ID"],
                "name": "ACCEPTANCE synthetic owner intake",
            },
        )
    engine.dispose()
    headers = {
        "apikey": keys["SERVICE_ROLE_KEY"],
        "Authorization": "Bearer " + keys["SERVICE_ROLE_KEY"],
    }
    password = "SgTest-" + secrets.token_hex(5) + "!"
    accounts = {}
    with httpx.Client(timeout=30) as client:
        for role in ("owner-a", "owner-b", "tenant", "reviewer", "collector"):
            email = role + "@acceptance.supersg.test"
            response = client.post(
                keys["API_URL"] + "/auth/v1/admin/users",
                headers=headers,
                json={
                    "email": email,
                    "password": password,
                    "email_confirm": True,
                    "user_metadata": {"acceptance_role": role},
                },
            )
            if response.status_code not in (200, 201):
                raise RuntimeError(f"Account creation failed ({response.status_code})")
            accounts[role] = {
                "email": email,
                "password": password,
                "id": response.json()["id"],
            }
    save(ROOT / "accounts.json", accounts)
    tokens = {}
    for role, permissions in {
        "reviewer": ["listing:review", "listing:acquire", "admin:data", "admin:audit"],
        "collector": ["listing:acquire"],
    }.items():
        tokens[role] = jwt.encode(
            {
                "iss": env["JWT_TRUSTED_ISSUER"],
                "aud": "authenticated",
                "sub": accounts[role]["id"],
                "role": "authenticated",
                "permissions": permissions,
                "iat": int(time.time()),
                "exp": int(time.time()) + 7 * 86400,
            },
            keys["JWT_SECRET"],
            algorithm="HS256",
        )
    save(ROOT / "role-tokens.json", tokens)
    web = {
        "NEXT_PUBLIC_API_BASE_URL": "http://127.0.0.1:8100",
        "NEXT_PUBLIC_SUPABASE_URL": keys["API_URL"],
        "NEXT_PUBLIC_SUPABASE_ANON_KEY": keys["ANON_KEY"],
    }
    for directory, token in (
        (ROOT / "app/apps/web", ""),
        (ROOT / "admin-web", tokens["reviewer"]),
    ):
        values = web | {"NEXT_PUBLIC_API_TOKEN": token}
        path = directory / ".env.local"
        path.write_text(
            "\n".join(f"{key}={value}" for key, value in values.items()) + "\n"
        )
        path.chmod(0o600)
    for index, label in enumerate(
        ("OWNER A - LIVING ROOM", "OWNER B - BEDROOM", "REVIEW - DRAFT")
    ):
        image = Image.new("RGB", (960, 540), (229 - index * 20, 239, 242))
        draw = ImageDraw.Draw(image)
        draw.polygon([(0, 370), (960, 370), (960, 540), (0, 540)], fill=(196, 166, 131))
        draw.rectangle(
            (620, 90, 875, 320), fill=(131, 192, 223), outline=(255, 255, 255), width=12
        )
        draw.rectangle((100, 285, 480, 420), fill=(45 + index * 50, 105, 117))
        draw.rectangle((120, 265, 460, 350), fill=(75 + index * 40, 140, 150))
        draw.ellipse((390, 390, 640, 455), fill=(98, 74, 53))
        draw.text(
            (25, 20),
            "SUPER SG / SYNTHETIC ACCEPTANCE FIXTURE",
            fill=(0, 0, 0),
            font_size=26,
        )
        draw.text(
            (25, 58), label + " / NOT A REAL PROPERTY", fill=(0, 0, 0), font_size=22
        )
        image.save(ROOT / f"fixtures/room-{index + 1}.png")
    output = ROOT / "fixtures/room-tour.mp4"
    writer = cv2.VideoWriter(
        str(output), cv2.VideoWriter_fourcc(*"avc1"), 12, (960, 540)
    )
    if not writer.isOpened():
        raise SystemExit("H.264 encoder unavailable")
    frame = cv2.imread(str(ROOT / "fixtures/room-1.png"))
    for tick in range(48):
        current = frame.copy()
        cv2.rectangle(current, (25, 490), (25 + tick * 18, 510), (30, 140, 50), -1)
        cv2.putText(
            current,
            f"TEST VIDEO {tick / 12:.1f}s",
            (650, 500),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 0, 0),
            2,
        )
        writer.write(np.asarray(current))
    writer.release()
    (ROOT / "fixtures/rejected.txt").write_text(
        "Text uploads must be rejected. Synthetic acceptance data only.\n"
    )
    print("Migrated isolated database; created five accounts and PNG/H.264 fixtures.")


if __name__ == "__main__":
    os.umask(0o077)
    main()

"""Shared helpers for the system disk size example.

The system disk is declared through ``CustomConfiguration.Resources.Storage``.
The example calls the Cloud API with plain dictionaries through
``CommonClient`` so it does not depend on a specific release of
``tencentcloud-sdk-python-ags`` for the field to be serialized.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".state"

AGS_API_VERSION = "2025-09-20"


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Load KEY=VALUE lines from .env. Variables already set in the shell win."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #", 1)[0].strip().strip("\"'")  # drop inline comments
        os.environ.setdefault(key.strip(), value)


load_dotenv()

from tencentcloud.common import credential  # noqa: E402
from tencentcloud.common.common_client import CommonClient  # noqa: E402
from tencentcloud.common.profile.client_profile import ClientProfile  # noqa: E402
from tencentcloud.common.profile.http_profile import HttpProfile  # noqa: E402


def need(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value or value.startswith("your_") or "<" in value:
        raise SystemExit(f"{name} is not set; fill it in .env (see .env.example)")
    return value


def env(name: str, default: str = "") -> str:
    """Read an optional value; an empty result falls back to ``default``."""
    return os.getenv(name, "").strip() or default


def region() -> str:
    return env("TENCENTCLOUD_REGION", "ap-guangzhou")


def ags_client() -> CommonClient:
    check_state_region()
    cred = credential.Credential(need("TENCENTCLOUD_SECRET_ID"), need("TENCENTCLOUD_SECRET_KEY"))
    http_profile = HttpProfile()
    http_profile.endpoint = "ags.tencentcloudapi.com"
    return CommonClient(
        "ags", AGS_API_VERSION, cred, region(), ClientProfile(httpProfile=http_profile)
    )


def call(client: CommonClient, action: str, params: dict[str, Any]) -> dict[str, Any]:
    return client.call_json(action, params)["Response"]


# IDs of the resources created by run.py, so cleanup can find them again.
# They only exist in the region that created them, which is recorded too.
def read_state(name: str) -> str:
    try:
        return (STATE / name).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def write_state(name: str, value: str) -> None:
    if not STATE.is_dir():
        STATE.mkdir(parents=True)
    (STATE / "region").write_text(region() + "\n", encoding="utf-8")
    (STATE / name).write_text(value + "\n", encoding="utf-8")


def remove_state(name: str) -> None:
    (STATE / name).unlink(missing_ok=True)


def check_state_region() -> None:
    """Refuse to act on .state from another region instead of losing track of it."""
    saved = read_state("region")
    if saved and saved != region():
        raise SystemExit(
            f".state/ holds resources created in {saved}, but TENCENTCLOUD_REGION is "
            f"{region()}. Run `make cleanup` with TENCENTCLOUD_REGION={saved} first, "
            "or switch back to that region."
        )


def wait_until(
    label: str,
    status: Callable[[], str],
    done: set[str],
    failed: set[str],
    timeout_seconds: int = 600,
    detail: Callable[[], str] | None = None,
) -> str:
    """Poll ``status`` until it reaches one of ``done``; stop early on ``failed``.

    ``detail`` is only called to explain a ``failed`` state, for example a
    Tool's StatusReason.
    """
    deadline = time.time() + timeout_seconds
    last = ""
    while time.time() < deadline:
        current = status() or "UNKNOWN"
        if current != last:
            print(f"{label} status: {current}", flush=True)
            last = current
        if current in done:
            return current
        if current in failed:
            reason = detail() if detail else ""
            raise SystemExit(f"{label} entered {current}" + (f": {reason}" if reason else ""))
        time.sleep(3)
    raise SystemExit(f"{label} did not reach {sorted(done)} within {timeout_seconds}s")

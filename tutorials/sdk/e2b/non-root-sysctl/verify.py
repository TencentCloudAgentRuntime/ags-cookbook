# /// script
# requires-python = ">=3.10"
# dependencies = ["e2b==2.35.0"]
# ///
"""Compare two short-lived AGS sandboxes running probe.cjs."""
import json
import os
from urllib.request import Request, urlopen

# AGS keys can have a non-hex suffix. AGS still authenticates the request.
os.environ["E2B_VALIDATE_API_KEY"] = "false"
from e2b import Sandbox

SETTINGS = {
    "x-ags-vm-max-map-count": "1048576",
    "x-ags-fs-inotify-max-user-watches": "1048577",
}


def check(label, metadata):
    box = Sandbox.create(
        template=os.environ["AGS_TEMPLATE"],
        domain=os.environ["E2B_DOMAIN"],
        metadata=metadata,
        timeout=90,
    )
    try:
        request = Request(f"https://{box.get_host(8080)}/")
        if box.traffic_access_token:
            request.add_header("e2b-traffic-access-token", box.traffic_access_token)
        with urlopen(request, timeout=15) as response:
            data = json.load(response)
        print(label, data, flush=True)
        if data["pid"] != 1 or 0 in (data["uid"], data["euid"]):
            raise RuntimeError("Run the probe directly as non-root PID 1")
        if any(int(data[key], 16) for key in ("permitted", "effective")):
            raise RuntimeError("Expected empty permitted and effective capabilities")
        return data
    finally:
        box.kill()


if __name__ == "__main__":
    check("baseline", {})
    result = check("configured", SETTINGS)
    for name, key in [
        ("vm.max_map_count", "x-ags-vm-max-map-count"),
        ("fs.inotify.max_user_watches", "x-ags-fs-inotify-max-user-watches"),
    ]:
        if result[name] != SETTINGS[key]:
            raise RuntimeError(f"{name}: expected {SETTINGS[key]}, got {result[name]}")
    print("PASS")

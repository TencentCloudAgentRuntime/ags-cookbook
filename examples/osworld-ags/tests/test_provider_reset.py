import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock


EXAMPLE_ROOT = Path(__file__).resolve().parents[1]
OVERLAY_ROOT = EXAMPLE_ROOT / "overlay" / "OSWorld"
PROVIDER_DIR = OVERLAY_ROOT / "desktop_env" / "providers" / "ags"


def load_ags_provider_module():
    """Load overlay provider.py with minimal stub dependencies (no upstream OSWorld checkout needed)."""
    stub_modules = {}

    desktop_env_pkg = types.ModuleType("desktop_env")
    desktop_env_pkg.__path__ = [str(OVERLAY_ROOT / "desktop_env")]
    stub_modules["desktop_env"] = desktop_env_pkg

    providers_pkg = types.ModuleType("desktop_env.providers")
    providers_pkg.__path__ = [str(OVERLAY_ROOT / "desktop_env" / "providers")]
    stub_modules["desktop_env.providers"] = providers_pkg

    base_mod = types.ModuleType("desktop_env.providers.base")

    class StubProvider:
        def __init__(self, region=None):
            self.region = region

    base_mod.Provider = StubProvider
    stub_modules["desktop_env.providers.base"] = base_mod

    dotenv_mod = types.ModuleType("dotenv")
    dotenv_mod.load_dotenv = lambda *args, **kwargs: False
    stub_modules["dotenv"] = dotenv_mod

    aiohttp_web_mod = types.ModuleType("aiohttp.web")
    aiohttp_web_mod.Request = object
    aiohttp_mod = types.ModuleType("aiohttp")
    aiohttp_mod.web = aiohttp_web_mod
    stub_modules["aiohttp"] = aiohttp_mod
    stub_modules["aiohttp.web"] = aiohttp_web_mod

    ags_pkg = types.ModuleType("desktop_env.providers.ags")
    ags_pkg.__path__ = [str(PROVIDER_DIR)]
    stub_modules["desktop_env.providers.ags"] = ags_pkg

    with mock.patch.dict(sys.modules, stub_modules):
        for subname in ("config", "sandbox_setup"):
            mod_name = f"desktop_env.providers.ags.{subname}"
            spec = importlib.util.spec_from_file_location(mod_name, PROVIDER_DIR / f"{subname}.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            stub_modules[mod_name] = mod
            sys.modules[mod_name] = mod

        provider_mod_name = "desktop_env.providers.ags.provider"
        spec = importlib.util.spec_from_file_location(provider_mod_name, PROVIDER_DIR / "provider.py")
        provider_mod = importlib.util.module_from_spec(spec)
        stub_modules[provider_mod_name] = provider_mod
        sys.modules[provider_mod_name] = provider_mod
        spec.loader.exec_module(provider_mod)

    return provider_mod, stub_modules


class FakeSandbox:
    def __init__(self, sandbox_id: str, token: str):
        self.sandbox_id = sandbox_id
        self._envd_access_token = token
        self.killed = False

    def get_host(self, port: int) -> str:
        return f"{port}-{self.sandbox_id}.example.test"

    def kill(self):
        self.killed = True


class FakeProxy:
    def __init__(self, local_port: int):
        self.local_port = local_port
        self.stopped = False

    def stop(self):
        self.stopped = True


class AGSProviderResetTest(unittest.TestCase):
    def setUp(self):
        self.provider_mod, self.stub_modules = load_ags_provider_module()

    def _make_fake_e2b(self, created: list[FakeSandbox]):
        e2b_mod = types.ModuleType("e2b_code_interpreter")

        class StubSandboxAPI:
            @staticmethod
            def create(template=None, timeout=None):
                sbx = FakeSandbox(
                    sandbox_id=f"sbx-{len(created) + 1}",
                    token=f"tok-{len(created) + 1}",
                )
                created.append(sbx)
                return sbx

        e2b_mod.Sandbox = StubSandboxAPI
        return e2b_mod

    def _patch_runtime(self, provider, proxies_by_start: list[dict[str, FakeProxy]]):
        def fake_start_proxies():
            base_port = 15000 + len(proxies_by_start) * 10
            proxies = {
                "server": FakeProxy(base_port),
                "vnc": FakeProxy(base_port + 1),
                "vlc": FakeProxy(base_port + 2),
                "chromium": FakeProxy(base_port + 3),
            }
            proxies_by_start.append(proxies)
            provider.proxy_servers = dict(proxies)
            provider.local_server_port = proxies["server"].local_port
            provider.local_vnc_port = proxies["vnc"].local_port
            provider.local_vlc_port = proxies["vlc"].local_port
            provider.local_chromium_port = proxies["chromium"].local_port

        return (
            mock.patch.object(provider, "_start_local_proxies", side_effect=fake_start_proxies),
            mock.patch.object(provider, "_wait_for_vm_ready", return_value=True),
            mock.patch.object(provider, "_ensure_chromium_cdp_bridge", return_value=None),
        )

    def test_consecutive_task_reset_stops_old_sandbox_and_proxies(self):
        created: list[FakeSandbox] = []
        proxies_by_start: list[dict[str, FakeProxy]] = []
        modules = dict(self.stub_modules, e2b_code_interpreter=self._make_fake_e2b(created))

        provider = self.provider_mod.AGSProvider()
        p_proxies, p_ready, p_cdp = self._patch_runtime(provider, proxies_by_start)

        with mock.patch.dict(sys.modules, modules), p_proxies, p_ready, p_cdp:
            # Task 1 starts sandbox 1
            provider.start_emulator("ags-vm", headless=True)
            self.assertEqual(len(created), 1)
            self.assertFalse(created[0].killed)
            self.assertEqual(provider.sandbox_id, "sbx-1")

            # Multi-task reset calls revert_to_snapshot() followed by start_emulator()
            returned_vm = provider.revert_to_snapshot("ags-vm", "init_state")
            self.assertEqual(returned_vm, "ags-vm")
            self.assertTrue(created[0].killed)
            self.assertIsNone(provider.sandbox)
            self.assertIsNone(provider.sandbox_id)
            self.assertIsNone(provider.envd_access_token)
            self.assertEqual(provider.proxy_servers, {})
            self.assertIsNone(provider.local_server_port)
            self.assertTrue(all(p.stopped for p in proxies_by_start[0].values()))

            # Task 2 starts sandbox 2
            provider.start_emulator("ags-vm", headless=True)
            self.assertEqual(len(created), 2)
            self.assertFalse(created[1].killed)
            self.assertEqual(provider.sandbox_id, "sbx-2")
            self.assertFalse(all(p.stopped for p in proxies_by_start[1].values()))

            # Final close cleans up sandbox 2
            provider.stop_emulator("ags-vm")
            self.assertTrue(created[1].killed)
            self.assertTrue(all(p.stopped for p in proxies_by_start[1].values()))

    def test_start_emulator_stops_previous_sandbox_if_called_directly(self):
        created: list[FakeSandbox] = []
        proxies_by_start: list[dict[str, FakeProxy]] = []
        modules = dict(self.stub_modules, e2b_code_interpreter=self._make_fake_e2b(created))

        provider = self.provider_mod.AGSProvider()
        p_proxies, p_ready, p_cdp = self._patch_runtime(provider, proxies_by_start)

        with mock.patch.dict(sys.modules, modules), p_proxies, p_ready, p_cdp:
            provider.start_emulator("ags-vm", headless=True)
            provider.start_emulator("ags-vm", headless=True)

            self.assertEqual(len(created), 2)
            self.assertTrue(created[0].killed)
            self.assertTrue(all(p.stopped for p in proxies_by_start[0].values()))
            self.assertFalse(created[1].killed)
            self.assertEqual(provider.sandbox_id, "sbx-2")

    def test_start_emulator_cleans_up_new_sandbox_on_setup_failure(self):
        created: list[FakeSandbox] = []
        proxies_by_start: list[dict[str, FakeProxy]] = []
        modules = dict(self.stub_modules, e2b_code_interpreter=self._make_fake_e2b(created))

        provider = self.provider_mod.AGSProvider()
        p_proxies, p_ready, _ = self._patch_runtime(provider, proxies_by_start)

        with (
            mock.patch.dict(sys.modules, modules),
            p_proxies,
            p_ready,
            mock.patch.object(
                provider,
                "_ensure_chromium_cdp_bridge",
                side_effect=RuntimeError("cdp bridge failed"),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "cdp bridge failed"):
                provider.start_emulator("ags-vm", headless=True)

        self.assertEqual(len(created), 1)
        self.assertTrue(created[0].killed)
        self.assertIsNone(provider.sandbox)
        self.assertEqual(provider.proxy_servers, {})
        self.assertTrue(all(p.stopped for p in proxies_by_start[0].values()))

    def test_revert_to_snapshot_is_idempotent_without_active_sandbox(self):
        provider = self.provider_mod.AGSProvider()
        self.assertEqual(provider.revert_to_snapshot("ags-vm", "init_state"), "ags-vm")
        self.assertIsNone(provider.sandbox)


if __name__ == "__main__":
    unittest.main()

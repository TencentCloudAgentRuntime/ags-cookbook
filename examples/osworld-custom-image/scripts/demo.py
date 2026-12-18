"""Small SDK example: OCI -> custom Tool -> desktop -> optional customization."""
from __future__ import annotations

import argparse
import io
import json
import os
import re
from pathlib import Path
import subprocess
import time
import uuid
from urllib.parse import urlencode

from dotenv import load_dotenv
from PIL import Image, ImageStat
import requests
import websocket
from tencentcloud.ags.v20250920 import ags_client
from tencentcloud.common.credential import Credential
from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException
from tencentcloud.common.profile.client_profile import ClientProfile
from tencentcloud.common.profile.http_profile import HttpProfile

ROOT = Path(__file__).resolve().parents[1]
TERMINAL_INSTANCE_STATUSES = {'STOPPED', 'TERMINATED', 'DELETED', 'EXPIRED'}
DEFINITIVE_REJECTION_PREFIXES = (
    'AuthFailure',
    'FailedOperation',
    'InvalidParameter',
    'LimitExceeded',
    'MissingParameter',
    'ResourceInUse',
    'ResourceInsufficient',
    'ResourceNotFound',
    'ResourceUnavailable',
    'UnauthorizedOperation',
    'UnknownParameter',
    'UnsupportedOperation',
)


def _is_definitive_rejection(exc: TencentCloudSDKException) -> bool:
    code = exc.get_code() or ''
    if not exc.get_request_id() or not code:
        return False
    if 'Timeout' in code or code.startswith(('InternalError', 'ClientNetworkError', 'ServiceUnavailable', 'GatewayTimeout')):
        return False
    return code.startswith(DEFINITIVE_REJECTION_PREFIXES)


def tool_config(image: str) -> dict:
    # Registry type describes the service, not repository visibility.
    registry = image.split('/', 1)[0].lower()
    registry_type = ('personal' if registry.endswith('.ccs.tencentyun.com') else
                     'enterprise' if registry.endswith('.tencentcloudcr.com') else 'custom')
    digest = None
    if '@' in image:
        reference, digest = image.rsplit('@', 1)
        prefix, name = reference.rsplit('/', 1)
        if registry_type == 'personal':
            if ':' not in name:
                raise ValueError('Personal CCR needs an immutable tag; supply tag@sha256:digest')
            image = reference
        else:
            image = prefix + '/' + name.split(':', 1)[0] + '@' + digest
    result = {
        'Image': image,
        'ImageRegistryType': registry_type,
        'Command': ['/sbin/init'],
        'Ports': [{'Name': name, 'Port': port, 'Protocol': 'TCP'} for name, port in
                  [('osworld', 5000), ('novnc', 5910), ('vlc', 8080), ('cdp', 9222)]],
        'Resources': {'CPU': '8', 'Memory': '16Gi', 'Storage': '20Gi'},
        'Probe': {'HttpGet': {'Path': '/platform', 'Port': 5000, 'Scheme': 'HTTP'},
                  'ReadyTimeoutMs': 30000, 'ProbeTimeoutMs': 3000,
                  'ProbePeriodMs': 1000, 'SuccessThreshold': 1, 'FailureThreshold': 100},
    }
    return result


def novnc_url(host: str, token: str) -> str:
    # Authenticate both the document request and the subsequent WebSocket.
    ws_path = 'websockify' + ('?' + urlencode({'token': token}) if token else '')
    params = {'autoconnect': 'true', 'resize': 'scale', 'path': ws_path}
    if token:
        params['access_token'] = token
    return f'https://{host}/vnc.html?' + urlencode(params)


def snapshot_status(tool: dict) -> str | None:
    if tool.get('SnapshotStatus'):
        return tool['SnapshotStatus']
    # The public CAPI response currently carries this in StatusReason.
    match = re.search(r'\bSnapshotStatus=([A-Z_]+)\b', tool.get('StatusReason') or '')
    return match.group(1) if match else None


class Demo:
    def __init__(self, state_dir: Path | None = None, region: str | None = None):
        self.region = region or os.getenv('AGS_REGION', 'ap-guangzhou')
        self.path = (state_dir or ROOT / '.state' / self.region) / 'state.json'
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {}
        http = HttpProfile(endpoint='ags.tencentcloudapi.com', reqTimeout=180)
        profile = ClientProfile(httpProfile=http)
        secret_id = os.getenv('TENCENTCLOUD_SECRET_ID')
        secret_key = os.getenv('TENCENTCLOUD_SECRET_KEY')
        if not secret_id or not secret_key:
            raise ValueError('Set TENCENTCLOUD_SECRET_ID and TENCENTCLOUD_SECRET_KEY')
        # The SDK EnvironmentVariableCredential omits STS session tokens.
        credential = Credential(secret_id, secret_key, os.getenv('TENCENTCLOUD_TOKEN'))
        self.client = ags_client.AgsClient(credential, self.region, profile)

    def api(self, action: str, **params) -> dict:
        # call_json preserves recently added API fields even when typed models lag.
        return self.client.call_json(action, params)['Response']

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.state, indent=2) + '\n')

    def tool(self) -> dict:
        if not self.state.get('tool_id'):
            raise RuntimeError('No Tool found in state. Run make quickstart or make custom first.')
        rows = self.api('DescribeSandboxToolList', ToolIds=[self.state['tool_id']], Limit=1).get('SandboxToolSet', [])
        if not rows:
            raise RuntimeError('Tool is missing. Run make clean before starting again.')
        tool = rows[0]
        tool['SnapshotStatus'] = snapshot_status(tool)
        return tool

    def create(self, image: str, *, cold: bool = False):
        if self.state.get('image') and self.state['image'] != image:
            raise RuntimeError('Existing state uses another image; run make clean first.')
        if not self.state.get('tool_id'):
            cfg = tool_config(image)
            name = self.state.setdefault('tool_name', 'osworld-' + ('cold-' if cold else 'auto-snapshot-') + uuid.uuid4().hex[:12])
            self.state.setdefault('create_token', uuid.uuid4().hex)
            self.state['image'] = image
            self.save()
            payload = dict(ToolName=name, ToolType='custom', Description='OSWorld custom OCI example',
                           DefaultTimeout='1h', NetworkConfiguration={'NetworkMode': 'PUBLIC'},
                           ClientToken=self.state['create_token'], CustomConfiguration=cfg)
            if os.getenv('ROLE_ARN'):
                payload['RoleArn'] = os.environ['ROLE_ARN']
            try:
                response = self.api('CreateSandboxTool', **payload)
            except TencentCloudSDKException as exc:
                if _is_definitive_rejection(exc):
                    self.state.pop('create_token', None)
                    self.state.pop('tool_name', None)
                    self.state.pop('image', None)
                    self.save()
                raise
            self.state.update(tool_id=response['ToolId'], tool_name=name, image=image)
            self.state.pop('create_token', None)
            self.save()  # Record ownership before any polling/network operation.
        deadline = time.monotonic() + 3600
        while time.monotonic() < deadline:
            tool = self.tool()
            print(f"Tool {self.state['tool_id']}: {tool.get('Status')}, snapshot={tool.get('SnapshotStatus', 'not reported')}", flush=True)
            if tool.get('Status') == 'ACTIVE':
                # CreateTool pins the resolved manifest. Verify that persisted
                # digest before starting; do not require a separate preheat API.
                if '@' in image:
                    expected = image.rsplit('@', 1)[1]
                    actual = (tool.get('CustomConfiguration') or {}).get('ImageDigest')
                    if actual != expected:
                        raise RuntimeError('Tool manifest digest is missing or differs from the expected digest; instance not started')
                return
            if tool.get('Status') in {'FAILED', 'ERROR', 'DELETED', 'INACTIVE'}:
                raise RuntimeError('Tool preparation failed: ' + str(tool.get('StatusReason', '')))
            time.sleep(10)
        raise TimeoutError('Tool preparation timed out; state retained for inspection/cleanup.')

    def start(self):
        if self.state.get('instance_id'):
            rows = self.api('DescribeSandboxInstanceList', InstanceIds=[self.state['instance_id']], Limit=1).get('InstanceSet', [])
            if rows and rows[0].get('Status') == 'RUNNING':
                return
            if rows and rows[0].get('Status') not in TERMINAL_INSTANCE_STATUSES:
                raise RuntimeError('Existing instance is not running; inspect or clean it before starting another.')
            self.state.pop('instance_id', None)
            self.state.pop('start_token', None)
            self.save()
        mode = os.getenv('AUTH_MODE', 'token').upper()
        if mode not in {'TOKEN', 'NONE'}:
            raise ValueError('AUTH_MODE must be token or none')
        started = time.monotonic()
        # Persist the idempotency key so an ambiguous timeout can be retried safely.
        self.state.setdefault('start_token', uuid.uuid4().hex)
        self.save()
        try:
            r = self.api('StartSandboxInstance', ToolId=self.state['tool_id'], Timeout='1h',
                         AuthMode=mode, ClientToken=self.state['start_token'])
        except TencentCloudSDKException as exc:
            self.state['last_start_error'] = {'code': exc.get_code(), 'request_id': exc.get_request_id()}
            if _is_definitive_rejection(exc):
                self.state.pop('start_token', None)
            self.save()
            raise
        self.state.pop('last_start_error', None)
        self.state.update(instance_id=r['Instance']['InstanceId'], auth_mode=mode,
                          start_seconds=round(time.monotonic() - started, 3))
        self.save()
        print(f"Instance {self.state['instance_id']} created in {self.state['start_seconds']}s", flush=True)

    def token(self) -> str:
        if self.state.get('auth_mode') == 'NONE':
            return ''
        return self.api('AcquireSandboxInstanceToken', InstanceId=self.state['instance_id'])['Token']

    def host(self, port: int) -> str:
        return f"{port}-{self.state['instance_id']}.{self.region}.tencentags.com"

    def request(self, path: str, *, port: int = 5000, method='GET', **kwargs):
        token = self.token()
        headers = {'X-Access-Token': token} if token else {}
        r = requests.request(method, f'https://{self.host(port)}{path}', headers=headers,
                             timeout=kwargs.pop('timeout', 60), **kwargs)
        # Do not include request bodies or credential-bearing URLs in errors.
        if not r.ok:
            raise RuntimeError(f'OSWorld {method} :{port}{path}: HTTP {r.status_code}')
        return r

    def execute(self, command: list[str]) -> dict:
        result = self.request('/execute', method='POST', json={'command': command, 'shell': False}).json()
        if result.get('returncode') != 0:
            raise RuntimeError('OSWorld command failed (output omitted; may contain credentials)')
        return result

    def validate(self) -> dict:
        deadline = time.monotonic() + 180
        while True:
            try:
                platform = self.request('/platform', timeout=10).text
                png = self.request('/screenshot', timeout=20).content
                img = Image.open(io.BytesIO(png)).convert('RGB')
                spread = ImageStat.Stat(img).stddev
                if 'Linux' not in platform or img.size != (1920, 1080) or max(spread) < 5:
                    raise RuntimeError('Desktop is not ready')
                break
            except (RuntimeError, requests.RequestException, OSError):
                if time.monotonic() >= deadline:
                    raise RuntimeError('Desktop did not become ready within 180s') from None
                time.sleep(3)
        # The desktop/API and noVNC services start independently. Optional
        # smoke checks allow both to become ready within the same deadline.
        while True:
            try:
                self.request('/vnc.html', port=5910, timeout=10)
                token = self.token()
                ws_path = '/websockify' + ('?' + urlencode({'token': token}) if token else '')
                ws = websocket.create_connection('wss://' + self.host(5910) + ws_path, timeout=10)
                try:
                    banner = ws.recv()
                    if not (banner if isinstance(banner, bytes) else banner.encode()).startswith(b'RFB '):
                        raise RuntimeError('noVNC WebSocket did not return a VNC handshake')
                finally:
                    ws.close()
                break
            except (RuntimeError, requests.RequestException, websocket.WebSocketException, OSError):
                if time.monotonic() >= deadline:
                    raise RuntimeError('noVNC did not become ready within the desktop validation deadline') from None
                time.sleep(3)
        result = self.execute(['sh', '-c', 'set -eu; test "$(cat /proc/1/comm)" = systemd; test "$(stat -f -c %T /dev/shm)" = tmpfs; bytes=$(df -B1 --output=size /dev/shm | tail -n 1); test "$bytes" -ge 4294967296; printf "osworld-custom-ok %s" "$bytes"'])
        if 'osworld-custom-ok' not in result.get('output', ''):
            raise RuntimeError('Runtime check failed')
        report = {'platform': platform.strip(), 'screenshot_size': list(img.size), 'rgb_stddev': spread,
                  'pid1': 'systemd', 'shm_min_bytes': 4294967296,
                  'shm_size_bytes': int(result['output'].split()[-1]), 'shm_fs_type': 'tmpfs',
                  'novnc_websocket': 'RFB handshake passed',
                  'start_seconds': self.state.get('start_seconds'), 'tool_id': self.state['tool_id'],
                  'image': self.state.get('image'),
                  'instance_id': self.state['instance_id'], 'region': self.region,
                  'snapshot_status': self.tool().get('SnapshotStatus')}
        self.path.with_name('report.json').write_text(json.dumps(report, indent=2))
        self.path.with_name('screenshot.png').write_bytes(png)
        print(json.dumps(report, indent=2), flush=True)
        return report

    def preview(self):
        print('noVNC URL (contains an instance credential; do not share publicly):\n' + novnc_url(self.host(5910), self.token()))
        print('The interactive instance remains available for up to one hour. Run make clean when finished.')

    def claude(self):
        # Keep upload inside a private directory from its creation, not only chmod
        # after upload. The server executes as desktop user `user`.
        if not self.state.get('instance_id'):
            raise RuntimeError('No running custom instance in state. Run make custom first.')
        key = os.getenv('ANTHROPIC_API_KEY')
        if not key:
            raise ValueError('ANTHROPIC_API_KEY is required for make claude')
        self.execute(['sh', '-c', 'set -eu; claude --version; install -d -m 0700 /run/user/1000/ags-claude'])
        env = {'ANTHROPIC_API_KEY': key, 'DISABLE_AUTOUPDATER': '1'}
        if os.getenv('ANTHROPIC_BASE_URL'):
            env['ANTHROPIC_BASE_URL'] = os.environ['ANTHROPIC_BASE_URL']
        if os.getenv('ANTHROPIC_MODEL'):
            env['ANTHROPIC_MODEL'] = os.environ['ANTHROPIC_MODEL']
        for name, content in [('credentials.json', json.dumps(env)), ('launch.py',
            'import json,os\nfrom pathlib import Path\n'
            'p=Path("/run/user/1000/ags-claude/credentials.json")\n'
            'env=dict(os.environ,**json.loads(p.read_text()))\n'
            'cfg=Path.home()/".claude.json"\n'
            'd=json.loads(cfg.read_text()) if cfg.exists() else {}\n'
            'd["hasCompletedOnboarding"]=True\ncfg.write_text(json.dumps(d))\n'
            'workspace=Path.home()/"claude-workspace"\nworkspace.mkdir(exist_ok=True)\nos.chdir(workspace)\n'
            'os.execve("/usr/local/bin/claude",["claude"],env)\n')]:
            self.request('/setup/upload', method='POST', data={'file_path': '/run/user/1000/ags-claude/' + name},
                         files={'file_data': (name, content.encode(), 'application/octet-stream')})
        self.execute(['chmod', '0600', '/run/user/1000/ags-claude/credentials.json', '/run/user/1000/ags-claude/launch.py'])
        self.request('/setup/launch', method='POST', json={'command': ['gnome-terminal', '--', 'python3', '/run/user/1000/ags-claude/launch.py'], 'shell': False})
        print('Claude Code launched in the desktop terminal. No model request is sent automatically.')

    def stop(self):
        if self.state.get('instance_id'):
            try:
                self.api('StopSandboxInstance', InstanceId=self.state['instance_id'])
            except TencentCloudSDKException as exc:
                code = exc.get_code() or ''
                if not (code.startswith('ResourceNotFound') or code == 'UnsupportedOperation.SandboxInstance'):
                    raise
                rows = self.api('DescribeSandboxInstanceList', InstanceIds=[self.state['instance_id']], Limit=1).get('InstanceSet', [])
                if rows and rows[0].get('Status') not in TERMINAL_INSTANCE_STATUSES:
                    raise
            self.state.pop('instance_id', None)
            self.state.pop('start_token', None)
            self.save()

    def clean(self):
        self.stop()
        if self.state.get('create_token') and not self.state.get('tool_id'):
            raise RuntimeError('Tool creation result is unknown; retry the same command to recover its ID before cleanup.')
        if self.state.get('start_token') and not self.state.get('instance_id'):
            raise RuntimeError('Start result is unknown; state retained. Retry the same command or inspect instances before deleting the Tool.')
        if self.state.get('tool_id'):
            try:
                self.api('DeleteSandboxTool', ToolId=self.state['tool_id'])
            except TencentCloudSDKException as exc:
                if not (exc.get_code() or '').startswith('ResourceNotFound'):
                    raise
            self.state = {}
            self.save()


def main():
    load_dotenv(ROOT / '.env', override=False)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['quickstart', 'custom', 'copy', 'build', 'push', 'claude', 'snapshot', 'smoke', 'stop', 'clean'])
    p.add_argument('--state-dir', type=Path)
    p.add_argument('--cold', action='store_true', help='Create a temporary Tool without the auto-snapshot name trigger')
    args = p.parse_args()
    base = os.getenv('OSWORLD_BASE_IMAGE', '')
    custom = os.getenv('CUSTOM_IMAGE', '')
    if args.action in {'copy', 'build', 'push'}:
        if not base or not custom:
            p.error('Set OSWORLD_BASE_IMAGE and CUSTOM_IMAGE in .env')
        if '/ags-image/' in custom:
            p.error('CUSTOM_IMAGE must point to your own repository')
        if args.action == 'copy':
            subprocess.run(['docker', 'pull', '--platform=linux/amd64', base], check=True)
            source_id = subprocess.check_output(['docker', 'image', 'inspect', base, '--format', '{{.Id}}']).decode().strip()
            existing = subprocess.run(['docker', 'manifest', 'inspect', custom], capture_output=True, text=True)
            if existing.returncode == 0:
                if json.loads(existing.stdout).get('config', {}).get('digest') != source_id:
                    p.error('Destination tag already contains a different image; choose a new tag')
                print('The base image is already present in your repository.')
                return
            if not any(s in existing.stderr.lower() for s in ('manifest unknown', 'manifest_unknown', 'no such manifest', 'name_unknown')):
                p.error('Cannot check the destination tag; verify docker login and repository access')
            subprocess.run(['docker', 'tag', base, custom], check=True)
            subprocess.run(['docker', 'push', custom], check=True)
            return
        cmd = ['docker', 'push', custom] if args.action == 'push' else [
            'docker', 'build', '--platform=linux/amd64', '--build-arg', 'OSWORLD_BASE_IMAGE=' + base,
            '-f', str(ROOT / 'Dockerfile.claude-code'), '-t', custom, str(ROOT)]
        subprocess.run(cmd, check=True)
        return
    region = os.getenv('AGS_REGION', 'ap-guangzhou')
    region_dir = ROOT / '.state' / region
    state_dir = args.state_dir
    if args.action in {'custom', 'claude'} and state_dir is None:
        state_dir = region_dir / 'claude'
    if args.action == 'smoke' and state_dir is None:
        state_dir = region_dir / ('smoke-' + uuid.uuid4().hex[:12])
    d = Demo(state_dir)
    if args.action == 'stop':
        if args.state_dir is not None:
            d.stop()
        else:
            errors = []
            for target_dir in (region_dir, region_dir / 'claude'):
                if not (target_dir / 'state.json').exists():
                    continue
                obj = d if target_dir == region_dir else Demo(target_dir, region=d.region)
                if not obj.state.get('instance_id'):
                    continue
                try:
                    obj.stop()
                except Exception as exc:
                    errors.append((target_dir, exc))
            if errors:
                summary_text = '; '.join(f'{path}: {exc}' for path, exc in errors)
                raise RuntimeError(f'Stop failed for {len(errors)} state(s): {summary_text}') from errors[0][1]
    elif args.action == 'clean':
        if args.state_dir is not None:
            d.clean()
        else:
            # Clean quickstart, companion Claude Code, and smoke states in the same region.
            targets = [region_dir, region_dir / 'claude']
            if region_dir.exists():
                targets.extend(p for p in sorted(region_dir.glob('smoke-*')) if p.is_dir())
            errors = []
            for target_dir in targets:
                if not (target_dir / 'state.json').exists():
                    continue
                obj = d if target_dir == region_dir else Demo(target_dir, region=d.region)
                if not obj.state:
                    continue
                try:
                    obj.clean()
                except Exception as exc:
                    errors.append((target_dir, exc))
            if errors:
                summary_text = '; '.join(f'{path}: {exc}' for path, exc in errors)
                raise RuntimeError(f'Cleanup failed for {len(errors)} state(s): {summary_text}') from errors[0][1]
    elif args.action == 'snapshot':
        def summary(demo_obj: Demo) -> dict:
            t = demo_obj.tool()
            return {k: t.get(k) for k in ['ToolId', 'Status', 'SnapshotStatus', 'StatusReason']}

        if args.state_dir is not None:
            print(json.dumps(summary(d), indent=2))
        else:
            custom_demo = Demo(region_dir / 'claude', region=d.region)
            entries = [(label, obj) for label, obj in [('quickstart', d), ('custom', custom_demo)] if obj.state.get('tool_id')]
            if not entries:
                raise RuntimeError('No Tool found in state. Run make quickstart or make custom first.')
            if len(entries) == 1:
                print(json.dumps(summary(entries[0][1]), indent=2))
            else:
                print(json.dumps({label: summary(obj) for label, obj in entries}, indent=2))
    elif args.action == 'claude':
        d.claude()
        d.preview()
    else:
        image = custom
        if not image:
            p.error('Set CUSTOM_IMAGE to an image in your own CCR/TCR repository')
        try:
            d.create(image, cold=args.cold)
            # Do not wait for snapshot READY. AGS may cold-start while making it.
            d.start()
            if args.action == 'smoke':
                d.validate()
            else:
                d.preview()
        finally:
            if args.action == 'smoke':
                d.stop()  # Retain the Tool; it may finish its automatic snapshot.


if __name__ == '__main__':
    main()

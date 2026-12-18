import importlib.util
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location('demo', Path(__file__).parents[1] / 'scripts/demo.py')
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


def test_default_osworld1_uses_pinned_dind_release():
    root = Path(__file__).parents[1]
    expected = (
        'ccr.ccs.tencentyun.com/ags-image/osworld1-base:'
        'upstream-091f5ef1-server-0919a09-ags.2@sha256:'
        'b91a90cacd68d652d98d78cf83d16c39e191a69f18b8a866c94a5ea5b9a20f0f'
    )
    assert f'OSWORLD_BASE_IMAGE={expected}' in (root / '.env.example').read_text().splitlines()
    assert expected in (root / 'docs/image-guide.zh-CN.md').read_text()


def test_sts_session_token_is_passed_to_sdk(tmp_path, monkeypatch):
    monkeypatch.setenv('TENCENTCLOUD_SECRET_ID', 'test-id')
    monkeypatch.setenv('TENCENTCLOUD_SECRET_KEY', 'test-key')
    monkeypatch.setenv('TENCENTCLOUD_TOKEN', 'test-session-token')
    captured = []
    monkeypatch.setattr(demo.ags_client, 'AgsClient', lambda cred, *args: captured.append(cred))
    demo.Demo(tmp_path, region='ap-guangzhou')
    assert captured[0].token == 'test-session-token'


def test_preview_authenticates_page_and_websocket_without_mangling_token():
    token = 'a+b/c?d=e&f%20'
    url = demo.novnc_url('5910-example.ap-guangzhou.tencentags.com', token)
    query = parse_qs(urlsplit(url).query)
    assert query['access_token'] == [token]
    assert parse_qs(urlsplit(query['path'][0]).query)['token'] == [token]


def test_unauthenticated_preview_has_no_credential_parameters():
    q = parse_qs(urlsplit(demo.novnc_url('example.test', '')).query)
    assert q['path'] == ['websockify']
    assert 'access_token' not in q


def test_tool_does_not_bake_application_secrets(monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'must-not-be-baked')
    cfg = demo.tool_config('ccr.ccs.tencentyun.com/example/image:v1')
    assert 'must-not-be-baked' not in str(cfg)
    assert 'Env' not in cfg
    assert cfg['Command'] == ['/sbin/init']


@pytest.mark.parametrize('image,kind', [
    ('ccr.ccs.tencentyun.com/ags-image/base:v1', 'personal'),
    ('example.tencentcloudcr.com/ags-image/base:v1', 'enterprise'),
    ('registry.example/ags-image/base:v1', 'custom'),
])
def test_registry_kind_is_independent_of_public_namespace(image, kind):
    assert demo.tool_config(image)['ImageRegistryType'] == kind


def test_snapshot_status_supports_public_api_status_reason():
    assert demo.snapshot_status({'Status': 'ACTIVE', 'StatusReason': 'SnapshotStatus=BUILDING'}) == 'BUILDING'
    assert demo.snapshot_status({'SnapshotStatus': 'READY', 'StatusReason': 'old'}) == 'READY'
    assert demo.snapshot_status({'Status': 'ACTIVE', 'StatusReason': ''}) is None


def test_tool_digest_reference_is_compatible_with_snapshot_converter():
    digest = 'sha256:' + 'a' * 64
    cfg = demo.tool_config('registry.example:5000/team/image:v1@' + digest)
    assert cfg['Image'] == 'registry.example:5000/team/image@' + digest
    personal = demo.tool_config('ccr.ccs.tencentyun.com/team/image:v1@' + digest)
    assert personal['Image'] == 'ccr.ccs.tencentyun.com/team/image:v1'
    assert 'ImageDigest' not in personal


def test_failed_guest_command_is_not_reported_as_success():
    d = object.__new__(demo.Demo)
    class Response:
        def json(self):
            return {'returncode': 1, 'output': 'secret-value'}
    d.request = lambda *a, **kw: Response()
    with pytest.raises(RuntimeError) as error:
        d.execute(['false'])
    assert 'secret-value' not in str(error.value)


@pytest.mark.parametrize('actual', ['sha256:' + 'a' * 64, 'sha256:' + 'b' * 64, None])
def test_pinned_ccr_uses_direct_creation_and_verifies_saved_digest(tmp_path, actual):
    d = object.__new__(demo.Demo)
    d.state = {}
    d.path = tmp_path / 'state.json'
    calls = []
    def api(action, **params):
        calls.append(action)
        assert action == 'CreateSandboxTool'
        assert params['CustomConfiguration']['Image'] == 'ccr.ccs.tencentyun.com/team/image:v1'
        return {'ToolId': 'owned-tool'}
    d.api = api
    d.tool = lambda: {'Status': 'ACTIVE', 'CustomConfiguration': {'ImageDigest': actual}}
    image = 'ccr.ccs.tencentyun.com/team/image:v1@sha256:' + 'a' * 64
    if actual == 'sha256:' + 'a' * 64:
        d.create(image)
    else:
        with pytest.raises(RuntimeError, match='digest'):
            d.create(image)
    assert calls == ['CreateSandboxTool']
    assert d.state['tool_id'] == 'owned-tool'


def test_smoke_waits_for_novnc_without_restarting_instance(tmp_path, monkeypatch):
    d = object.__new__(demo.Demo)
    d.path = tmp_path / 'state.json'
    d.region = 'ap-shanghai'
    d.state = {'tool_id': 'tool', 'instance_id': 'instance', 'start_seconds': 0.5}
    calls = []
    def request(path, **kwargs):
        calls.append(path)
        if path == '/vnc.html' and calls.count(path) == 1:
            raise RuntimeError('OSWorld GET :5910/vnc.html: HTTP 502')
        return SimpleNamespace(text='Linux', content=b'png-fixture')
    d.request = request
    d.token = lambda: 'test-token'
    d.host = lambda port: 'localhost'
    d.execute = lambda cmd: {'output': 'osworld-custom-ok 4294967296'}
    d.tool = lambda: {'SnapshotStatus': 'READY'}
    monkeypatch.setattr(demo.Image, 'open', lambda data: SimpleNamespace(convert=lambda mode: SimpleNamespace(size=(1920,1080))))
    monkeypatch.setattr(demo.ImageStat, 'Stat', lambda img: SimpleNamespace(stddev=[20,20,20]))
    monkeypatch.setattr(demo.websocket, 'create_connection', lambda *a, **kw: SimpleNamespace(recv=lambda: b'RFB 003.008\n', close=lambda: None))
    monkeypatch.setattr(demo.time, 'sleep', lambda n: None)
    report = d.validate()
    assert calls.count('/vnc.html') == 2
    assert report['start_seconds'] == 0.5


def test_cleanup_preserves_ownership_if_stop_fails(tmp_path):
    d = object.__new__(demo.Demo)
    d.state = {'tool_id': 'owned-tool', 'instance_id': 'owned-instance'}
    d.path = tmp_path / 'state.json'
    calls = []
    def api(action, **params):
        calls.append(action)
        raise RuntimeError('temporary failure')
    d.api = api
    with pytest.raises(RuntimeError):
        d.clean()
    assert calls == ['StopSandboxInstance']
    assert d.state['instance_id'] == 'owned-instance'


def test_cleanup_does_not_delete_tool_after_ambiguous_start(tmp_path):
    d = object.__new__(demo.Demo)
    d.state = {'tool_id': 'owned-tool', 'start_token': 'retry-key'}
    d.path = tmp_path / 'state.json'
    d.api = lambda *a, **kw: pytest.fail('No deletion while start result is unknown')
    with pytest.raises(RuntimeError, match='unknown'):
        d.clean()
    assert d.state['start_token'] == 'retry-key'


@pytest.mark.parametrize('action', ['quickstart', 'custom'])
def test_interactive_start_does_not_force_optional_checks(monkeypatch, action):
    calls = []
    class Stub:
        def __init__(self, *a, **kw): pass
        def create(self, image, **kw):
            assert image == 'registry.example/custom:v1'
            calls.append('create')
        def start(self): calls.append('start')
        def preview(self): calls.append('preview')
        def validate(self): pytest.fail('Interactive validation must be optional')
    monkeypatch.setattr(demo, 'Demo', Stub)
    monkeypatch.setattr(demo, 'load_dotenv', lambda *a, **kw: None)
    monkeypatch.setenv('OSWORLD_BASE_IMAGE', 'registry.example/base:v1')
    monkeypatch.setenv('CUSTOM_IMAGE', 'registry.example/custom:v1')
    monkeypatch.setattr('sys.argv', ['demo.py', action])
    demo.main()
    assert calls == ['create', 'start', 'preview']


@pytest.mark.parametrize('action', ['quickstart', 'custom', 'smoke'])
def test_runtime_requires_customer_image_even_when_base_is_set(monkeypatch, action):
    monkeypatch.setattr(demo, 'load_dotenv', lambda *a, **kw: None)
    monkeypatch.setattr(demo, 'Demo', lambda *a, **kw: SimpleNamespace())
    monkeypatch.setenv('OSWORLD_BASE_IMAGE', 'ccr.ccs.tencentyun.com/ags-image/base:v1')
    monkeypatch.delenv('CUSTOM_IMAGE', raising=False)
    monkeypatch.setattr('sys.argv', ['demo.py', action])
    with pytest.raises(SystemExit) as error:
        demo.main()
    assert error.value.code == 2


@pytest.mark.parametrize('destination', ['missing', 'matching', 'different'])
def test_copy_preserves_contents_and_does_not_overwrite_other_image(monkeypatch, destination):
    base = 'ccr.ccs.tencentyun.com/ags-image/base:v1'
    target = 'ccr.ccs.tencentyun.com/example/base:v1'
    source_id = 'sha256:' + 'a' * 64
    calls = []
    def run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[:3] == ['docker', 'manifest', 'inspect']:
            return SimpleNamespace(returncode=1 if destination == 'missing' else 0,
                stderr='manifest unknown' if destination == 'missing' else '',
                stdout=demo.json.dumps({'config': {'digest': source_id if destination == 'matching' else 'other'}}))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(demo.subprocess, 'run', run)
    monkeypatch.setattr(demo.subprocess, 'check_output', lambda *a, **kw: source_id.encode())
    monkeypatch.setattr(demo, 'load_dotenv', lambda *a, **kw: None)
    monkeypatch.setattr(demo, 'Demo', lambda *a, **kw: pytest.fail('Copy must not create AGS resources'))
    monkeypatch.setenv('OSWORLD_BASE_IMAGE', base)
    monkeypatch.setenv('CUSTOM_IMAGE', target)
    monkeypatch.setattr('sys.argv', ['demo.py', 'copy'])
    if destination == 'different':
        with pytest.raises(SystemExit): demo.main()
    else:
        demo.main()
    assert calls[0] == ['docker', 'pull', '--platform=linux/amd64', base]
    assert (['docker', 'push', target] in calls) == (destination == 'missing')
    if destination == 'missing': assert ['docker', 'tag', base, target] in calls


def test_tool_creation_reuses_idempotency_key_after_timeout(tmp_path):
    d = object.__new__(demo.Demo)
    d.state = {}
    d.path = tmp_path / 'state.json'
    tokens = []
    def api(action, **params):
        assert action == 'CreateSandboxTool'
        tokens.append(params['ClientToken'])
        raise demo.TencentCloudSDKException('RequestTimeout', 'timeout', 'request-id')
    d.api = api
    for _ in range(2):
        with pytest.raises(demo.TencentCloudSDKException):
            d.create('ccr.ccs.tencentyun.com/ags-image/example:v1')
    assert tokens[0] == tokens[1]
    assert d.path.exists()
    with pytest.raises(RuntimeError, match='unknown'):
        d.clean()


def test_expired_instance_is_replaced_with_new_start_token(tmp_path):
    d = object.__new__(demo.Demo)
    d.state = {'tool_id': 'tool', 'instance_id': 'expired', 'start_token': 'old'}
    d.path = tmp_path / 'state.json'
    def api(action, **params):
        if action == 'DescribeSandboxInstanceList':
            return {'InstanceSet': []}
        assert action == 'StartSandboxInstance'
        assert params['ClientToken'] != 'old'
        return {'Instance': {'InstanceId': 'new'}}
    d.api = api
    d.start()
    assert d.state['instance_id'] == 'new'


def test_snapshot_handles_custom_only_and_both_states(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(demo, 'ROOT', tmp_path)
    monkeypatch.setattr(demo, 'load_dotenv', lambda *a, **kw: None)
    monkeypatch.setenv('AGS_REGION', 'ap-guangzhou')
    region_dir = tmp_path / '.state' / 'ap-guangzhou'
    (region_dir / 'claude').mkdir(parents=True)
    (region_dir / 'claude' / 'state.json').write_text('{"tool_id": "tool-custom"}\n')

    class Stub:
        def __init__(self, state_dir=None, region=None):
            path = (state_dir or region_dir) / 'state.json'
            self.region = region or 'ap-guangzhou'
            self.state = demo.json.loads(path.read_text()) if path.exists() else {}

        def tool(self):
            return {'ToolId': self.state['tool_id'], 'Status': 'ACTIVE',
                    'SnapshotStatus': 'READY', 'StatusReason': ''}

    monkeypatch.setattr(demo, 'Demo', Stub)
    monkeypatch.setattr('sys.argv', ['demo.py', 'snapshot'])
    demo.main()
    single = demo.json.loads(capsys.readouterr().out)
    assert single['ToolId'] == 'tool-custom'

    (region_dir / 'state.json').write_text('{"tool_id": "tool-quick"}\n')
    demo.main()
    both = demo.json.loads(capsys.readouterr().out)
    assert both['quickstart']['ToolId'] == 'tool-quick'
    assert both['custom']['ToolId'] == 'tool-custom'


def test_clean_removes_quickstart_custom_and_smoke_states(tmp_path, monkeypatch):
    monkeypatch.setattr(demo, 'ROOT', tmp_path)
    monkeypatch.setattr(demo, 'load_dotenv', lambda *a, **kw: None)
    monkeypatch.setenv('AGS_REGION', 'ap-guangzhou')
    region_dir = tmp_path / '.state' / 'ap-guangzhou'
    (region_dir / 'claude').mkdir(parents=True)
    (region_dir / 'smoke-abc123').mkdir(parents=True)
    (region_dir / 'smoke-empty').mkdir(parents=True)
    (region_dir / 'state.json').write_text('{"tool_id": "t-quick"}\n')
    (region_dir / 'claude' / 'state.json').write_text('{"tool_id": "t-custom"}\n')
    (region_dir / 'smoke-abc123' / 'state.json').write_text('{"tool_id": "t-smoke"}\n')
    (region_dir / 'smoke-empty' / 'state.json').write_text('{}\n')
    cleaned = []

    class Stub:
        def __init__(self, state_dir=None, region=None):
            self.region = region or 'ap-guangzhou'
            self.state_dir = state_dir or region_dir
            sf = self.state_dir / 'state.json'
            self.state = demo.json.loads(sf.read_text()) if sf.exists() else {}

        def clean(self):
            cleaned.append(self.state_dir)

    monkeypatch.setattr(demo, 'Demo', Stub)
    monkeypatch.setattr('sys.argv', ['demo.py', 'clean'])
    demo.main()
    assert cleaned == [region_dir, region_dir / 'claude', region_dir / 'smoke-abc123']


def test_clean_continues_remaining_states_after_single_dir_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(demo, 'ROOT', tmp_path)
    monkeypatch.setattr(demo, 'load_dotenv', lambda *a, **kw: None)
    monkeypatch.setenv('AGS_REGION', 'ap-guangzhou')
    region_dir = tmp_path / '.state' / 'ap-guangzhou'
    (region_dir / 'claude').mkdir(parents=True)
    (region_dir / 'smoke-ok').mkdir(parents=True)
    (region_dir / 'state.json').write_text('{"tool_id": "t-fail"}\n')
    (region_dir / 'claude' / 'state.json').write_text('{"tool_id": "t-custom"}\n')
    (region_dir / 'smoke-ok' / 'state.json').write_text('{"tool_id": "t-smoke"}\n')
    cleaned = []

    class Stub:
        def __init__(self, state_dir=None, region=None):
            self.region = region or 'ap-guangzhou'
            self.state_dir = state_dir or region_dir
            sf = self.state_dir / 'state.json'
            self.state = demo.json.loads(sf.read_text()) if sf.exists() else {}

        def clean(self):
            cleaned.append(self.state_dir)
            if self.state_dir == region_dir:
                raise RuntimeError('transient failure')

    monkeypatch.setattr(demo, 'Demo', Stub)
    monkeypatch.setattr('sys.argv', ['demo.py', 'clean'])
    with pytest.raises(RuntimeError, match='Cleanup failed for 1 state'):
        demo.main()
    assert cleaned == [region_dir, region_dir / 'claude', region_dir / 'smoke-ok']


def test_stop_action_stops_instances_without_deleting_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(demo, 'ROOT', tmp_path)
    monkeypatch.setattr(demo, 'load_dotenv', lambda *a, **kw: None)
    monkeypatch.setenv('AGS_REGION', 'ap-guangzhou')
    region_dir = tmp_path / '.state' / 'ap-guangzhou'
    (region_dir / 'claude').mkdir(parents=True)
    (region_dir / 'state.json').write_text('{"tool_id": "t1", "instance_id": "i1"}\n')
    (region_dir / 'claude' / 'state.json').write_text('{"tool_id": "t2", "instance_id": "i2"}\n')
    stopped = []

    class Stub:
        def __init__(self, state_dir=None, region=None):
            self.region = region or 'ap-guangzhou'
            self.state_dir = state_dir or region_dir
            sf = self.state_dir / 'state.json'
            self.state = demo.json.loads(sf.read_text()) if sf.exists() else {}

        def stop(self):
            stopped.append(self.state_dir)

        def clean(self):
            pytest.fail('stop must not delete tools')

    monkeypatch.setattr(demo, 'Demo', Stub)
    monkeypatch.setattr('sys.argv', ['demo.py', 'stop'])
    demo.main()
    assert stopped == [region_dir, region_dir / 'claude']


def test_clean_succeeds_when_instance_already_stopped(tmp_path):
    d = object.__new__(demo.Demo)
    d.state = {'tool_id': 'owned-tool', 'instance_id': 'expired-inst'}
    d.path = tmp_path / 'state.json'
    calls = []

    def api(action, **params):
        calls.append(action)
        if action == 'StopSandboxInstance':
            raise demo.TencentCloudSDKException('UnsupportedOperation.SandboxInstance', 'already stopped', 'req-1')
        if action == 'DescribeSandboxInstanceList':
            return {'InstanceSet': [{'InstanceId': 'expired-inst', 'Status': 'STOPPED'}]}
        if action == 'DeleteSandboxTool':
            return {}
        raise AssertionError(f'Unexpected action: {action}')

    d.api = api
    d.clean()
    assert calls == ['StopSandboxInstance', 'DescribeSandboxInstanceList', 'DeleteSandboxTool']
    assert d.state == {}


def test_stop_raises_when_instance_is_in_non_terminal_state(tmp_path):
    d = object.__new__(demo.Demo)
    d.state = {'tool_id': 'owned-tool', 'instance_id': 'starting-inst'}
    d.path = tmp_path / 'state.json'

    def api(action, **params):
        if action == 'StopSandboxInstance':
            raise demo.TencentCloudSDKException('UnsupportedOperation.SandboxInstance', 'not stoppable yet', 'req-1')
        if action == 'DescribeSandboxInstanceList':
            return {'InstanceSet': [{'InstanceId': 'starting-inst', 'Status': 'STARTING'}]}
        raise AssertionError(f'Unexpected action: {action}')

    d.api = api
    with pytest.raises(demo.TencentCloudSDKException):
        d.stop()
    assert d.state['instance_id'] == 'starting-inst'


def test_clean_is_idempotent_when_tool_already_deleted(tmp_path):
    d = object.__new__(demo.Demo)
    d.state = {'tool_id': 'deleted-tool'}
    d.path = tmp_path / 'state.json'

    def api(action, **params):
        assert action == 'DeleteSandboxTool'
        raise demo.TencentCloudSDKException('ResourceNotFound.SandboxTool', 'not found', 'req-2')

    d.api = api
    d.clean()
    assert d.state == {}


def test_definitive_create_rejection_clears_pending_state_for_retry_and_clean(tmp_path):
    d = object.__new__(demo.Demo)
    d.state = {}
    d.path = tmp_path / 'state.json'

    def failing_api(action, **params):
        assert action == 'CreateSandboxTool'
        raise demo.TencentCloudSDKException('InvalidParameterValue', 'bad image', 'req-3')

    d.api = failing_api
    with pytest.raises(demo.TencentCloudSDKException):
        d.create('ccr.ccs.tencentyun.com/team/typo:v1')
    assert d.state == {}

    # clean() must not deadlock after a definitive CreateSandboxTool rejection.
    d.clean()

    # Switching to the fixed image in .env must succeed without manual .state deletion.
    def succeeding_api(action, **params):
        if action == 'CreateSandboxTool':
            return {'ToolId': 'new-tool'}
        raise AssertionError(f'Unexpected action: {action}')

    d.api = succeeding_api
    d.tool = lambda: {'Status': 'ACTIVE'}
    d.create('ccr.ccs.tencentyun.com/team/fixed:v1')
    assert d.state['tool_id'] == 'new-tool'
    assert d.state['image'] == 'ccr.ccs.tencentyun.com/team/fixed:v1'


def test_definitive_start_rejection_clears_start_token_allowing_clean(tmp_path):
    d = object.__new__(demo.Demo)
    d.state = {'tool_id': 'owned-tool'}
    d.path = tmp_path / 'state.json'
    deleted = []

    def api(action, **params):
        if action == 'StartSandboxInstance':
            raise demo.TencentCloudSDKException('LimitExceeded', 'quota exceeded', 'req-4')
        if action == 'DeleteSandboxTool':
            deleted.append(params['ToolId'])
            return {}
        raise AssertionError(f'Unexpected action: {action}')

    d.api = api
    with pytest.raises(demo.TencentCloudSDKException):
        d.start()
    assert 'start_token' not in d.state
    assert d.state['last_start_error'] == {'code': 'LimitExceeded', 'request_id': 'req-4'}

    d.clean()
    assert deleted == ['owned-tool']
    assert d.state == {}


def test_claude_requires_running_instance_and_checks_binary_with_errexit(tmp_path, monkeypatch):
    d = object.__new__(demo.Demo)
    d.state = {}
    d.path = tmp_path / 'state.json'
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    with pytest.raises(RuntimeError, match='make custom'):
        d.claude()

    d.state = {'instance_id': 'inst-1'}
    commands = []
    uploaded = []

    def fake_execute(cmd):
        commands.append(cmd)
        raise RuntimeError('OSWorld command failed')

    d.execute = fake_execute
    d.request = lambda *a, **kw: uploaded.append((a, kw))
    with pytest.raises(RuntimeError, match='OSWorld command failed'):
        d.claude()
    assert commands == [['sh', '-c', 'set -eu; claude --version; install -d -m 0700 /run/user/1000/ags-claude']]
    assert uploaded == []

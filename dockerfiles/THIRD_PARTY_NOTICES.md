# Third-Party Notices

## E2B Code Interpreter

Portions of the following directories are derived from the E2B Code Interpreter
template:

- `sandbox-code/template/`
- `sandbox-aio/template/`

Upstream project: https://github.com/e2b-dev/code-interpreter

License: Apache License 2.0

The derived files have been modified for Tencent Cloud AGS sandbox image
examples, including runtime configuration, dependencies, service wiring, and
image build layout.

The Code and AIO Dockerfiles adapt the upstream
[template definition](https://github.com/e2b-dev/code-interpreter/blob/c6b195352184b8b1b60909e77036198348e242a2/template/template.py).
Both images reuse the [server and kernel configuration](https://github.com/e2b-dev/code-interpreter/tree/c6b195352184b8b1b60909e77036198348e242a2/template)
with changes in `messaging.py` for JavaScript, TypeScript and Bash working
directories based on [upstream changes](https://github.com/e2b-dev/code-interpreter/blob/c1a7abf342a3051c959cb86a4bf4d2ec15a50a69/template/server/messaging.py).
Both images pin `e2b_charts==0.0.4`, `bash_kernel==0.10.0` and
[IJavascript](https://github.com/e2b-dev/ijavascript/tree/79cb7d56dcfe0df9ff55eff0ca4dc920a6dcc361).
Both `template/requirements.txt` files add SQLAlchemy and PyArrow.
See the [Apache 2.0 license](../LICENSE-Agent%20Sandbox%20Cookbook.txt).

## envd

The three sandbox images copy the `envd` binary from the AGS
`ags-image/envd:v0.2.11` image. See the repository's
[envd 0.2.11 directory](../utils/envd/versions/0.2.11/).

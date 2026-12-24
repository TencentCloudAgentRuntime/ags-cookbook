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

The server sources under both `template/server/` directories match
[E2B Code Interpreter at c6b1953](https://github.com/e2b-dev/code-interpreter/tree/c6b195352184b8b1b60909e77036198348e242a2/template).
This is a comparison reference. The AGS examples also reuse kernel configuration
and startup scripts. Both `template/requirements.txt` files add SQLAlchemy and
PyArrow. See the [Apache 2.0 license](../LICENSE-Agent%20Sandbox%20Cookbook.txt).

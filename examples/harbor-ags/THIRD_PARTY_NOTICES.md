# Third-party notices

This example is licensed under Apache-2.0. The full license is in `LICENSE`.
Copyright (C) 2026 Tencent applies to the AGS integration and its modifications,
not to the upstream Harbor project or its other contributors' work.

## Harbor

- Project: https://github.com/harbor-framework/harbor
- License: Apache-2.0
- Pinned upstream revision: `a215bfa03ccc026d22a0f11d5d6c51a8a46f0510`
- Original authors and attribution: see the upstream source, `pyproject.toml`,
  `CITATION.cff`, and Git history at that revision.
- License: https://github.com/harbor-framework/harbor/blob/a215bfa03ccc026d22a0f11d5d6c51a8a46f0510/LICENSE

Harbor is installed as a dependency. Its repository and Git history are not
vendored here. The original AGS integration was developed against Harbor in a
fork (integration revision `58c33defab1bdff2f2f255ef5a5d7c89c70df08c`).
The three provider modules and their tests were moved into this package.
Imports, environment type identification, and factory tests were changed to
use Harbor's external-provider interface. The smoke task was also retained.
The options annotation was adapted for current type checking, and the minimum
instance timeout was aligned with the Cloud API's 300-second minimum.
Sandbox cleanup was hardened so a local envd connection-close failure does not
prevent the Cloud API stop request, with regression tests for cleanup and retry.
The image builder now preserves task Dockerfiles and reuses prebuilt images
unchanged. envd is supplied through an Image Volume; command defaults use the
main image OCI identity and working directory. The pinned Harbor distribution
has no root `NOTICE` file.

## Runtime dependencies

Dependencies retain their own licenses and copyright notices. `uv.lock`
records the resolved dependency versions and sources. These packages are
installed, not copied into this source directory:

| Dependency | License | Attribution in the installed distribution |
| --- | --- | --- |
| Tencent Cloud Python AGS SDK and common SDK | Apache-2.0 | Copyright (c) 2017-2025 Tencent. All Rights Reserved. |
| HTTPX | BSD-3-Clause | Copyright © 2019, Encode OSS Ltd. All rights reserved. |
| Pydantic | MIT | Copyright (c) 2017 to present Pydantic Services Inc. and individual contributors. |

Preserve their full distribution notices, and those of transitive dependencies,
when redistributing a bundled environment. This table does not replace their
license texts or relicense them under Apache-2.0.

## Container images and benchmark data

The provider mounts a separately supplied envd `0.5.14-oci` Image Volume.
The existing `examples/envd-oci-env/Dockerfile.envd-volume` recipe builds it
from `utils/envd/versions/0.5.14-oci`. This package does not copy those sources
or include an envd binary or container image. envd is not injected into task
images. When publishing the volume or task images, preserve the applicable
envd and base-image notices and meet their respective redistribution terms.

Terminal-Bench tasks are downloaded separately from
https://github.com/laude-institute/terminal-bench-2 at the revision recorded in
`scripts/terminal_bench.py`. No benchmark task source or dataset is included
in this example. Keep the upstream license and any task-specific notices with
downloaded or redistributed benchmark content.

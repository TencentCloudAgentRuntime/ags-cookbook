#!/bin/bash
set -eu
if grep -qxF 'hello from AGS' /tmp/harbor-ags-smoke.txt; then
    printf '1\n' > /logs/verifier/reward.txt
else
    printf '0\n' > /logs/verifier/reward.txt
fi

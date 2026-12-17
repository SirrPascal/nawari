#!/bin/bash
set -euo pipefail
[[ $# == 3 ]]
cd /usr/local/lib/nawari-delivery
exec /usr/bin/env -i PATH=/usr/bin:/bin HOME=/nonexistent /usr/bin/python3 -B -s -S -m scripts.deploy.production "$@"

#!/usr/bin/env bash
# Fetches the archive of UCI dataset 447, checks it and builds the data file of hyd_1.
set -euo pipefail
cd "$(dirname "$0")/../.."
python -m CausalDiagnosis datasets download hyd_1 --download

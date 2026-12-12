#!/usr/bin/env bash
# Times the optimized diagnosis server on the episodes of run_baseline.sh and compares the answers byte by byte.
set -euo pipefail
cd "$(dirname "$0")/../.."
python CausalDiagnosis/scripts/time_mcp_server.py optimized 4f5b348d106f40bc63ec31daa2f396962ff94ff1 --against baseline

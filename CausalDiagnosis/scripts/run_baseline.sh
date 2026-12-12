#!/usr/bin/env bash
# Times the diagnosis server before the optimization, on episodes that need no model.
set -euo pipefail
cd "$(dirname "$0")/../.."
python CausalDiagnosis/scripts/time_mcp_server.py baseline 56bc47bfd3970cb750599f9dcbba6cabd3f8d3f6

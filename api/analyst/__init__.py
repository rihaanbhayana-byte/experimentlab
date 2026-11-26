"""Skeptic AI analyst (Phase 5, D-031 to D-037).

The LLM never computes a number. It reads read-only tool outputs (`analyst.tools`) and
writes a structured, cited interpretation. Code then checks the output:
`analyst.trace` (every number traces to a tool output) and `analyst.rails` (verdict and
labelling rules). An output that fails is regenerated once, then flagged.
"""

from analyst.providers import AnalystUnavailableError, Provider, ProviderError, build_providers
from analyst.runner import AnalystRun, run_job

__all__ = [
    "AnalystRun",
    "AnalystUnavailableError",
    "Provider",
    "ProviderError",
    "build_providers",
    "run_job",
]

#!/usr/bin/env python3
"""Run the iavf MAC retry cases and all v4 source-extraction regressions."""
from pathlib import Path
import runpy


if __name__ == '__main__':
    script = Path(__file__).resolve()
    run_suites = runpy.run_path(str(script.with_name('check-v4-regressions.py')))['main']
    raise SystemExit(run_suites(
        additional_suites=[('primary-retry', 'check-mac-add-retry.py')],
        additional_sources=[script],
        label='v5',
        description=__doc__,
    ))

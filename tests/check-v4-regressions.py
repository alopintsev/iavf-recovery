#!/usr/bin/env python3
"""Run all iavf v4 source-extraction regressions and keep reproducible receipts."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


HERE = Path(__file__).resolve().parent
DRIVER = 'drivers/net/ethernet/intel/iavf/iavf_main.c'


def main(additional_suites=(), additional_sources=(), label='v4', description=__doc__):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('--kernel-context', type=Path, required=True)
    parser.add_argument('--work-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--label', default=label, help='prefix for C files and JSON reports')
    parser.add_argument('--revision', help='read sources from this exact Git revision')
    parser.add_argument('--cc', default='cc')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', args.label):
        parser.error('--label must be a filename prefix')

    root = args.kernel_context.resolve()
    work = args.work_dir.resolve()
    output = args.output_dir.resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    main_source = root / DRIVER
    revision_args = ['--revision', args.revision] if args.revision else []
    if args.revision:
        main_source = work / f'{args.label}-iavf_main.c'
        main_source.write_bytes(subprocess.check_output(
            ['git', '-C', root, 'show', f'{args.revision}:{DRIVER}']))

    source_args = ['--kernel-context', str(root), *revision_args]
    suites = [
        ('mac-and-retry', 'check-v3-regressions.py', source_args),
        ('irq', 'check-irq-affinity.py', [*source_args, '--sanitizers']),
        ('finish', 'check-finish-config.py', [str(main_source), '--sanitizers']),
        ('stale', 'check-stale-mac-add.py', [*source_args, '--sanitizers']),
    ]
    suites.extend((key, script, source_args) for key, script in additional_suites)
    results = {}
    summary = output / f'{args.label}-summary.json'
    summary.unlink(missing_ok=True)
    for key, script, options in suites:
        report_path = output / f'{args.label}-{key}.json'
        report_path.unlink(missing_ok=True)
        command = [sys.executable, str(HERE / script), *options, '--cc', args.cc,
                   '--keep-c', str(work / f'{args.label}-{key}.c'),
                   '--json', str(report_path)]
        result = subprocess.run(command, capture_output=True, text=True)
        print(f'[{key}]')
        print(result.stdout, end='')
        print(result.stderr, end='', file=sys.stderr)
        report = json.loads(report_path.read_text()) if report_path.is_file() else {}
        diagnostics = report.get('stderr') or result.stderr
        results[key] = {
            'command': command, 'report': report_path.name if report else None,
            'passes': len(re.findall(r'^PASS ', report.get('stdout', ''), re.M)),
            'failures': len(re.findall(r'^FAIL ', report.get('stdout', ''), re.M)),
            'returncode': result.returncode, 'diagnostics': diagnostics,
            'passed': bool(report) and result.returncode == 0 and not diagnostics,
        }

    sources = [Path(__file__), HERE / 'kernel_stubs.py', *additional_sources,
               *(HERE / script for _, script, _ in suites)]
    passed = all(result['passed'] for result in results.values())
    report = {
        'revision': args.revision or 'working tree',
        'kernel_context': str(root),
        'sanitizers': 'AddressSanitizer and UndefinedBehaviorSanitizer',
        'harness_sha256': {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                           for path in sources},
        'passes': sum(result['passes'] for result in results.values()),
        'failures': sum(result['failures'] for result in results.values()),
        'passed': passed,
        'suites': results,
    }
    summary.write_text(json.dumps(report, indent=2) + '\n')
    print(f"{report['passes']} passed, {report['failures']} failed. Report {summary}")
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())

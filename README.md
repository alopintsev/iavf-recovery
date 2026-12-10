# iavf queue recovery after a failed VF reset

After Admin Queue initialization fails during a VF reset, the registered
interface can retain `IFF_UP` after subsequent initialization while its data
queues stay closed. This proposed Linux `iavf` patch restarts those queues and
uses the watchdog to retry failed preparation and startup. It restores current
primary, unicast and multicast MAC filters and preserves pending deletes.

## Current candidate v4

- [Patch v4](patches/v4/0001-iavf-restore-queues-after-failed-VF-reset.patch)
- [Source regression runner](tests/check-v4-regressions.py)
- [Validation results, source hashes and limits](docs/validation-v4.md)

The patch is based on net `be528d59ee51e34b1df4fafee5b4cb871831223c`.
The tested source snapshot is `fc48da29e7ac8ca4749b4d885abbe1d1cfd68be9`.

V4 binds each NAPI instance to its traffic IRQ after `request_irq()` succeeds.
After a failed queue start, both the watchdog and the finish worker honor a
2000 ms retry interval. A local MAC ADD send failure re-arms ADD only for
eligible filters from the unsent batch. The queue interval applies to queue
recovery. MAC ADD retries can still follow other Admin Queue work.

## Run the C regressions

Use Python 3, Git and a GNU C11-capable compiler with AddressSanitizer and
UndefinedBehaviorSanitizer support. The tests compile extracted source with
userspace stubs and run without root. Run from this repository's root with an
unused `../linux-net-v4` path.

```sh
patch_repo=$PWD
base=be528d59ee51e34b1df4fafee5b4cb871831223c
git init ../linux-net-v4
git -C ../linux-net-v4 remote add origin \
  https://git.kernel.org/pub/scm/linux/kernel/git/netdev/net.git
git -C ../linux-net-v4 fetch --depth 1 origin "$base"
git -C ../linux-net-v4 checkout --detach FETCH_HEAD
git -C ../linux-net-v4 am \
  "$patch_repo/patches/v4/0001-iavf-restore-queues-after-failed-VF-reset.patch"

scratch=$(mktemp -d)
python3 tests/check-v4-regressions.py \
  --kernel-context ../linux-net-v4 --revision HEAD \
  --work-dir "$scratch/c" --output-dir "$scratch/reports"
```

The expected result is 104 passes with no sanitizer diagnostics. The runner
saves generated C, individual suite results and `v4-summary.json`. Use `--cc`
to select a compiler. Omit `--revision` to test the kernel working tree.

## Validation through 10 December 2026

The native net source passed 104 source-extraction cases and iavf-only builds
with two x86 configurations. The tested Ubuntu 7.0.0-38-generic backport passed
34 source-extraction cases and the module ABI checks. In an Intel X722 VF lab
A/B, the backport recovered carrier and IPv6 traffic after an injected
post-reset Admin Queue initialization failure. The baseline stayed without
carrier during the 30-second observation window.

A follow-up 15 hours and 11 minutes after A/B found the same boot still running
the temporarily loaded clean Ubuntu backport, with carrier, increasing traffic
counters, zero checked error/drop counters and no new matching kernel journal
messages. The snapshot and journal provide evidence at that observation point.
See the [v4 validation record](docs/validation-v4.md) for what each check covers.

## Historical files

- [V3 patch](patches/v3/0001-iavf-restore-queues-after-failed-VF-reset.patch),
  [validation](docs/validation-v3.md) and [frozen tests](tests/v3/README.md).
- [V2 patch](patches/v2/0001-iavf-restore-queues-after-failed-VF-reset.patch),
  [validation](docs/validation-v2.md) and [frozen tests](tests/v2/).
- [Lab hook and hardware test instructions](lab/README.md). The one-shot lab
  hook is separate from the proposed fix.

The root `0001-iavf-reset-fault-injection.patch`,
`0002-iavf-restore-queues-after-reinit.patch`, `check-iavf-finish-config.py` and
`iavf-reset-regression.py` are the original v1 work. The original hook uses
kernel function error injection. The later lab hook uses a one-shot module
parameter.

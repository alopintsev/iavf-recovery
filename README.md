# iavf queue recovery after a failed VF reset

This repository contains a proposed Linux `iavf` fix and its regression tools.
After Admin Queue initialization fails during a VF reset, the registered
interface can retain `IFF_UP` after subsequent initialization while its data
queues stay closed. The patch restarts those queues and retries failed
preparation through the existing watchdog.

## Current candidate: v2

- [Upstream patch v2](patches/v2/0001-iavf-restore-queues-after-failed-VF-reset.patch)
- [MAC recovery regressions: 39 C cases](tests/check-mac-recovery.py)
- [Finish-config regressions: 10 C cases](tests/check-finish-config.py)
- [Lab-only hook and hardware test](lab/README.md)
- [Validation results and limits](docs/validation-v2.md)

Base: net `0d39bf81267861742b80d5f1c52e8a63e9ca0ca1`.
Patched `iavf_main.c` SHA-256:
`e134c567c8f18cdc9f98e096b7f94cbdb3f66c7716a53b590ac7c496d2ac20ce`.

This corrected v2 preserves pending MAC DEL, cancels stale unsent ADD and
rearms current additions. Primary/UC/MC preparation finishes before queue
resources are allocated; an allocation error leaves the adapter DOWN for retry.
It also retries a restart skipped before resume attaches the netdev, serializes
resume reset intent, and gives partial traffic-IRQ unwind one owner.

Scope is queue recovery and current primary/UC/MC replay. Complete restoration
of VLAN, ADq, cloud or FDIR configuration is not promised. The original PF reset
trigger is unknown. V2 is prepared for upstream review; this repository does
not imply upstream acceptance or public submission of v2. The lab hook is
separate and is not part of the upstream fix.

## Run the C regressions

Use Python 3 and a host C compiler with GNU C11 support. For `--sanitizers`, the
compiler/runtime must provide AddressSanitizer and UndefinedBehaviorSanitizer.
These checks compile extracted source with stubs; they do not load modules,
change an interface or require root.

Obtain a net source checkout at the pinned base, then apply the patch:

```sh
patches=$PWD
base=0d39bf81267861742b80d5f1c52e8a63e9ca0ca1
git init ../linux-net
git -C ../linux-net remote add origin \
  https://git.kernel.org/pub/scm/linux/kernel/git/netdev/net.git
git -C ../linux-net fetch --depth 1 origin "$base"
git -C ../linux-net checkout --detach FETCH_HEAD
driver=../linux-net/drivers/net/ethernet/intel/iavf/iavf_main.c

# Baseline: seven PASS and three FAIL, exit 1.
python3 tests/check-finish-config.py "$driver"

git -C ../linux-net am \
  "$patches/patches/v2/0001-iavf-restore-queues-after-failed-VF-reset.patch"

# Patched: 10 PASS, then 39 PASS, both exit 0.
python3 tests/check-finish-config.py "$driver"
python3 tests/check-mac-recovery.py "$driver" \
  --kernel-context ../linux-net --sanitizers
```

The MAC suite reads driver functions from `source` and the unchanged
`net/core/dev_addr_lists.c` and `iavf_virtchnl.c` from `--kernel-context`.
Its PF, allocator, locking, scheduler and hardware surfaces use stand-ins.
It checks control flow, outgoing address records, partial preparation, retry
and resource ownership; it does not prove kernel locking or hardware behavior.
`--keep-c FILE` saves generated C; `--json FILE` saves results.

## Validation status, 6 December 2026

The final candidate passes all 39 MAC/retry cases and the ten finish-config
cases. Current-net driver builds pass under x86 allmodconfig and allyesconfig.
Matching Ubuntu clean/lab modules compile and match kernel symbol CRCs.
Hardware A/B on an Intel X722 VF recovers after an injected post-reset AQ -53
with the fix; the baseline stays without carrier for the 30-second observation
window. The clean corrected backport then ran under normal traffic for 14h52m
without new iavf/kernel warning messages or error/drop counters.

See [the validation record](docs/validation-v2.md) for what was tested and what
was not. The current-net kernel was not booted. Kernel networking selftests,
lockdep and real MAC-allocation failure injection were not run.

## Historical v1 files

The root `0001-iavf-reset-fault-injection.patch`,
`0002-iavf-restore-queues-after-reinit.patch`, `check-iavf-finish-config.py` and
`iavf-reset-regression.py` are the original v1 work and remain for history.
The old hook uses kernel function error injection; the current tested hook in
`lab/` uses a one-shot module parameter. Use `patches/v2/` and `tests/` for the
current candidate.

# iavf queue recovery after a failed VF reset

This repository contains a proposed Linux `iavf` fix and its regression tools.
After Admin Queue initialization fails during a VF reset, the registered
interface can retain `IFF_UP` after subsequent initialization while its data
queues stay closed. The patch restarts those queues and retries failed
preparation through the existing watchdog.

## Current candidate: v3

- [Patch v3](patches/v3/0001-iavf-restore-queues-after-failed-VF-reset.patch)
- [Recovery regressions: 63 C cases](tests/check-v3-regressions.py)
- [Finish-config regressions: 10 C cases](tests/check-finish-config.py)
- [Stale MAC ADD regression](tests/check-stale-mac-add.py) and [IRQ-affinity regression](tests/check-irq-affinity.py)
- [Validation results and limits](docs/validation-v3.md)

Base: net `be528d59ee51e34b1df4fafee5b4cb871831223c`.
The final source snapshot is `72d383ac67a5fe991295ea05af8d20373bd05859`;
apply the supplied patch to the base to reproduce it.

V3 prepares current primary/UC/MC addresses before allocating queues, preserves
pending MAC DEL, and retries failed preparation and queue startup. It retries
a restart skipped before resume attaches the netdev, serializes resume reset
intent, and gives partial traffic-IRQ unwind one owner. The final corrections
exclude pending-delete filters from both MAC ADD loops and detach the NAPI IRQ
notifier before freeing each acquired IRQ during a partial request failure.

Recovery uses the existing periodic watchdog: retries have no attempt limit or
exponential backoff, use the idle 2000 ms interval, and rate-limit
restart/recovery and ADD-send messages. Other existing allocation and IRQ diagnostics can repeat on each
retry. This does not put a time bound on all work performed under RTNL.

Scope is queue recovery and current primary/UC/MC replay. Complete restoration
of VLAN, ADq, cloud or FDIR configuration is not promised. The original PF reset
trigger is unknown. This repository does not imply public submission of v3 or
upstream acceptance. Fault injection is separate from the proposed fix.

## Run the C regressions

Use Python 3 and a GNU C11 compiler with AddressSanitizer and
UndefinedBehaviorSanitizer support. These checks compile extracted source with
stubs; they do not load modules, change an interface or require root.

Obtain a net source checkout at the pinned base, then apply the patch:

```sh
patches=$PWD
base=be528d59ee51e34b1df4fafee5b4cb871831223c
git init ../linux-net
git -C ../linux-net remote add origin \
  https://git.kernel.org/pub/scm/linux/kernel/git/netdev/net.git
git -C ../linux-net fetch --depth 1 origin "$base"
git -C ../linux-net checkout --detach FETCH_HEAD
driver=../linux-net/drivers/net/ethernet/intel/iavf/iavf_main.c

# Baseline: seven PASS and three FAIL, exit 1.
python3 tests/check-finish-config.py "$driver"

# Both normal-operation checks also pass on this baseline.
python3 tests/check-stale-mac-add.py --kernel-context ../linux-net --sanitizers
python3 tests/check-irq-affinity.py --kernel-context ../linux-net --sanitizers

git -C ../linux-net am \
  "$patches/patches/v3/0001-iavf-restore-queues-after-failed-VF-reset.patch"

# Patched: 63 recovery cases, ten finish-config cases, and both new checks pass.
python3 tests/check-v3-regressions.py --kernel-context ../linux-net
python3 tests/check-finish-config.py "$driver"
python3 tests/check-stale-mac-add.py --kernel-context ../linux-net --sanitizers
python3 tests/check-irq-affinity.py --kernel-context ../linux-net --sanitizers
```

The 63-case wrapper always enables ASan and UBSan; it has no `--sanitizers`
option. Keep its adjacent `check-mac-recovery.py` and `kernel_stubs.py` files.
`--keep-c FILE` saves generated C and `--json FILE` saves results for that
wrapper and the two new checks. The new checks also accept `--revision REF` to
read immutable objects in the supplied kernel checkout; omit it to test the
working tree. The 63-case suite targets the patched source and need not run on
the unpatched base, which lacks recovery helpers.

The MAC check compiles driver/core synchronization, virtchnl sender and ICE
admission functions. It replaces an unsent ADD with another multicast address
at a bounded PF filter quota. The IRQ check calls the exact
`napi_restore_config` boundary after partial IRQ-request failure and retry.
Both use bounded userspace API/PF/IRQ stubs, not live hardware or concurrency.
See [validation limits](docs/validation-v3.md#limits).

## Validation status, 8 December 2026

The final source passes 63 recovery cases, ten finish-config cases and both
new regression checks with ASan/UBSan. Native iavf-only builds pass using the
prior x86 allmodconfig and allyesconfig configurations. Matching Ubuntu
7.0.0-38-generic clean/lab backports build and match imported symbol CRCs.
Hardware A/B on an Intel X722 VF in a lab SR-IOV guest recovers after an
injected post-reset Admin Queue -53 with the fix; the baseline stays without
carrier for the 30-second observation window. Normal ring-resize resets pass
on both variants.

The clean final backport was then loaded temporarily. The one-hour follow-up
passed at 13:50 MSK on 8 December, 62m46s after A/B completion: the expected
module and boot remained present, carrier and `IFF_UP` were set, traffic grew,
and the checked error/drop counters were zero. This snapshot plus journal
check does not prove uninterrupted availability or exclude hidden historical
packet drops. See [the v3 validation record](docs/validation-v3.md) for the
observations, exact source hashes and build/runtime limits.

## Historical files

[V2 patch](patches/v2/0001-iavf-restore-queues-after-failed-VF-reset.patch) and
[v2 validation](docs/validation-v2.md) remain historical records; the exact
historical scripts are preserved in [tests/v2/](tests/v2/). The
[lab hook and hardware test instructions](lab/README.md) cover the shared
one-shot hook used for both v2 and corrected v3. Its application to the final
v3 source was checked.

The root `0001-iavf-reset-fault-injection.patch`,
`0002-iavf-restore-queues-after-reinit.patch`, `check-iavf-finish-config.py` and
`iavf-reset-regression.py` are the original v1 work and remain for history.
The old hook uses kernel function error injection; the later lab hook uses a
one-shot module parameter.

# Final v3 validation, 8 December 2026

This record covers the corrected v3 source and its matching Ubuntu backport.
The historical v2 validation and overnight run do not establish v3 results.

## Pinned source

Net base: `be528d59ee51e34b1df4fafee5b4cb871831223c`.
Final source snapshot: `72d383ac67a5fe991295ea05af8d20373bd05859`.
Reproduce the source by applying the [v3 patch](../patches/v3/0001-iavf-restore-queues-after-failed-VF-reset.patch)
to the base; the snapshot identifier need not be available from the net remote.

| Patched file | SHA-256 |
|---|---|
| `drivers/net/ethernet/intel/iavf/iavf_main.c` | `b6dbd90372ca299f7bf118cc80c952604bfb93b1b0c71779a4d964f7cbfe1723` |
| `drivers/net/ethernet/intel/iavf/iavf_virtchnl.c` | `399cf9080ea00e376d61180bcca3393e05ae172fc8f8e8c2790b204e61666e93` |

## Source-level regressions

All 63 recovery cases, ten finish-config cases and two added normal-operation
checks pass on the final source with ASan/UBSan and no sanitizer diagnostics.
The [historical reproduction commands](../tests/v3/README.md) use the frozen
v3 scripts and pinned public source context.

The recovery suite exercises current primary/UC/MC replay, pending DEL and stale
ADD state, core address-list synchronization, partial allocation failures,
queue and IRQ unwind, watchdog retry, administrative/reset/remove guards,
attach retry and resume reset intent. It compiles selected source functions
with bounded API, PF, allocation and scheduling stand-ins.

The two new checks cover regressions found in a held development candidate:

| Check | Pinned base | Held development candidate | Final v3 |
|---|---|---|---|
| Replace stale unsent MAC ADD at ICE VF quota | PASS | FAIL | PASS |
| Preserve NAPI IRQ-affinity ownership after partial IRQ failure | PASS | FAIL | PASS |

The middle column records a historical local differential, not a revision to
fetch from the official net repository. The public reproduction checks the
pinned base and patch. The finish-config suite gives seven PASS and three FAIL
on the base, and ten PASS on the final source. The 63-case suite targets the
new recovery helpers and is not a baseline compatibility test.

The MAC witness starts with primary and broadcast filters plus fifteen extra
multicast groups (PF count 17), then replaces an unsent ADD at the ICE quota.
Both ADD count and packing loops must exclude pending-delete records. The IRQ
witness checks acquired-prefix cleanup and the exact `napi_restore_config`
function after retry and a user affinity change. It invokes that boundary
directly; it does not simulate a full reset or NAPI-enable scheduler.

## Builds

- Native iavf-only rebuilds pass in the prior x86 allmodconfig and allyesconfig
  build trees using GCC 13.4.0, `W=1` and `-Werror` on changed driver objects.
  Both changed source files match the hashes above. There are no driver
  warnings. Global `WERROR` and `DRM_WERROR` are disabled for pre-existing
  baseline diagnostics; allyesconfig retains `KASAN_OUTLINE`. Both changed
  driver objects explicitly retain `-Werror` and `W=1`. The final rebuilds use
  the same configuration digests as the earlier full builds. These checks
  took about 82 seconds; they are not final full-kernel relinks. Earlier
  full-kernel builds covered an older candidate.
- Clean and lab Ubuntu 7.0.0-38-generic backports build with GCC 15.2.0 and
  `-Werror` on changed objects, in about 16 seconds. Vermagic matches the
  running kernel; all 198 clean and 199 lab imported symbol CRCs match its
  `Module.symvers`. The only warning is the existing difference between the
  build and kernel `pahole` versions.
- The Ubuntu backport retains its older void/asynchronous sender API and
  baseline occupied-slot semantics. It is not a general Admin Queue failure
  repair or a claim that the native and Ubuntu sender APIs are identical.

## Hardware A/B and soak status

On 8 December, an Intel X722 VF in a lab SR-IOV guest ran both variants with
the same one-shot post-reset Admin Queue initialization -53 hook. Normal
ring-resize resets passed on each variant.

| Variant | Injected-failure result |
|---|---|
| Corrected v3 Ubuntu backport | Carrier and three IPv6 replies recovered with `IFF_UP` intact |
| Baseline | Carrier stayed down for 30 seconds; `IFF_UP` remained set |

Each variant consumed its one-shot fault and logged exactly one injected
initialization error. The clean corrected backport was then loaded temporarily
without the hook. An immediate check confirmed carrier, IPv6 replies, RX/TX
rings of 512, increasing traffic counters, zero errors/drops, active dependent
services and no new iavf/kernel warnings. The installed disk module and initrd
were unchanged.

The one-hour follow-up passed at **13:50 MSK on 8 December**, 62m46s after A/B
completion. The snapshot confirmed the same boot and expected clean corrected
module, carrier and `IFF_UP`, RX/TX rings of 512, no lab hook, active dependent
services, and unchanged disk-module and initrd hashes. Two counter samples two
seconds apart showed another 12,935 RX packets and 36,357 TX packets; all
checked error/drop counters were zero. The kernel journal since A/B completion
had no matches for iavf/reset or warning/error diagnostics.

This completes the one-hour observation as a follow-up snapshot plus journal
check. It is not a stress test and does not prove uninterrupted availability
or the absence of hidden historical packet drops. The 14h52m historical v2 run
applies only to v2.

## Limits

The native net kernel was not booted. The builds do not prove final whole-kernel
linking or runtime behavior. Hardware A/B covers the injected AQ initialization
failure on the Ubuntu backport. The two added regressions were tested only with
source-extracted C and bounded PF/API/IRQ stubs, not live ICE-quota or IRQ-request
fault injection. Kernel networking selftests, lockdep and real kernel
allocation-failure injection were not run. The stubs do not establish locking,
RCU, DMA, concurrent scheduler or hardware-OOM correctness.

The watchdog deliberately retries periodically without an attempt limit or
exponential backoff, at the idle 2000 ms interval. Restart/recovery and ADD-send
messages are rate-limited; other existing allocation and IRQ diagnostics can
repeat on each retry. There is no claim that all RTNL work is bounded. Scope is
queue recovery and current primary/UC/MC replay, not complete
VLAN/ADq/cloud/FDIR restoration. The
original PF reset trigger is unknown. Publication of this evidence does not
mean v3 has been mailed or accepted upstream.

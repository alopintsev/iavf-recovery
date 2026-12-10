# V4 validation, 9–10 December 2026

## Pinned net source

The net base is `be528d59ee51e34b1df4fafee5b4cb871831223c`. The tested source
snapshot is `fc48da29e7ac8ca4749b4d885abbe1d1cfd68be9`. Apply the
[v4 patch](../patches/v4/0001-iavf-restore-queues-after-failed-VF-reset.patch)
directly to the base to reproduce the source. The snapshot identifier is
provided for provenance and does not need to be available from the net remote.

| Patched file | SHA-256 |
|---|---|
| `drivers/net/ethernet/intel/iavf/iavf.h` | `31f77ed06b1e7d3e46d536b704affa07cad4d526e44808d05a7ecb27b6c1a925` |
| `drivers/net/ethernet/intel/iavf/iavf_main.c` | `b87b5c728a7f87262d532ff1ac895c15b5adfa6d4c53c480a1995ee2fb10b36b` |
| `drivers/net/ethernet/intel/iavf/iavf_virtchnl.c` | `e39f16f07db1a709afb25505be96bd97edd587a6c29173fb540e547e25577663` |

## Native source regressions

All 104 cases passed with AddressSanitizer and UndefinedBehaviorSanitizer and
no sanitizer diagnostics. [Run the C regressions](../README.md#run-the-c-regressions).

| Suite | Cases | Coverage |
|---|---|---|
| MAC replay and queue retry | 80 | Current primary/UC/MC replay, pending deletes, rollback of failed primary changes, eligible filters after a local ADD send failure, resource and lifecycle guards, and retry timing under stats wakes |
| NAPI IRQ affinity | 11 | Bind only after IRQ acquisition, partial unwind, retry on the same vectors, and saved affinity across close and reopen |
| Finish-config worker | 12 | Initial registration, recovery of an administratively up interface, lifecycle guards, delay measured from the return of a failed start, and fresh configuration clearing the old delay |
| Stale MAC ADD | 1 | Replacement of a stale unsent filter at the ICE VF filter quota |

After a failed queue start, the watchdog and finish-config worker both enforce
a fixed 2000 ms minimum interval before another queue recovery attempt. The
first eligible attempt can start immediately. Queue retries are periodic, with
no attempt limit or exponential backoff. The recovery and ADD-send helper
messages are rate-limited. Existing allocation and IRQ diagnostics can repeat.
During the queue retry interval, stats and other eligible Admin Queue work can
continue. In particular, stats wakes can increase the frequency of local ADD
send retries independently of the queue recovery interval.

The tests run extracted driver and kernel functions with bounded userspace
stubs for the PF, IRQs, allocations and scheduling. They cover the exercised
paths without establishing concurrency behavior, real kernel allocation
failure behavior or a worst-case RTNL hold time.

## Build and backport checks

- Native iavf-only builds passed with the prior x86 `allmodconfig` and
  `allyesconfig` configurations using GCC 13.4.0, `W=1` and `-Werror` on the
  changed C objects. They produced `iavf.ko` and the driver's `built-in.a`,
  respectively, with no driver warnings. Validation stopped at the driver
  artifacts. Whole-kernel relinking and booting the patched net kernel were
  outside the validation scope.
- Clean and lab Ubuntu 7.0.0-38-generic backports built with GCC 15.2.0 and
  `-Werror` on changed objects. Vermagic matched the running kernel. All 198
  clean and 199 lab imported symbol CRCs matched its `Module.symvers`. The
  existing `pahole` version warning remained. Kbuild skipped BTF because
  `vmlinux` was unavailable.
- The Ubuntu backport passed 34 source-extraction cases with ASan and UBSan
  and no sanitizer diagnostics. They cover MAC ADD and the older asynchronous
  primary-MAC path (11), the finish worker and fresh configuration (12), and
  IRQ lifetime and affinity with pinned net IRQ/NAPI context (11).

The Ubuntu backport applies the v4 header and main-driver changes without
adaptation. Its virtchnl sender retains the older `void` API and asynchronous
primary-MAC path. After a local ADD send failure, the backport re-arms ADD for
eligible entries. It releases the Admin Queue slot only when the hardware and
netdev primary addresses match. The older occupied-slot behavior remains while
an asynchronous primary change is unsettled, including in a mixed batch.
These checks cover the compatible backport and its retained behavior. Native
net has a different primary-MAC error path.

## Hardware A/B and follow-up

On 9 December, an Intel X722 VF in an SR-IOV lab guest ran the Ubuntu baseline
and v4 backport with the same one-shot hook. Normal ring-resize resets passed
with each variant. Each consumed one injected post-reset Admin Queue
initialization error (`-53`).

| Variant | Injected-failure result |
|---|---|
| V4 Ubuntu backport | Carrier and three IPv6 replies recovered with `IFF_UP` intact |
| Ubuntu baseline | Carrier stayed down during the 30-second observation window, with `IFF_UP` intact |

The clean backport was then loaded temporarily without the hook. An immediate
check confirmed carrier, IPv6 replies and RX/TX rings of 512. The installed
module and initrd remained unchanged.

At **07:16 UTC on 10 December**, 15 hours and 11 minutes after A/B completion,
the same boot and clean module (`srcversion` `2052A6967500109BC1AC5BA`) were
present. Carrier and `IFF_UP` were set. RX and TX counters increased, with all
checked error and drop counters at zero. The retained kernel journal had no
new matches for iavf or the checked kernel warning/error patterns since A/B,
and the installed module and initrd hashes still matched. This passive
snapshot and journal check cannot establish uninterrupted service or rule out
packet loss between samples.

The hardware A/B covers the original post-reset Admin Queue initialization
failure on the Ubuntu backport. The v4 IRQ-request failure, local MAC ADD send
failure and allocation failure during a stats burst were exercised only in the
source-extraction tests. The original PF reset trigger is unknown. The patch
covers queue recovery and current primary/UC/MC replay. Complete restoration
of VLAN, ADq, cloud filters or FDIR remains outside its scope.

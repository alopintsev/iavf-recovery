# V5 validation, 11 December 2026

## Candidate and scope

Apply the [full v5 patch](../patches/v5/0001-iavf-restore-queues-after-failed-VF-reset.patch)
to net `be528d59ee51e34b1df4fafee5b4cb871831223c`. The mail patch is an
upstream draft; its zero commit identifier is intentional. The
[v4 to v5 delta](../patches/v5/v4-to-v5.patch) contains 14 additions and
8 deletions across three driver files.

V5 distinguishes a synchronous primary-MAC rollback from ordinary AQ retry.
The synchronous caller passes the exact rollback address, and the normal AQ
dispatcher passes `NULL`. Failed-batch survivors receive their PRIMARY/EXTRA
type relative to the address that remains after the error. The exact rollback
address, pending deletes and unrelated entries retain their existing handling.

| Patched file | SHA-256 |
|---|---|
| `drivers/net/ethernet/intel/iavf/iavf.h` | `a7002156b9e4e336b1221c22fcee574f7c03bd21c903db70acc5fb5917c37b5f` |
| `drivers/net/ethernet/intel/iavf/iavf_main.c` | `87e84ec13473e378e5240f5f137b43d68b4a3ab578e73c1f4963389d81efdede` |
| `drivers/net/ethernet/intel/iavf/iavf_virtchnl.c` | `42420bd15f559137ed4e4a62a32c2bc2624bdc830b367b3cf1b54b3491e7e377` |

[Machine-readable evidence](../validation/v5/results.json) records source,
patch and harness hashes with the checked results and limitations.

## Userspace C A/B

The same expanded suite was run on Linux with Ubuntu GCC 13.3.0,
AddressSanitizer and UndefinedBehaviorSanitizer. No sanitizer diagnostics were
reported. The runner compiles extracted C functions with kernel/PF stubs.

| Suite | Sent v4 passes / failures | V5 passes / failures |
|---|---:|---:|
| MAC replay and queue retry | 80 / 0 | 80 / 0 |
| NAPI IRQ affinity | 11 / 0 | 11 / 0 |
| Finish-config worker | 12 / 0 | 12 / 0 |
| Stale MAC ADD | 1 / 0 | 1 / 0 |
| Primary MAC retry and rollback | 5 / 9 | 14 / 0 |
| Total | 109 / 9 | 118 / 0 |

The nine v4 assertion failures exercise the reported retry behavior. Their
exact names are recorded in the machine-readable evidence. All 104 previous
assertions pass on both revisions. The 14 new assertions cover asynchronous
primary retry while `hw.mac.addr` differs from `dev_addr`, stale PRIMARY flags,
synchronous rollback, pending deletes and surviving members of mixed batches.
Assertions inspect retry state and serialized PRIMARY/EXTRA requests.

The Linux portability adjustment splits three statements in the C test
scaffolding to avoid GCC `-Werror=misleading-indentation`. Those three edits
change whitespace only. Assertions, expected outcomes, `-Werror` and sanitizer
flags remain unchanged.

For v5, follow [the README commands](../README.md#run-the-c-regressions).
To compare v4, apply the historical
[v4 patch](../patches/v4/0001-iavf-restore-queues-after-failed-VF-reset.patch)
to the same base in a separate `../linux-net-v4` checkout. Run this repository's
current expanded suite against it:

```sh
scratch=$(mktemp -d)
python3 tests/check-v5-regressions.py \
  --kernel-context ../linux-net-v4 --revision HEAD --label sent-v4 \
  --work-dir "$scratch/c" --output-dir "$scratch/reports"
```

The v4 comparison returns exit status 1 because its nine focused assertions
fail. Confirm 109 passes, those exact nine failures and no diagnostics.
Compilation errors, missing suite reports or different failures invalidate
the comparison. The older `check-v4-regressions.py` runner still runs the
104 carried-forward assertions.

These tests do not establish hardware filter programming, packet recovery,
concurrent kernel behavior, real kernel allocation failure behavior or a
worst-case RTNL hold time. Mock PF acknowledgments have those limits.

## Driver builds and boot

The frozen v5 sources passed iavf-only builds with two x86 configurations:
`allmodconfig` and `allyesconfig`. The compiler was GCC 13.4.0, with `W=1` and
`-Werror` on changed C objects. Each build compiled nine driver objects and
reported no driver warnings. This evidence covers driver artifacts.

A separate bootable `7.4.0-rc5-iavf-ab1-261211` kernel containing v5 booted
in an SR-IOV guest. The clean iavf module bound to an Intel Adaptive VF
(`8086:1889`). Its loaded srcversion was `564AD9E29D1DDE29F65B37F`; the
installed module SHA-256 was
`af32734c99aac800be86faab974ebfdae69326fabdbf6719a2b5d411869ab04e`.
The test VF remained administratively down, and management used a separate
virtio device. This establishes boot and driver binding only.

**Native MAC retry and packet recovery have not been tested on hardware.**
The earlier Ubuntu-backport hardware A/B covered queue restart after a
post-reset Admin Queue initialization error. Its older asynchronous MAC API
differs from the native path, so that result does not validate this MAC fix.

## Remaining review points

This patch addresses queue restart after failed VF reinitialization and the
MAC retry handling required by that recovery path. Complete VF configuration
replay, including the pre-existing VLAN, FDIR and promiscuous-state gaps, is
outside its scope and should be considered separately.

V5 addresses the MAC retry issue from the v4 review. It does not add complete
VLAN/FDIR/promiscuous/allmulti-state replay. The recovery path can still lose
that configuration through `iavf_disable_vf()`.

Automatic queue recovery retains the fixed two-second interval. RTNL is
released between attempts, but allocation, IRQ synchronization and inner
diagnostics can repeat. V5 adds no exponential backoff or retry cap.

## Submission status

The reply to the v4 review can present the C A/B results and the boot/bind
check. The native v5 kernel booted and iavf bound to an Intel Adaptive VF
(8086:1889). The interface remained administratively down. Native MAC retry
has not been tested on hardware. Kernel selftests were not part of this v5
validation.

The v5 email reroll is deferred while configuration replay and retry backoff
are discussed. The [netdev resubmission rules](https://docs.kernel.org/process/maintainer-netdev.html#resending-after-review)
require addressing prior feedback before resending, unless a reviewer directs
otherwise. The changelog links to the
[previous v4 posting](https://lore.kernel.org/intel-wired-lan/179689058943.98344.10263372273141815599.iavf-v4@gmail.com/).

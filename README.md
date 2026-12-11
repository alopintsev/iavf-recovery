# iavf queue recovery after a failed VF reset

After Admin Queue initialization fails during a VF reset, the registered
interface can retain `IFF_UP` while its data queues stay closed. This proposed
Linux `iavf` patch restarts those queues and uses the watchdog to retry failed
preparation and startup. It reconciles current primary, unicast and multicast
MAC filters and preserves pending deletes.

## Current candidate v5

- [Full v5 patch](patches/v5/0001-iavf-restore-queues-after-failed-VF-reset.patch)
- [V4 to v5 delta](patches/v5/v4-to-v5.patch)
- [Source regression runner](tests/check-v5-regressions.py)
- [Validation, source hashes and limits](docs/validation-v5.md)
- [Machine-readable validation summary](validation/v5/results.json)

V5 is an upstream draft published for inspection. It has not been submitted by
email. The email reroll is deferred while configuration replay and retry-policy
review points are discussed. The reply to v4 can present the existing C-test
results with their stated limits. The net base remains
`be528d59ee51e34b1df4fafee5b4cb871831223c`.
The patch and source SHA-256 values identify the tested candidate; the zero
commit identifier in the mail draft does not identify a kernel commit.

V5 makes MAC ADD retry context explicit. The synchronous MAC-change caller
passes the exact address it will roll back; the normal AQ dispatcher passes
`NULL`. A temporary difference between `hw.mac.addr` and `dev_addr` therefore
does not suppress an ordinary retry. Eligible entries restored from the failed
batch receive the appropriate PRIMARY/EXTRA type. Pending deletes, the exact
rollback address and unrelated entries retain their existing handling.

The shared queue-start sequence, NAPI/IRQ binding and fixed 2000 ms queue
recovery interval are carried forward from v4. V5 does not add complete
VLAN/FDIR/promiscuous-state replay, exponential backoff or a retry cap.

## Run the C regressions

Use Python 3, Git and a GNU C11 compiler with AddressSanitizer and
UndefinedBehaviorSanitizer support. The tests compile extracted functions with
userspace kernel/PF stubs. They do not need root or access to a network device.
Run from this repository's root with an unused `../linux-net-v5` path.

```sh
patch_repo=$PWD
base=be528d59ee51e34b1df4fafee5b4cb871831223c
git init ../linux-net-v5
git -C ../linux-net-v5 remote add origin \
  https://git.kernel.org/pub/scm/linux/kernel/git/netdev/net.git
git -C ../linux-net-v5 fetch --depth 1 origin "$base"
git -C ../linux-net-v5 checkout --detach FETCH_HEAD
git -C ../linux-net-v5 am \
  "$patch_repo/patches/v5/0001-iavf-restore-queues-after-failed-VF-reset.patch"

scratch=$(mktemp -d)
python3 tests/check-v5-regressions.py \
  --kernel-context ../linux-net-v5 --revision HEAD \
  --work-dir "$scratch/c" --output-dir "$scratch/reports"
```

Expected v5 result: **118 passes, 0 failures**, without sanitizer diagnostics.
The runner saves generated C, individual suite results and `v5-summary.json`.
Use `--cc` to select a compiler. Omit `--revision` to test a working tree.

The same expanded suite on the sent v4 patch gives **109 passes and 9 expected
assertion failures**. All 104 carried-forward assertions pass on both versions.
The additional 14 assertions cover the reported MAC retry behavior. See the
[v5 validation record](docs/validation-v5.md) for the comparison command and
expected failure names. A compile error or missing report invalidates a run.

## Validation through 11 December 2026

The full userspace A/B passed on Linux with GCC 13.3 and ASan/UBSan. Native
iavf-only `allmodconfig` and `allyesconfig` builds passed with GCC 13.4, `W=1`
and `-Werror` on changed C objects, without driver warnings.

A bootable kernel containing v5 booted in an SR-IOV guest and the clean module
bound to an Intel Adaptive VF. The test VF remained administratively down.
This establishes boot and driver binding. **Native MAC retry and packet
recovery have not been tested on hardware.** Mock PF acknowledgments do not
establish hardware filter programming, concurrency or real kernel allocation
failure behavior.

The earlier Ubuntu-backport hardware A/B covered queue restart after a
post-reset Admin Queue initialization error. Its primary-MAC API differs from
the native path, so that result does not validate the v5 MAC retry correction.

## Historical revisions

- [V4 patch](patches/v4/0001-iavf-restore-queues-after-failed-VF-reset.patch)
  and [validation](docs/validation-v4.md).
- [V3 patch](patches/v3/0001-iavf-restore-queues-after-failed-VF-reset.patch),
  [validation](docs/validation-v3.md) and [frozen tests](tests/v3/README.md).
- [V2 patch](patches/v2/0001-iavf-restore-queues-after-failed-VF-reset.patch),
  [validation](docs/validation-v2.md) and [frozen tests](tests/v2/).

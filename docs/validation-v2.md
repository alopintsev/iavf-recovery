# Final v2 validation, 5–6 December 2026

Pinned net base: `0d39bf81267861742b80d5f1c52e8a63e9ca0ca1`.

Patched `drivers/net/ethernet/intel/iavf/iavf_main.c` SHA-256:
`e134c567c8f18cdc9f98e096b7f94cbdb3f66c7716a53b590ac7c496d2ac20ce`.

## Source-level regressions

The 39-case suite executes selected driver functions, core address-list sync
helpers and virtchnl address senders with kernel-API, PF and allocator stubs.
It passes on the final net source and matching Ubuntu backport, including ASan
and UBSan. Cases include:

- Confirmed pending UC/MC DEL and stale core sync references across recovery.
- Rearming a lost ADD request for primary, UC and MC addresses.
- Primary, early and partial UC/MC allocation failure followed by retry.
- Preserving current addresses when another allocation fails.
- Cancelling stale unsent ADD and retrying an earlier local ADD-send failure.
- TX/RX allocation and partial IRQ-request unwind, followed by watchdog retry.
- Administrative/reset/remove guards, attach retry and resume reset intent.

The preceding unsent v2 draft failed 19 of these checks; the final source passes
all 39. The separate ten finish-config checks pass with the fix; the original
base passes seven and fails three. Porting the scripts into this repository
changed path handling and extracted their common stubs; C case bodies and the
stub prelude remain the same. The portable scripts were verified again before
publication.

## Builds and patch application

- Current-net iavf driver builds under x86 allmodconfig and allyesconfig pass
  with GCC 13.4.0, W=1 and -Werror for iavf_main.c, with no driver warnings.
  Global WERROR/DRM_WERROR remain disabled for baseline diagnostics and
  allyesconfig retains KASAN_OUTLINE. These are driver builds.
- Clean and lab Ubuntu 7.0.0-38-generic backports build with GCC 15.2.0.
  Vermagic matches the running kernel; all 197 clean and 198 lab imported
  symbol CRCs match its Module.symvers.
- Strict checkpatch reports zero errors, warnings or checks.
- Applying the email patch with git-am to an exact baseline driver-file
  fixture yields the source hash above.

## Hardware A/B and overnight use

An Intel X722 VF in an SR-IOV guest was tested with the same one-shot hook on
both variants. Normal ring-resize resets passed for both. After one injected
post-reset Admin Queue -53:

| Variant | Result |
|---|---|
| Final corrected v2 backport | Carrier and three IPv6 replies recovered with IFF_UP intact |
| Baseline | Carrier stayed down for the 30-second observation window; IFF_UP remained set |

The clean corrected module was then loaded without the hook. A fresh connection
confirmed carrier, RX/TX rings of 512, traffic and active systemd-networkd,
kubelet and containerd. After 14h52m of normal load, the same boot/module
remained active: another 21.82 GB RX and 46.77 GB TX, zero errors/drops, and no
new iavf or kernel warning messages. Disk module and initrd were unchanged.

## Review and limits

Independent Astra review accepted the final source. A fresh Kimi review accepted
the MAC preparation/error paths, including the shared `goto out` tail: error
values are initialized, pending AQ work is rearmed and both locks are released.
Its nonblocking note was that a retry can repeat ADD for an acknowledged current
address. In the inspected pinned i40e PF source, existing addresses are reused
and do not add another filter to quota accounting. The actual PF host and every
PF implementation were not inspected.

The C suite does not prove real scheduler, locking, RCU, DMA or hardware-OOM
behavior. Hardware A/B covers the injected AQ failure on the Ubuntu backport;
MAC allocation errors and pending DEL corner cases were exercised by the C
suite. The current-net kernel was not booted. Kernel networking selftests and
lockdep were not run. The original PF reset trigger remains unknown. Scope is
queue recovery and primary/UC/MC replay, not complete VLAN/ADq/cloud/FDIR repair.

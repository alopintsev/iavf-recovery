# Lab-only post-reset Admin Queue failure

`0001-iavf-reset-adminq-once.patch` adds a root-writable, one-shot module
parameter, `lab_fail_reset_adminq_once`. The next reset consumes it atomically
and returns `IAVF_ERR_ADMIN_QUEUE_ERROR` (-53) from the post-reset Admin Queue
initialization path. Startup initialization is unchanged.

This hook is separate from the upstream fix. It is the same hook used in the
recorded final-v2 and corrected-v3 Ubuntu hardware A/B. It does not depend on debugfs, kprobes or
the older root-directory function-error-injection patch.

Use a dedicated guest with one iavf VF, a separate IPv6 link-local peer and a
working VM console. This test resets the guest interface; the baseline loses
traffic. It does not reload or restore modules, so keep module replacement and
VM recovery under operator control.

Build two lab modules against the same source/configuration:

1. Baseline plus `lab/0001-iavf-reset-adminq-once.patch`.
2. The current v3 fix plus that same lab hook.

Load the selected module, establish baseline traffic and run:

```sh
sudo python3 lab/iavf-reset-regression.py eth0 fe80::2 --timeout 30
```

Use the guest interface and a peer on its link. The test first performs a normal
RX ring-resize reset, then arms the fault and resizes back. It checks consumption
of the one-shot parameter, preservation of IFF_UP and recovery of carrier plus
three consecutive IPv6 replies.

Expected exit codes:

- `0`: the injected failure was consumed and traffic recovered.
- `1`: recovery regression; the baseline is expected to remain without carrier
  for the 30-second observation window.
- `2`: execution error or an inconclusive run.
- `4`: missing prerequisites.

After comparison, load the clean corrected module without the lab hook. The
published hardware test is the generic Python body used by the recorded A/B
launcher; no environment-specific module loader, hostnames or rollback paths
are included here.

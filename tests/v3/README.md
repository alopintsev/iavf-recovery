# Reproduce the historical v3 checks

Use Python 3 and a GNU C11 compiler with AddressSanitizer and
UndefinedBehaviorSanitizer support. These copies preserve the harness used for
[the v3 validation](../../docs/validation-v3.md). Run from the repository root
with an unused `../linux-net-v3` path.

```sh
patch_repo=$PWD
base=be528d59ee51e34b1df4fafee5b4cb871831223c
git init ../linux-net-v3
git -C ../linux-net-v3 remote add origin \
  https://git.kernel.org/pub/scm/linux/kernel/git/netdev/net.git
git -C ../linux-net-v3 fetch --depth 1 origin "$base"
git -C ../linux-net-v3 checkout --detach FETCH_HEAD
driver=../linux-net-v3/drivers/net/ethernet/intel/iavf/iavf_main.c

# Baseline: seven PASS and three FAIL, exit 1.
python3 tests/v3/check-finish-config.py "$driver"

# Both normal-operation checks also pass on this baseline.
python3 tests/v3/check-stale-mac-add.py --kernel-context ../linux-net-v3 --sanitizers
python3 tests/v3/check-irq-affinity.py --kernel-context ../linux-net-v3 --sanitizers

git -C ../linux-net-v3 am \
  "$patch_repo/patches/v3/0001-iavf-restore-queues-after-failed-VF-reset.patch"

# Patched: 63 recovery cases, ten finish-config cases, and both added checks pass.
python3 tests/v3/check-v3-regressions.py --kernel-context ../linux-net-v3
python3 tests/v3/check-finish-config.py "$driver"
python3 tests/v3/check-stale-mac-add.py --kernel-context ../linux-net-v3 --sanitizers
python3 tests/v3/check-irq-affinity.py --kernel-context ../linux-net-v3 --sanitizers
```

The 63-case wrapper always enables ASan and UBSan. It targets the patched source,
which supplies the recovery helpers. The wrapper and the two normal-operation
checks accept `--keep-c FILE` and `--json FILE` to save generated C and results.
The two normal-operation checks also accept `--revision REF` to read immutable
objects from the supplied kernel checkout.

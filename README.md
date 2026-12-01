# iavf queue recovery after a failed VF reset

If the Admin Queue fails to initialize during an `iavf` reset, the VF can complete its subsequent initialization while the registered interface remains `IFF_UP` and its data queues stay closed. The proposed fix restarts the queues in that case using the same helper as a normal interface open. It preserves the Linux administrative state and lets the standard PF link event restore carrier.

## Files

- [0001](0001-iavf-reset-fault-injection.patch) adds a lab-only hook for a one-shot Admin Queue failure during reset.
- [0002](0002-iavf-restore-queues-after-reinit.patch) is the driver fix candidate. It can be applied independently.
- [Local C regression](check-iavf-finish-config.py) compiles the actual finish-config worker with stand-ins for kernel APIs and queue operations.
- [Hardware regression](iavf-reset-regression.py) checks that the injected failure is consumed and IPv6 traffic returns with `IFF_UP` intact.

## Reproduce on the Ubuntu baseline

Run the following from the root of this repository. The command checks out the source tag used for the local regression.

```sh
patches=$PWD
git clone --depth 1 --branch Ubuntu-7.0.0-38.38 \
  'https://git.launchpad.net/~ubuntu-kernel/ubuntu/+source/linux/+git/resolute' ../linux-iavf
driver=../linux-iavf/drivers/net/ethernet/intel/iavf/iavf_main.c
python3 check-iavf-finish-config.py "$driver"
git -C ../linux-iavf apply "$patches/0002-iavf-restore-queues-after-reinit.patch"
python3 check-iavf-finish-config.py "$driver"
```

The first local check exits `1` and the patched check exits `0`. It tests driver control flow with stubs. The kernel object also compiled with both patches for Linux `7.3.6` on x86-64 and arm64. Hardware verification is pending.

For a hardware comparison, use a dedicated Linux guest with one `iavf` VF and a separate IPv6 link-local peer. Keep a VM console open because the test resets the guest VF. Build and boot a debug kernel with patch `0001` alone, then repeat with both patches using the same configuration. Enable `CONFIG_I40EVF` so the kernel selects `CONFIG_IAVF`, and enable `KPROBES`, `DEBUG_KERNEL`, `DEBUG_FS`, `FUNCTION_ERROR_INJECTION`, `FAULT_INJECTION`, `FAULT_INJECTION_DEBUG_FS`, and `FAIL_FUNCTION`. Mount debugfs in the guest. [Kernel fault injection](https://docs.kernel.org/fault-injection/fault-injection.html)

```sh
sudo python3 ./iavf-reset-regression.py eth0 fe80::2 --timeout 30
```

Use the actual interface and the lab peer's IPv6 address. Expected hardware results are exit `1` on the original recovery path and exit `0` with the fix. Exit `2` means an inconclusive run and exit `4` means a missing prerequisite. The test uses a guest RX ring resize to trigger a reset and injects `-53` once. The historical fix for a crash during failed reset recovery also makes a repeated run under TX load relevant before submission. [Earlier upstream fix](https://github.com/torvalds/linux/commit/08f1c147b7265245d67321585c68a27e990e0c4b)

## Prepare the upstream patch

Clone the networking fixes tree next to this repository. Apply `0002` there when preparing the driver change for review. Keep `0001` in the lab build. Submit the driver fix as `[PATCH net]` after gathering the hardware results. [Netdev patch workflow](https://docs.kernel.org/process/maintainer-netdev.html#git-trees-and-patch-flow)

```sh
git clone --depth 1 --branch main \
  https://git.kernel.org/pub/scm/linux/kernel/git/netdev/net.git ../linux-net
git -C ../linux-net apply --check "$PWD/0002-iavf-restore-queues-after-reinit.patch"
```

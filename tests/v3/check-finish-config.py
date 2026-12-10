"""Compile the actual finish-config worker with small kernel API stubs."""

from pathlib import Path
import subprocess
import sys
import tempfile


PRELUDE = r'''
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>

#define container_of(p, type, field) ((type *)((char *)(p) - offsetof(type, field)))
#define VIRTCHNL_OP_UNKNOWN 0
#define VIRTCHNL_OP_GET_STATS 99
#define IFF_UP 1
#define NETREG_REGISTERED 1
#define IAVF_FLAG_SETUP_NETDEV_FEATURES (1UL << 0)
#define IAVF_FLAG_PF_COMMS_FAILED (1UL << 1)
#define IAVF_FLAG_RESET_PENDING (1UL << 2)
#define IAVF_FLAG_RESET_NEEDED (1UL << 3)
#define IAVF_FLAG_QUEUES_DISABLED (1UL << 4)
#define IAVF_FLAG_AQ_GET_CONFIG (1ULL << 0)
#define IAVF_FLAG_AQ_EXTENDED_CAPS (1ULL << 1)
#define __IAVF_IN_REMOVE_TASK 1

enum { __IAVF_DOWN, __IAVF_RUNNING, __IAVF_INIT_CONFIG_ADAPTER, __IAVF_RESETTING };
struct work_struct { int unused; };
struct net_device { int reg_state, flags; bool present; };
struct pci_dev { int dev; };
struct iavf_adapter {
    struct work_struct finish_config;
    struct net_device *netdev;
    struct pci_dev *pdev;
    unsigned long flags, crit_section;
    unsigned long long aq_required;
    int state, last_state, num_active_queues, current_op;
};

static int started, registrations, errors, start_error;
static bool rtnl_locked, device_locked, start_locked, queues_were_disabled;
void rtnl_lock(void) { rtnl_locked = true; }
void rtnl_unlock(void) { rtnl_locked = false; }
void netdev_lock(struct net_device *d) { (void)d; device_locked = true; }
void netdev_unlock(struct net_device *d) { (void)d; device_locked = false; }
void netdev_update_features(struct net_device *d) { (void)d; }
bool net_ratelimit(void) { return true; }
bool netif_device_present(struct net_device *d) { return d->present; }
bool test_bit(int n, unsigned long *v) { return (*v >> n) & 1; }
void netif_set_real_num_rx_queues(struct net_device *d, int n) { (void)d; (void)n; }
void netif_set_real_num_tx_queues(struct net_device *d, int n) { (void)d; (void)n; }
int register_netdevice(struct net_device *d) { registrations++; d->reg_state = NETREG_REGISTERED; return 0; }
void iavf_free_rss(struct iavf_adapter *a) { (void)a; }
void iavf_free_misc_irq(struct iavf_adapter *a) { (void)a; }
void iavf_reset_interrupt_capability(struct iavf_adapter *a) { (void)a; }
void iavf_change_state(struct iavf_adapter *a, int s) { a->last_state = a->state; a->state = s; }
#define dev_err(d, ...) ((void)(d), (void)++errors)
#define netdev_err(d, ...) ((void)(d), (void)++errors)
int iavf_start_queues(struct iavf_adapter *a, bool reinit) {
    (void)reinit;
    started++;
    start_locked = device_locked && rtnl_locked;
    queues_were_disabled = a->flags & IAVF_FLAG_QUEUES_DISABLED;
    if (!start_error)
        iavf_change_state(a, __IAVF_RUNNING);
    return start_error;
}
'''

CASES = r'''
static bool check(const char *test, int reg, int up, bool present, int previous,
                  unsigned long flags, unsigned long critical, int error, int opens,
                  int expected_registrations)
{
    struct net_device dev = { .reg_state = reg, .flags = up, .present = present };
    struct pci_dev pci = { 0 };
    struct iavf_adapter a = {
        .netdev = &dev, .pdev = &pci, .last_state = previous, .state = __IAVF_DOWN,
        .flags = flags, .crit_section = critical, .num_active_queues = 4,
    };
    started = registrations = errors = 0;
    start_error = error;
    start_locked = queues_were_disabled = false;
    iavf_finish_config(&a.finish_config);
    const bool pass = started == opens && registrations == expected_registrations &&
        errors == (error != 0) && !device_locked && !rtnl_locked &&
        (!opens || (start_locked && queues_were_disabled)) &&
        a.state == (opens && !error ? __IAVF_RUNNING : __IAVF_DOWN);
    printf("%s %s\n", pass ? "PASS" : "FAIL", test);
    return pass;
}

int main(void)
{
    bool pass = true;
    pass &= check("rebuild queues for a previously up interface", 1, 1, 1, __IAVF_INIT_CONFIG_ADAPTER, 0, 0, 0, 1, 0);
    pass &= check("respect administrative down", 1, 0, 1, __IAVF_INIT_CONFIG_ADAPTER, 0, 0, 0, 0, 0);
    pass &= check("skip detached device", 1, 1, 0, __IAVF_INIT_CONFIG_ADAPTER, 0, 0, 0, 0, 0);
    pass &= check("skip device being removed", 1, 1, 1, __IAVF_INIT_CONFIG_ADAPTER, 0, 2, 0, 0, 0);
    pass &= check("skip pending reset", 1, 1, 1, __IAVF_INIT_CONFIG_ADAPTER, IAVF_FLAG_RESET_PENDING, 0, 0, 0, 0);
    pass &= check("skip requested reset", 1, 1, 1, __IAVF_INIT_CONFIG_ADAPTER, IAVF_FLAG_RESET_NEEDED, 0, 0, 0, 0);
    pass &= check("skip unavailable PF", 1, 1, 1, __IAVF_INIT_CONFIG_ADAPTER, IAVF_FLAG_PF_COMMS_FAILED, 0, 0, 0, 0);
    pass &= check("restore an up interface after a follow-on reset", 1, 1, 1, __IAVF_RESETTING, 0, 0, 0, 1, 0);
    pass &= check("first probe only registers netdev", 0, 0, 1, __IAVF_INIT_CONFIG_ADAPTER, 0, 0, 0, 0, 1);
    pass &= check("leave device down on queue allocation error", 1, 1, 1, __IAVF_INIT_CONFIG_ADAPTER, 0, 0, -12, 1, 0);
    return !pass;
}
'''


def main(source):
    code = Path(source).read_text()
    start = code.index("static void iavf_finish_config(struct work_struct *work)\n{")
    end = code.index("\n/**\n * iavf_schedule_finish_config", start)
    with tempfile.TemporaryDirectory() as tmp:
        src, binary = Path(tmp) / "test.c", Path(tmp) / "test"
        src.write_text(PRELUDE + code[start:end] + CASES)
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                        str(src), "-o", str(binary)], check=True)
        return subprocess.run([str(binary)]).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

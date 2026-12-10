"""Compile the actual finish-config worker and fresh init with kernel API stubs."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from kernel_stubs import function


PRELUDE = r'''
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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
#define IAVF_FLAG_RX_CSUM_ENABLED (1UL << 5)
#define IAVF_FLAG_WB_ON_ITR_CAPABLE (1UL << 6)
#define IAVF_FLAG_AQ_GET_CONFIG (1ULL << 0)
#define IAVF_FLAG_AQ_EXTENDED_CAPS (1ULL << 1)
#define IAVF_FLAG_AQ_CONFIGURE_RSS (1ULL << 2)
#define IAVF_FLAG_AQ_GET_QOS_CAPS (1ULL << 3)
#define __IAVF_IN_REMOVE_TASK 1
#define __IAVF_VSI_DOWN 0
#define HZ 1000
#define ETH_MIN_MTU 68
#define LIBETH_RX_LL_LEN 18
#define LIBIE_MAX_MTU 9700
#define IAVF_DEFAULT_TXD 512
#define IAVF_DEFAULT_RXD 512
#define VIRTCHNL_VF_OFFLOAD_WB_ON_ITR 1
#define NETIF_F_GRO 1
#define msecs_to_jiffies(ms) ((unsigned long)(ms))
#define time_after_eq(a,b) ((long)((a)-(b)) >= 0)
static unsigned long jiffies;

enum { __IAVF_DOWN, __IAVF_RUNNING, __IAVF_INIT_CONFIG_ADAPTER, __IAVF_RESETTING,
       __IAVF_INIT_FAILED };
struct work_struct { int unused; };
struct net_device {
    int reg_state, flags, min_mtu, max_mtu, watchdog_timeo, features;
    unsigned char dev_addr[6], perm_addr[6];
    const void *netdev_ops;
    bool present;
};
struct pci_dev { int dev; };
struct vf_resource { int max_mtu, vf_cap_flags; };
struct iavf_adapter {
    struct work_struct finish_config;
    struct net_device *netdev;
    struct pci_dev *pdev;
    unsigned long flags, crit_section;
    unsigned long queue_recovery_retry;
    bool queue_recovery_failed;
    unsigned long long aq_required;
    int state, last_state, num_active_queues, current_op;
    struct vf_resource *vf_res;
    struct { struct { unsigned char addr[6]; } mac; } hw;
    struct { unsigned long state[1]; } vsi;
    int tx_desc_count, rx_desc_count, down_waitqueue, rss_key_size, rss_lut_size;
    bool link_up;
    void *rss_key, *rss_lut;
};

static int started, registrations, errors, start_error;
static unsigned long attempt_elapsed;
static bool rtnl_locked, device_locked, start_locked, queues_were_disabled, finish_pending;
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
void iavf_free_rss(struct iavf_adapter *a) { free(a->rss_key); free(a->rss_lut); }
void iavf_free_misc_irq(struct iavf_adapter *a) { (void)a; }
void iavf_reset_interrupt_capability(struct iavf_adapter *a) { (void)a; }
void iavf_change_state(struct iavf_adapter *a, int s) { a->last_state = a->state; a->state = s; }
#define dev_err(d, ...) ((void)(d), (void)++errors)
#define netdev_err(d, ...) ((void)(d), (void)++errors)
#define dev_info(d, ...) ((void)(d))
#define netdev_warn_once(d, ...) ((void)(d))
#define WARN_ON(condition) ((void)(errors += (condition)))
#define RSS_AQ(a) false
#define VLAN_V2_ALLOWED(a) false
#define QOS_ALLOWED(a) false
#define kzalloc(size, flags) calloc(1, (size))
#define ether_addr_copy(d,s) memcpy(d,s,6)
static int iavf_netdev_ops;
bool is_valid_ether_addr(const unsigned char *addr) { return addr[0] == 2; }
void eth_hw_addr_set(struct net_device *d, const unsigned char *addr) { ether_addr_copy(d->dev_addr, addr); }
void eth_hw_addr_random(struct net_device *d) { d->dev_addr[0] = 2; }
void iavf_set_ethtool_ops(struct net_device *d) { (void)d; }
void netif_carrier_off(struct net_device *d) { (void)d; }
void netif_tx_stop_all_queues(struct net_device *d) { (void)d; }
void set_bit(int n, unsigned long *v) { *v |= 1UL << n; }
void wake_up(int *waitqueue) { (void)waitqueue; }
int iavf_process_config(struct iavf_adapter *a) { (void)a; return 0; }
int iavf_init_interrupt_scheme(struct iavf_adapter *a) { (void)a; return 0; }
int iavf_request_misc_irq(struct iavf_adapter *a) { (void)a; return 0; }
void iavf_map_rings_to_vectors(struct iavf_adapter *a) { (void)a; }
void iavf_misc_irq_enable(struct iavf_adapter *a) { (void)a; }
void iavf_init_rss(struct iavf_adapter *a) { (void)a; }
void iavf_ptp_init(struct iavf_adapter *a) { (void)a; }
void iavf_set_vlan_offload_features(struct iavf_adapter *a, int old, int new) { (void)a; (void)old; (void)new; }
void iavf_schedule_finish_config(struct iavf_adapter *a) { (void)a; finish_pending = true; }
int iavf_start_queues(struct iavf_adapter *a, bool reinit) {
    (void)reinit;
    started++;
    jiffies += attempt_elapsed;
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
    jiffies = 0;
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

static bool check_deadline_measured_after_failure(void)
{
    struct net_device dev = { .reg_state = NETREG_REGISTERED, .flags = IFF_UP, .present = true };
    struct pci_dev pci = { 0 };
    struct iavf_adapter a = { .netdev = &dev, .pdev = &pci, .state = __IAVF_DOWN };

    started = 0;
    start_error = -12;
    jiffies = 100;
    attempt_elapsed = 300;
    iavf_finish_config(&a.finish_config);
    attempt_elapsed = 0;
    bool pass = a.queue_recovery_failed && a.queue_recovery_retry == 2400;
    jiffies = 2399;
    iavf_finish_config(&a.finish_config);
    pass &= started == 1;
    jiffies = 2400;
    start_error = 0;
    iavf_finish_config(&a.finish_config);
    pass &= started == 2 && a.state == __IAVF_RUNNING && !a.queue_recovery_failed;
    printf("%s retry delay starts when a failed queue start returns\n", pass ? "PASS" : "FAIL");
    return pass;
}

static bool check_fresh_init(void)
{
    struct net_device dev = { .reg_state = NETREG_REGISTERED, .flags = IFF_UP, .present = true };
    struct pci_dev pci = { 0 };
    struct vf_resource caps = { 0 };
    struct iavf_adapter a = {
        .netdev = &dev, .pdev = &pci, .vf_res = &caps, .state = __IAVF_INIT_CONFIG_ADAPTER,
        .queue_recovery_retry = 2000, .queue_recovery_failed = true,
        .rss_key_size = 1, .rss_lut_size = 1,
    };

    started = start_error = errors = 0;
    jiffies = 100;
    finish_pending = false;
    netdev_lock(&dev);
    iavf_init_config_adapter(&a);
    netdev_unlock(&dev);
    bool pass = finish_pending && a.state == __IAVF_DOWN && !a.queue_recovery_failed;
    iavf_finish_config(&a.finish_config);
    pass &= started == 1 && a.state == __IAVF_RUNNING && !errors;
    iavf_free_rss(&a);
    printf("%s fresh configuration clears old retry validity and permits immediate start\n",
           pass ? "PASS" : "FAIL");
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
    pass &= check_deadline_measured_after_failure();
    pass &= check_fresh_init();
    return !pass;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--cc', default='cc')
    parser.add_argument('--sanitizers', action='store_true')
    parser.add_argument('--keep-c', type=Path)
    parser.add_argument('--json', type=Path)
    args = parser.parse_args()
    source = args.source.read_text()
    test = '\n'.join([PRELUDE, function(source, 'iavf_queue_recovery_ready', optional=True),
                      function(source, 'iavf_finish_config'),
                      function(source, 'iavf_init_config_adapter'), CASES])
    if args.keep_c:
        args.keep_c.write_text(test)
    flags = ['-std=c11', '-Wall', '-Wextra', '-Werror']
    if args.sanitizers:
        flags.extend(['-fsanitize=address,undefined', '-fno-omit-frame-pointer'])
    with tempfile.TemporaryDirectory() as tmp:
        src, binary = Path(tmp) / "test.c", Path(tmp) / "test"
        src.write_text(test)
        subprocess.run([args.cc, *flags, str(src), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], capture_output=True, text=True)
    report = {
        'source_sha256': hashlib.sha256(source.encode()).hexdigest(),
        'sanitizers': args.sanitizers, 'returncode': result.returncode,
        'stdout': result.stdout, 'stderr': result.stderr,
    }
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + '\n')
    print(result.stdout, end='')
    print(result.stderr, end='', file=sys.stderr)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())

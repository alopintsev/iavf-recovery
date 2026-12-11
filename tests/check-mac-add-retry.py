#!/usr/bin/env python3
"""Run source-extracted iavf MAC ADD retry regressions."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
DRIVER = 'drivers/net/ethernet/intel/iavf'
PATHS = [f'{DRIVER}/{name}' for name in ('iavf_main.c', 'iavf_virtchnl.c', 'iavf.h')]
PATHS.append('net/core/dev_addr_lists.c')

EXTRA = r'''
typedef uint16_t u16;
enum virtchnl_ops {
    VIRTCHNL_OP_GET_VF_RESOURCES = 80, VIRTCHNL_OP_GET_OFFLOAD_VLAN_V2_CAPS,
    VIRTCHNL_OP_DISABLE_QUEUES, VIRTCHNL_OP_CONFIG_IRQ_MAP
};
static bool vlan_v2, reject_next_add;
static u8 attempted_types[20];
static int attempted_adds[20], poll_calls;
static bool list_empty(const struct list_head *head) { return head->next == head; }
#define VLAN_V2_ALLOWED(p) (vlan_v2)
#define VLAN_ALLOWED(p) (false)
#define VLAN_FILTERING_ALLOWED(p) (false)
#define IAVF_VLAN_ADD 1
#define min(a,b) ((a) < (b) ? (a) : (b))
#define min_t(t,a,b) min((t)(a), (t)(b))
#define eth_hw_addr_set(d,m) ether_addr_copy((d)->dev_addr, m)
#define netdev_warn(d,...) ((void)(d))
static void iavf_validate_num_queues(struct iavf_adapter *p) { (void)p; }
static void iavf_vf_parse_hw_config(struct iavf_hw *p, const void *r) {
    /* Supply the SR-IOV VSI's default_mac_addr bytes from the fake PF. */
    ether_addr_copy(p->mac.addr, r);
}
static void iavf_activate_fdir_filters(struct iavf_adapter *p) { (void)p; }
static void iavf_parse_vf_resource_msg(struct iavf_adapter *p) { (void)p; }
static void iavf_process_config(struct iavf_adapter *p) { (void)p; }
static void iavf_set_queue_vlan_tag_loc(struct iavf_adapter *p) { (void)p; }
static void iavf_clear_cloud_filters(struct iavf_adapter *p) { (void)p; }
static void iavf_clear_fdir_filters(struct iavf_adapter *p) { (void)p; }
static void iavf_clear_adv_rss_conf(struct iavf_adapter *p) { (void)p; }
static void iavf_disable_queues(struct iavf_adapter *p) {
    p->aq_required &= ~IAVF_FLAG_AQ_DISABLE_QUEUES;
    p->current_op = VIRTCHNL_OP_DISABLE_QUEUES;
}
static void iavf_map_queues(struct iavf_adapter *p) {
    p->aq_required &= ~IAVF_FLAG_AQ_MAP_VECTORS;
    p->current_op = VIRTCHNL_OP_CONFIG_IRQ_MAP;
}
static int iavf_send_vf_supported_rxdids_msg(struct iavf_adapter *p) {
    p->aq_required &= ~IAVF_FLAG_AQ_GET_SUPPORTED_RXDIDS;
    return -EOPNOTSUPP;
}
static int iavf_send_vf_ptp_caps_msg(struct iavf_adapter *p) {
    p->aq_required &= ~IAVF_FLAG_AQ_GET_PTP_CAPS;
    return -EOPNOTSUPP;
}
static int iavf_send_vf_config_msg(struct iavf_adapter *p) {
    p->aq_required &= ~IAVF_FLAG_AQ_GET_CONFIG;
    p->current_op = VIRTCHNL_OP_GET_VF_RESOURCES;
    return 0;
}
static bool is_zero_ether_addr(const u8 *p) {
    const u8 zero[6] = {0};
    return ether_addr_equal(p, zero);
}
static void iavf_schedule_aq_request(struct iavf_adapter *p,u64 flags);
static int witness_wait_for_down(void);
#define wait_event_timeout(q,condition,timeout) witness_wait_for_down()
struct iavf_arq_event_info { u16 buf_len; u8 *msg_buf; };
static int iavf_poll_virtchnl_response(
    struct iavf_adapter *adapter, struct iavf_arq_event_info *event,
    bool (*condition)(struct iavf_adapter *, const void *, enum virtchnl_ops),
    const void *cond_data, unsigned int timeout_ms);
'''

INSTRUMENT_SEND = r'''
 if (op != VIRTCHNL_OP_ADD_ETH_ADDR && op != VIRTCHNL_OP_DEL_ETH_ADDR)
    return -send_error;
 const struct virtchnl_ether_addr_list *q = (void *)msg;
 (void)p;
 (void)len;
 if (op == VIRTCHNL_OP_ADD_ETH_ADDR) {
    for (unsigned j = 0; j < q->num_elements; j++) {
        for (int i = 0; i < 20; i++) {
            if (ether_addr_equal(q->list[j].addr, addresses[i])) {
                attempted_types[i] = q->list[j].type;
                attempted_adds[i]++;
            }
        }
    }
    if (!send_error && reject_next_add) {
        reject_next_add = false;
        last_vret = -EINVAL;
        return 0;
    }
 }
'''

CASES = r'''
#define REQUIRE(cond) do { if (!(cond)) { fprintf(stderr, "Bad setup: %s\n", #cond); exit(2); } } while (0)

static int iavf_poll_virtchnl_response(
    struct iavf_adapter *adapter, struct iavf_arq_event_info *event,
    bool (*condition)(struct iavf_adapter *, const void *, enum virtchnl_ops),
    const void *cond_data, unsigned int timeout_ms)
{
    REQUIRE(event->msg_buf && timeout_ms == 2500);
    REQUIRE(adapter->current_op == VIRTCHNL_OP_ADD_ETH_ADDR);
    poll_calls++;
    witness_complete(adapter, VIRTCHNL_OP_ADD_ETH_ADDR, last_vret, NULL, 0);
    return condition(adapter, cond_data, VIRTCHNL_OP_ADD_ETH_ADDR) ? 0 : -EAGAIN;
}

static void reset_harness(void)
{
    init();
    vlan_v2 = reject_next_add = false;
    poll_calls = 0;
    memset(attempted_types, 0, sizeof(attempted_types));
    memset(attempted_adds, 0, sizeof(attempted_adds));
}

static int set_mac(int target)
{
    struct sockaddr sa = {0};
    ether_addr_copy(sa.sa_data, addresses[target]);
    netdev_lock(&dev);
    int ret = iavf_set_mac(&dev, &sa);
    netdev_unlock(&dev);
    return ret;
}

static bool primary_is(int current)
{
    return ether_addr_equal(dev.dev_addr, addresses[current]) &&
           ether_addr_equal(a.hw.mac.addr, addresses[current]);
}

static int witness_wait_for_down(void) {
    netdev_lock(&dev);
    if (a.state != __IAVF_DOWN_PENDING || a.current_op ||
        !(a.aq_required & IAVF_FLAG_AQ_DISABLE_QUEUES)) abort();
    iavf_watchdog_step(&a);
    if (a.current_op != VIRTCHNL_OP_DISABLE_QUEUES) abort();
    witness_complete(&a, VIRTCHNL_OP_DISABLE_QUEUES, 0, NULL, 0);
    netdev_unlock(&dev);
    return a.state == __IAVF_DOWN;
}
static void watchdog(void) {
    netdev_lock(&dev);
    iavf_watchdog_step(&a);
    netdev_unlock(&dev);
}
static void ack_add(void) {
    if (a.current_op == VIRTCHNL_OP_ADD_ETH_ADDR)
        witness_complete(&a, VIRTCHNL_OP_ADD_ETH_ADDR, 0, NULL, 0);
}
static struct iavf_mac_filter *reopen_before_vlan_caps(void)
{
    struct iavf_mac_filter *filter;
    u8 vf_reply[IAVF_VIRTCHNL_VF_RESOURCE_SIZE] = {0};

    reset_harness();
    netdev_lock(&dev);
    REQUIRE(iavf_open(&dev) == 0);
    netdev_unlock(&dev);
    drain();
    vlan_v2 = true;
    witness_reset_filters(&a);
    a.aq_required |= IAVF_FLAG_AQ_GET_CONFIG | IAVF_FLAG_AQ_GET_OFFLOAD_VLAN_V2_CAPS;
    watchdog();
    REQUIRE(a.current_op == VIRTCHNL_OP_GET_VF_RESOURCES);
    ether_addr_copy(vf_reply, addresses[1]);
    witness_complete(&a, VIRTCHNL_OP_GET_VF_RESOURCES, 0, vf_reply, sizeof(vf_reply));
    REQUIRE(!a.current_op && ether_addr_equal(dev.dev_addr, addresses[0]) &&
            ether_addr_equal(a.hw.mac.addr, addresses[1]));
    filter = iavf_find_filter(&a, addresses[1]);
    REQUIRE(filter && filter->add && filter->is_primary);
    send_error = EIO;
    watchdog();
    REQUIRE(a.current_op == VIRTCHNL_OP_GET_OFFLOAD_VLAN_V2_CAPS &&
            !(a.aq_required & IAVF_FLAG_AQ_GET_OFFLOAD_VLAN_V2_CAPS));
    send_error = 0;
    netdev_lock(&dev);
    REQUIRE(iavf_close(&dev) == 0 && a.state == __IAVF_DOWN && !a.current_op &&
            !(a.aq_required & IAVF_FLAG_AQ_GET_OFFLOAD_VLAN_V2_CAPS) &&
            !iavf_find_filter(&a, addresses[1]));
    REQUIRE(iavf_open(&dev) == 0);
    netdev_unlock(&dev);
    filter = iavf_find_filter(&a, addresses[1]);
    REQUIRE(filter && filter->add && filter->is_primary && !pf[1]);
    return filter;
}

static void async_primary_retry(void)
{
    struct iavf_mac_filter *filter = reopen_before_vlan_caps();
    send_error = EIO;
    watchdog();
    REQUIRE(!a.current_op);
    CHECK("async failure rearms the hardware primary while dev_addr still differs",
          filter->add && filter->is_primary &&
          (a.aq_required & IAVF_FLAG_AQ_ADD_MAC_FILTER));
    send_error = 0;
    watchdog();
    ack_add();
    CHECK("async retry sends PRIMARY and its ACK synchronizes dev_addr",
          pf[1] && adds[1] == 1 && attempted_adds[1] == 2 &&
          types[1] == VIRTCHNL_ETHER_ADDR_PRIMARY && primary_is(1));
    discard();
}

static void start_with_rejected_uc_promotion(void)
{
    reset_harness();
    a.state = __IAVF_RUNNING;
    desired(0);
    desired(1);
    sync_lists();
    drain();
    struct iavf_mac_filter *filter = iavf_find_filter(&a, addresses[1]);
    REQUIRE(filter && !filter->is_primary && !filter->is_new_mac && pf[1]);
    reject_next_add = true;
    REQUIRE(set_mac(1) == -EACCES && poll_calls == 1 && !reject_next_add);
    REQUIRE(!filter->add && filter->is_primary && !filter->is_new_mac && primary_is(0) &&
            !a.current_op && !(a.aq_required & IAVF_FLAG_AQ_ADD_MAC_FILTER));
}

static void stale_uc_retry(bool fail_first)
{
    u8 vf_reply[IAVF_VIRTCHNL_VF_RESOURCE_SIZE] = {0};
    start_with_rejected_uc_promotion();
    struct iavf_mac_filter *filter = iavf_find_filter(&a, addresses[1]);
    witness_reset_filters(&a);
    memset(pf, 0, sizeof(pf));
    memset(attempted_adds, 0, sizeof(attempted_adds));
    a.aq_required |= IAVF_FLAG_AQ_GET_CONFIG;
    watchdog();
    REQUIRE(a.current_op == VIRTCHNL_OP_GET_VF_RESOURCES);
    ether_addr_copy(vf_reply, addresses[0]);
    witness_complete(&a, VIRTCHNL_OP_GET_VF_RESOURCES, 0, vf_reply, sizeof(vf_reply));
    REQUIRE(filter->add && filter->is_primary && !filter->add_handled);
    send_error = fail_first ? EIO : 0;
    watchdog();
    CHECK(fail_first ? "the locally failed first request retains the original wire types" :
                      "the successful first request retains the original wire types",
          attempted_adds[0] == 1 && attempted_adds[1] == 1 &&
          attempted_types[0] == VIRTCHNL_ETHER_ADDR_PRIMARY &&
          attempted_types[1] == VIRTCHNL_ETHER_ADDR_PRIMARY);
    if (fail_first) {
        REQUIRE(!a.current_op && !pf[0] && !pf[1]);
        CHECK("async local failure rearms and reclassifies the stale UC",
              filter->add && !filter->is_primary &&
              (a.aq_required & IAVF_FLAG_AQ_ADD_MAC_FILTER));
        send_error = 0;
        watchdog();
        CHECK("retry carries valid PRIMARY and EXTRA types on the wire",
              pf[0] && pf[1] && attempted_adds[0] == 2 && attempted_adds[1] == 2 &&
              types[0] == VIRTCHNL_ETHER_ADDR_PRIMARY &&
              types[1] == VIRTCHNL_ETHER_ADDR_EXTRA);
    }
    ack_add();
    CHECK(fail_first ? "retry ACK handles the UC without promoting it" :
                      "successful first-request ACK leaves the existing filter type alone",
          pf[1] && filter->add_handled && primary_is(0) && !a.current_op &&
          (fail_first ? !filter->is_primary : filter->is_primary));
    discard();
}

static void synchronous_rollback_excludes_dev_addr_alias(void)
{
    reopen_before_vlan_caps();
    REQUIRE(ether_addr_equal(dev.dev_addr, addresses[0]) &&
            ether_addr_equal(a.hw.mac.addr, addresses[1]));
    send_error = EIO;
    int ret = set_mac(0);
    CHECK("synchronous failure excludes the requested address even when it equals dev_addr",
          ret == -EIO && primary_is(0) && !poll_calls && !a.current_op &&
          !iavf_find_filter(&a, addresses[0]) && attempted_adds[0] == 2 &&
          attempted_types[0] == VIRTCHNL_ETHER_ADDR_PRIMARY &&
          !(a.aq_required & IAVF_FLAG_AQ_ADD_MAC_FILTER));
    discard();
}

static void synchronous_retry_uses_the_restored_primary(void)
{
    start_with_rejected_uc_promotion();
    desired(6);
    desired(7);
    sync_lists();
    drain();
    reject_next_add = true;
    REQUIRE(set_mac(7) == -EACCES && poll_calls == 2);

    struct iavf_mac_filter *primary = iavf_find_filter(&a, addresses[0]);
    struct iavf_mac_filter *stale = iavf_find_filter(&a, addresses[1]);
    struct iavf_mac_filter *old_hw = iavf_find_filter(&a, addresses[6]);
    struct iavf_mac_filter *unrelated = iavf_find_filter(&a, addresses[7]);
    REQUIRE(primary && stale && old_hw && unrelated);
    REQUIRE(!primary->is_primary && !primary->is_new_mac && !stale->is_new_mac &&
            stale->is_primary && unrelated->is_primary && !unrelated->add);
    /* Stage acknowledged records for replay. A different reported hw address
     * makes the previous netdev primary distinct from the pending DEL.
     */
    ether_addr_copy(a.hw.mac.addr, addresses[6]);
    primary->add = true;
    stale->add = true;
    send_error = EIO;
    int ret = set_mac(3);
    CHECK("synchronous error restores the netdev MAC and excludes the requested change",
          ret == -EIO && primary_is(0) && poll_calls == 2 && !a.current_op &&
          !iavf_find_filter(&a, addresses[3]) && attempted_adds[3] == 1);
    CHECK("synchronous error classifies an eligible member as the restored primary",
          primary->add && primary->is_primary && attempted_types[0] == VIRTCHNL_ETHER_ADDR_EXTRA &&
          (a.aq_required & IAVF_FLAG_AQ_ADD_MAC_FILTER));
    CHECK("synchronous error preserves and reclassifies another failed batch member",
          stale->add && !stale->is_primary && !stale->remove &&
          attempted_types[1] == VIRTCHNL_ETHER_ADDR_PRIMARY);
    CHECK("synchronous error leaves the unrelated stale type and pending DEL alone",
          unrelated->is_primary && !unrelated->add && old_hw->remove && !old_hw->add &&
          attempted_adds[7] == 2 && attempted_adds[6] == 1);
    send_error = 0;
    watchdog();
    ack_add();
    CHECK("synchronous rollback replays the surviving PRIMARY and EXTRA on the wire",
          adds[0] == 2 && types[0] == VIRTCHNL_ETHER_ADDR_PRIMARY &&
          adds[1] == 2 && types[1] == VIRTCHNL_ETHER_ADDR_EXTRA &&
          attempted_adds[3] == 1 && attempted_adds[7] == 2 && primary_is(0));
    discard();
}

int main(void)
{
    async_primary_retry();
    stale_uc_retry(true);
    stale_uc_retry(false);
    synchronous_rollback_excludes_dev_addr_alias();
    synchronous_retry_uses_the_restored_primary();
    printf("RESULT passes=%d failures=%d\n", passes, failures);
    return failures ? 1 : 0;
}
'''


def section(source, start, end):
    begin = source.index(start)
    return source[begin:source.index(end, begin)].rstrip()


def build_source(source, virt, header, core):
    build = runpy.run_path(str(HERE / 'check-v3-regressions.py'))['build']
    extract = runpy.run_path(str(HERE / 'kernel_stubs.py'))['function']
    code = build(source, core, virt, header)
    code = code.replace('u8 dev_addr[6];', 'u8 dev_addr[6],perm_addr[6];', 1)
    code = code.replace('struct iavf_vlan_filter { struct list_head list; };',
                        'struct iavf_vlan_filter { struct list_head list; int state; };')
    code = code.replace('void *vf_res;bool link_up;', 'void *vf_res;bool link_up;u8 vlan_v2_caps[8];')
    code = code.replace('mac_filter_list,vlan_filter_list,cloud_filter_list;',
                        'mac_filter_list,vlan_filter_list,cloud_filter_list,fdir_list_head,adv_rss_list_head;')
    code = code.replace('INIT_LIST_HEAD(&a.cloud_filter_list);',
                        'INIT_LIST_HEAD(&a.cloud_filter_list);'
                        'INIT_LIST_HEAD(&a.fdir_list_head);INIT_LIST_HEAD(&a.adv_rss_list_head);')
    code = re.sub(r'^static void iavf_down\([^\n]*\n', 'void iavf_down(struct iavf_adapter *p);\n', code, flags=re.M)
    code = code.replace(' const struct virtchnl_ether_addr_list *q=(void *)msg;(void)p;(void)len;\n',
                        INSTRUMENT_SEND)
    sync = '\n\n'.join(extract(source, name) for name in
                       ('iavf_is_mac_set_handled', 'iavf_mac_change_done', 'iavf_set_mac_sync'))
    code = re.sub(r'^static int iavf_set_mac_sync\([^\n]*\n', lambda _: sync + '\n',
                  code, flags=re.M)
    # Capabilities and MAC dispatch execute the source's leading branches.
    dispatch = section(extract(source, 'iavf_process_aq_command'),
                       'static int iavf_process_aq_command', '\n\tif (adapter->aq_required & IAVF_FLAG_AQ_ADD_VLAN_FILTER)')
    dispatch += '\n\treturn -EAGAIN;\n}\n'
    code = re.sub(r'^static int iavf_process_aq_command\([^\n]*\n',
                  'static int iavf_process_aq_command(struct iavf_adapter *p);\n', code, flags=re.M)
    snippets = '\n\n'.join(extract(source, name)
                           for name in ('iavf_clear_mac_filters', 'iavf_down', 'iavf_close'))
    snippets += '\n\n' + extract(virt, 'iavf_send_vf_offload_vlan_v2_msg') + '\n' + dispatch
    completion = extract(virt, 'iavf_virtchnl_completion')
    failure = section(completion, '\t\tcase VIRTCHNL_OP_ADD_ETH_ADDR:',
                      '\n\t\tcase VIRTCHNL_OP_DEL_ETH_ADDR:')
    success = completion[completion.index('\n\tswitch (v_opcode) {\n\tcase VIRTCHNL_OP_ADD_ETH_ADDR:'):]
    snippets += (
        '\nstatic void witness_complete(struct iavf_adapter *adapter, int v_opcode, int v_retval, u8 *msg, u16 msglen) {\n'
        ' struct net_device *netdev = adapter->netdev;\n'
        ' if (v_retval) {\n switch (v_opcode) {\n' + failure + '\n }\n }\n switch (v_opcode) {\n'
        + section(success, '\tcase VIRTCHNL_OP_ADD_ETH_ADDR:', '\n\tcase VIRTCHNL_OP_GET_STATS:')
        + '\n' + section(success, '\tcase VIRTCHNL_OP_GET_VF_RESOURCES:', '\n\tcase VIRTCHNL_OP_GET_SUPPORTED_RXDIDS:')
        + '\n' + section(success, '\tcase VIRTCHNL_OP_DISABLE_QUEUES:', '\n\tcase VIRTCHNL_OP_VERSION:')
        + '\n }\n adapter->current_op = VIRTCHNL_OP_UNKNOWN;\n}\n'
    )
    reset_filters = section(extract(source, 'iavf_reset_step'), '\t/* Delete filter for the current MAC address', '\n\tspin_unlock_bh(&adapter->mac_vlan_list_lock);')
    snippets += '\nstatic void witness_reset_filters(struct iavf_adapter *adapter) {\n struct iavf_mac_filter *f, *ftmp;\n' + reset_filters + '\n}\n'
    code = code.replace('static bool pf[20]', EXTRA + '\nstatic bool pf[20]', 1)
    code = code[:code.index('int main(void) {')] + '\n' + snippets + '\n' + CASES
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel-context', type=Path, required=True)
    parser.add_argument('--revision', help='read sources from this exact Git revision')
    parser.add_argument('--cc', default='cc')
    parser.add_argument('--keep-c', type=Path)
    parser.add_argument('--json', type=Path)
    args = parser.parse_args()
    read_source = runpy.run_path(str(HERE / 'check-stale-mac-add.py'))['read_source']
    inputs = [read_source(args.kernel_context, path, args.revision) for path in PATHS]
    code = build_source(*inputs)
    if args.keep_c:
        args.keep_c.write_text(code)
    with tempfile.TemporaryDirectory(prefix='iavf-mac-retry-') as tmp:
        c, binary = Path(tmp) / 'test.c', Path(tmp) / 'test'
        c.write_text(code)
        subprocess.run([args.cc, '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-function', '-Wno-unused-variable', '-Wno-unused-parameter',
                        '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
                        str(c), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], capture_output=True, text=True)
    report = {
        'revision': args.revision or 'working tree',
        'source_sha256': {path: hashlib.sha256(value.encode()).hexdigest()
                          for path, value in zip(PATHS, inputs)},
        'returncode': result.returncode,
        'sanitizers': True,
        'passes': result.stdout.count('PASS '),
        'failures': result.stdout.count('FAIL '),
        'stdout': result.stdout,
        'stderr': result.stderr,
        'limits': 'Source slices with userspace API and PF stubs. Wire type assertions inspect '
                  'serialized requests. A mock PF ACK does not establish hardware or dataplane behavior.',
    }
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + '\n')
    print(result.stdout, end='')
    print(result.stderr, end='')
    return result.returncode


if __name__ == '__main__':
    raise SystemExit(main())

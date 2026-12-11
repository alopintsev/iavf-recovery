#!/usr/bin/env python3
"""Check replacement of an unsent MAC ADD at the ICE VF address limit.

Compile exact VF/core/PF source functions with bounded userspace API stubs.
Requires Python3 and a GNU C11 compiler. Does not access devices or need root.
Exit0: wanted replacement is installed; exit1: regression; exit2: setup error.
Use --revision to compare immutable Git revisions without changing a checkout.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from kernel_stubs import function, mac_add_call, PRELUDE

COMMON = r'''
#include <assert.h>
typedef uint16_t u16;
#define ETH_ALEN 6
#define kfree free
#define kzalloc_obj(p,f) calloc(1,sizeof(p))
#define kzalloc(n,f) calloc(1,n)
#define GFP_ATOMIC 0
#define dev_err(...) ((void)0)
#define dev_err_ratelimited(...) ((void)0)
#define dev_dbg(...) ((void)0)
#define dev_warn(...) ((void)0)
#define spin_lock_bh(p) ((void)0)
#define spin_unlock_bh(p) ((void)0)
#define IAVF_MAX_AQ_BUF_SIZE 4096
#define IAVF_FLAG_AQ_ADD_MAC_FILTER 1
#define IAVF_FLAG_AQ_DEL_MAC_FILTER 2
#define IAVF_FLAG_AQ_CONFIGURE_PROMISC_MODE 4
#define ether_addr_equal(x,y) (memcmp(x,y,6)==0)
#define ether_addr_copy(x,y) memcpy(x,y,6)
#define netdev_priv(d) ((d)->priv)
struct netdev_hw_addr { struct list_head list; u8 addr[6]; int refcount,sync_cnt; };
struct netdev_hw_addr_list { struct list_head list; };
struct net_device { struct netdev_hw_addr_list uc,mc; void *priv; u8 dev_addr[6]; };
struct iavf_mac_filter { struct list_head list; u8 macaddr[6]; bool add,remove,is_primary,is_new_mac,add_handled; };
struct iavf_adapter { struct net_device *netdev; struct list_head mac_filter_list; int current_op,aq_required; struct { struct {u8 addr[6];} mac; } hw; struct {u16 vsi_id;} *vsi_res; };
struct device {}; struct ice_pf {}; struct ice_vsi {};
struct ice_vf { struct ice_pf *pf; bool trusted; int num_mac; u8 dev_lan_addr[6]; };
static struct ice_vsi active_vsi; static struct ice_pf pf; static struct ice_vf vf={.pf=&pf};
static bool table[256]; static int send_error,reply_status,reply_op,num_sent,first_sent,second_sent,cfg_calls;
#define VIRTCHNL_OP_UNKNOWN 0
enum virtchnl_ops {VIRTCHNL_OP_ADD_ETH_ADDR=10,VIRTCHNL_OP_DEL_ETH_ADDR};
enum virtchnl_status_code {VIRTCHNL_STATUS_SUCCESS=0,VIRTCHNL_STATUS_ERR_PARAM=-5,VIRTCHNL_STATUS_ERR_ADMIN_QUEUE_ERROR=-53};
#define virtchnl_struct_size(p,m,c) (12U+sizeof((p)->m[0])*(c))
#define iavf_promiscuous_mode_changed(a) false
#define ice_pf_to_dev(pf) NULL
#define ice_is_vf_trusted(vf) ((vf)->trusted)
#define ice_vc_isvalid_vsi_id(vf,id) ((id)==1)
#define test_bit(bit,ptr) 1
#define ice_get_vf_vsi(vf) (&active_vsi)
#define is_broadcast_ether_addr(p) ((p)[0]==255)
#define is_zero_ether_addr(p) ((p)[0]==0)
#define is_unicast_ether_addr(p) (!((p)[0]&1))
#define ice_can_vf_change_mac(vf) false
#define ice_vf_update_mac_lldp_num(...) ((void)0)
#define ice_vfhw_mac_add(...) ((void)0)
#define ice_vfhw_mac_del(...) ((void)0)
#define ICE_FWD_TO_VSI 0
/* The only MACs programmed by these requests are distinct, ordinary multicast groups. */
static int ice_fltr_add_mac(struct ice_vsi *vsi,const u8 *addr,int mode) {
 cfg_calls++; if(table[addr[5]])return -EEXIST; table[addr[5]]=true; return 0;
}
static int ice_fltr_remove_mac(struct ice_vsi *vsi,const u8 *addr,int mode) {
 if(!table[addr[5]])return -ENOENT; table[addr[5]]=false; return 0;
}
static int ice_vc_send_msg_to_vf(struct ice_vf *vf,int op,int status,void *msg,int len){reply_status=status;reply_op=op;return 0;}
/* RC and deletion semantics of the core list in a no-concurrency, single-owner snapshot. */
static int __hw_addr_del_entry(struct netdev_hw_addr_list *list, struct netdev_hw_addr *ha, bool global, bool sync) {
 assert(!global&&!sync); if(!--ha->refcount){list_del(&ha->list);free(ha);}return 0;
}
'''

TRANSPORT = r'''
static int iavf_send_pf_msg(struct iavf_adapter *a, int op, u8 *data, size_t len) {
 struct virtchnl_ether_addr_list *q=(void *)data;
 num_sent=q->num_elements; first_sent=q->list[0].addr[5];second_sent=num_sent>1?q->list[1].addr[5]:-1;
 if(send_error){send_error=0;return -EIO;}
 return ice_vc_handle_mac_addr_msg(&vf, data, op==VIRTCHNL_OP_ADD_ETH_ADDR);
}
'''

CASE = r'''
static struct net_device dev;static struct iavf_adapter a;static typeof(*a.vsi_res) res={.vsi_id=1};
static struct netdev_hw_addr *join_group(int id){struct netdev_hw_addr *h=calloc(1,sizeof(*h));
 h->addr[0]=1;h->addr[2]=0x5e;h->addr[5]=id;h->refcount=1;list_add_tail(&h->list,&dev.mc.list);return h;}
static void sync_mode(void){ assert(!iavf_set_rx_mode(&dev,&dev.uc,&dev.mc)); }
static void complete(void){ assert(reply_op==a.current_op);if(reply_op==VIRTCHNL_OP_ADD_ETH_ADDR){
 if(reply_status)iavf_mac_add_reject(&a);else iavf_mac_add_ok(&a);}
 a.current_op=0;reply_op=0; }
int main(void){
 INIT_LIST_HEAD(&dev.uc.list);INIT_LIST_HEAD(&dev.mc.list);INIT_LIST_HEAD(&a.mac_filter_list);
 dev.priv=&a;a.netdev=&dev;a.vsi_res=&res;dev.dev_addr[0]=2;memcpy(a.hw.mac.addr,dev.dev_addr,6);
 memcpy(vf.dev_lan_addr,dev.dev_addr,6);
 /* ICE installs the primary and broadcast filters before VF requests. */
 table[0]=table[255]=true;vf.num_mac=2;
 for(int i=1;i<=15;i++)join_group(i); sync_mode();
 assert(!iavf_add_ether_addrs(&a));complete();assert(vf.num_mac==17 && cfg_calls==15);
 struct netdev_hw_addr *x=join_group(18);sync_mode();send_error=1;
 assert(iavf_add_ether_addrs(&a)==-EIO && !table[18] && !a.current_op);
 int retry_x=iavf_find_filter(&a,x->addr)->add;
 x->refcount--;struct netdev_hw_addr *y=join_group(19);sync_mode();
 assert(a.aq_required==(IAVF_FLAG_AQ_ADD_MAC_FILTER|IAVF_FLAG_AQ_DEL_MAC_FILTER));
 int cfg_before=cfg_calls;assert(!one_aq(&a));int count=num_sent, first=first_sent,second=second_sent,error=reply_status;
 complete();assert(!one_aq(&a));if(reply_op)complete();
 sync_mode();assert(!a.aq_required && y->sync_cnt==1);
 printf("retry_X=%d next_ADD_count=%d first=%d second=%d PF_status=%d PF_add_calls=%d Y_configured=%d Y_listed=%d Y_sync=%d pending=%d\n",
 retry_x,count,first,second,error,cfg_calls-cfg_before,table[19],!!iavf_find_filter(&a,y->addr),y->sync_cnt,a.aq_required);
 bool passed=table[19] && iavf_find_filter(&a,y->addr) && !table[18];
 printf("%s wanted replacement Y installed without stale X\n",passed?"PASS":"FAIL");
 struct netdev_hw_addr *ha,*next;struct iavf_mac_filter *f,*fn;
 list_for_each_entry_safe(ha,next,&dev.uc.list,list){list_del(&ha->list);free(ha);}
 list_for_each_entry_safe(ha,next,&dev.mc.list,list){list_del(&ha->list);free(ha);}
 list_for_each_entry_safe(f,fn,&a.mac_filter_list,list){list_del(&f->list);free(f);}
 return passed?0:1;
}
'''

def read_source(root, path, revision):
    if revision is None and (root / path).is_file():
        return (root / path).read_text()
    return subprocess.check_output(
        ['git', '-C', str(root), 'show', (revision or 'HEAD') + ':' + path],
        text=True,
    )


def build(inputs):
    m, v, p, c, h, ph = (inputs[name] for name in
                        ['main', 'virtchnl', 'ice', 'core', 'virtchnl_header', 'ice_header'])
    emitted = [PRELUDE.split('#define IFF_UP')[0], COMMON]
    for name in ['virtchnl_ether_addr', 'virtchnl_ether_addr_list']:
        match = re.search(r'^struct ' + name + r' \{.*?^\};', h, re.S | re.M)
        if not match:
            raise ValueError('missing protocol structure: ' + name)
        emitted.append(match[0])
    emitted.append(re.search(r'^#define ICE_MAX_MACADDR_PER_VF\s+\d+', ph, re.M)[0])
    emitted.extend(function(p, name) for name in [
        'ice_is_mc_lldp_eth_addr', 'ice_vc_can_add_mac', 'ice_vc_add_mac_addr',
        'ice_vc_del_mac_addr', 'ice_vc_handle_mac_addr_msg'])
    emitted.extend([TRANSPORT, function(c, '__hw_addr_sync_dev'),
                    'static struct ' + function(m, 'iavf_find_filter')])
    emitted.extend(function(m, name) for name in [
        'iavf_add_filter', 'iavf_addr_sync', 'iavf_addr_unsync', 'iavf_set_rx_mode'])
    emitted.append('static void ' + function(v, 'iavf_set_mac_addr_type'))
    emitted.extend(function(v, name) for name in [
        'iavf_add_ether_addrs', 'iavf_del_ether_addrs',
        'iavf_mac_add_ok', 'iavf_mac_add_reject'])
    dispatcher = function(m, 'iavf_process_aq_command')
    branches = re.findall(
        r'\tif \(adapter->aq_required & IAVF_FLAG_AQ_(?:ADD|DEL)_MAC_FILTER\) \{[^}]+\}',
        dispatcher,
    )
    if len(branches) != 2 or 'AQ_ADD_MAC_FILTER' not in branches[0]:
        raise ValueError('unsupported MAC command dispatch order')
    emitted.extend(['static int one_aq(struct iavf_adapter *adapter){',
                    *branches, 'return -1;}',
                    CASE.replace('iavf_add_ether_addrs(&a)', mac_add_call(v, '&a'))])
    return '\n'.join(emitted)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--kernel-context', type=Path, required=True)
    ap.add_argument('--revision', help='read every input from this Git revision')
    ap.add_argument('--cc', default='cc')
    ap.add_argument('--sanitizers', action='store_true')
    ap.add_argument('--keep-c', type=Path)
    ap.add_argument('--json', type=Path)
    args = ap.parse_args()
    paths = {
        'main': 'drivers/net/ethernet/intel/iavf/iavf_main.c',
        'virtchnl': 'drivers/net/ethernet/intel/iavf/iavf_virtchnl.c',
        'core': 'net/core/dev_addr_lists.c',
        'ice': 'drivers/net/ethernet/intel/ice/virt/virtchnl.c',
        'virtchnl_header': 'include/linux/net/intel/virtchnl.h',
        'ice_header': 'drivers/net/ethernet/intel/ice/virt/virtchnl.h',
    }
    inputs = {key: read_source(args.kernel_context, path, args.revision)
              for key, path in paths.items()}
    code = build(inputs)
    if args.keep_c:
        args.keep_c.write_text(code)
    with tempfile.TemporaryDirectory(prefix='iavf-stale-add-') as tmp:
        c, binary = Path(tmp) / 'test.c', Path(tmp) / 'test'
        c.write_text(code)
        flags = ['-std=gnu11', '-Werror']
        if args.sanitizers:
            flags += ['-fsanitize=address,undefined', '-fno-omit-frame-pointer']
        subprocess.run([args.cc, *flags, str(c), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], capture_output=True, text=True)
    report = {
        'revision': args.revision or 'working tree',
        'source_sha256': {paths[key]: hashlib.sha256(value.encode()).hexdigest()
                          for key, value in inputs.items()},
        'returncode': result.returncode,
        'passed': result.returncode == 0 and not result.stderr,
        'sanitizers': args.sanitizers,
        'stdout': result.stdout,
        'stderr': result.stderr,
        'limits': 'Userspace API/transport/filter-table stubs; exact source-extracted VF/core/PF logic. No live hardware or kernel concurrency.',
    }
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + '\n')
    print(result.stdout, end='')
    print(result.stderr, end='')
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print('SETUP ERROR:', error)
        raise SystemExit(2)

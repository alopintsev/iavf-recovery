#!/usr/bin/env python3
"""Compile exact driver/core functions against bounded allocation/PF stubs.

Exercises MAC ADD/DEL records, error propagation, retries and resource ownership.
Does not emulate real PF/DMA, scheduler, RTNL/spinlock or rb-tree/RCU machinery.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

OLD = runpy.run_path(str(Path(__file__).with_name('kernel_stubs.py')))
extract = OLD['function']
mac_add_call = OLD['mac_add_call']

EXTRA = r'''
static int mac_allocations, fail_mac_at;
static void *mac_allocate(size_t size) {
 mac_allocations++;
 return mac_allocations==fail_mac_at?NULL:calloc(1,size);
}
#undef kzalloc_obj
#define kzalloc_obj(p,g) mac_allocate(sizeof(p))
static bool iavf_promiscuous_mode_changed(struct iavf_adapter *p) { (void)p;return false; }
static int __hw_addr_del_entry(struct netdev_hw_addr_list *list, struct netdev_hw_addr *ha, bool global, bool sync) {
 (void)list;(void)global;(void)sync;
 if (!--ha->refcount) { list_del(&ha->list);free(ha); }
 return 0;
}
static void iavf_configure_tx(struct iavf_adapter *p) { (void)p; }
static void iavf_configure_rx(struct iavf_adapter *p) { (void)p; }
#define IAVF_DESC_UNUSED(r) ((void)(r),0)
static void iavf_alloc_rx_buffers(struct iavf_ring *r,int n) { (void)r;(void)n; }
#define IAVF_MAX_AQ_BUF_SIZE 4096
#define VIRTCHNL_OP_ADD_ETH_ADDR 42
#define VIRTCHNL_OP_DEL_ETH_ADDR 43
#define virtchnl_struct_size(p,m,n) (sizeof(*(p))+(n)*sizeof((p)->m[0]))
#define kzalloc(size,flags) calloc(1,size)
#define dev_warn(...) ((void)0)
struct virtchnl_ether_addr { unsigned char addr[6]; };
struct virtchnl_ether_addr_list { unsigned short vsi_id,num_elements;struct virtchnl_ether_addr list[]; };
static bool pf[6];
static int adds[6], dels[6];
static int send_error,pf_capacity,rejected_adds;
static void iavf_set_mac_addr_type(struct virtchnl_ether_addr *e,struct iavf_mac_filter *f) { (void)e;(void)f; }
static int iavf_send_pf_msg(struct iavf_adapter *p,int op,u8 *msg,size_t len) {
 const struct virtchnl_ether_addr_list *q=(void *)msg;(void)p;(void)len;
 if(send_error)return -send_error;
 if(op==VIRTCHNL_OP_ADD_ETH_ADDR) {
  int total=0;bool next[6];memcpy(next,pf,sizeof(next));
  for(unsigned j=0;j<q->num_elements;j++)for(int i=0;i<6;i++)
   if(ether_addr_equal(q->list[j].addr,addresses[i]))next[i]=true;
  for(int i=0;i<6;i++)total+=next[i];
  if(total>pf_capacity){rejected_adds++;return -ENOSPC;}
 }
 for(unsigned j=0;j<q->num_elements;j++)for(int i=0;i<6;i++)if(ether_addr_equal(q->list[j].addr,addresses[i])) {
  if(op==VIRTCHNL_OP_ADD_ETH_ADDR){pf[i]=true;adds[i]++;}
  if(op==VIRTCHNL_OP_DEL_ETH_ADDR){pf[i]=false;dels[i]++;}
 }
 return 0;
}
'''

WRAPPERS = r'''
static void __dev_uc_unsync(struct net_device *d,int (*cb)(struct net_device *,const u8 *)) {
 if(!addr_held)bad_lock++;
 __hw_addr_unsync_dev(&d->uc,d,cb);
}
static void __dev_mc_unsync(struct net_device *d,int (*cb)(struct net_device *,const u8 *)) {
 if(!addr_held)bad_lock++;
 __hw_addr_unsync_dev(&d->mc,d,cb);
}
static int __dev_uc_sync(struct net_device *d,int (*sync)(struct net_device *,const u8 *),int (*unsync)(struct net_device *,const u8 *)) {
 return __hw_addr_sync_dev(&d->uc,d,sync,unsync);
}
static int __dev_mc_sync(struct net_device *d,int (*sync)(struct net_device *,const u8 *),int (*unsync)(struct net_device *,const u8 *)) {
 return __hw_addr_sync_dev(&d->mc,d,sync,unsync);
}
'''

CASES = r'''
static void init(void) {
 jiffies=0;
 memset(&a,0,sizeof(a));memset(&dev,0,sizeof(dev));memset(vectors,0,sizeof(vectors));
 memset(irq_owned,0,sizeof(irq_owned));memset(pf,0,sizeof(pf));memset(adds,0,sizeof(adds));memset(dels,0,sizeof(dels));
 rtnl_held=netdev_held=addr_held=finish_pending=reset_pending=tx_alloc=rx_alloc=false;
 bad_lock=bad_irq=setup_error=starts=irq_calls=errors=mac_locked=mac_allocations=fail_mac_at=0;fail_irq=-1;
 send_error=rejected_adds=0;pf_capacity=6;
 dev=(struct net_device){.reg_state=1,.flags=IFF_UP,.present=true,.addr_initialized=true,.priv=&a};
 pci.priv=&a;a.netdev=&dev;a.pdev=&pci;a.state=__IAVF_DOWN;a.num_active_queues=3;a.num_msix_vectors=5;
 a.msix_entries=entries;a.q_vectors=vectors;a.vf_res=vf_res;a.vsi_res=&vsi;
 for(int i=0;i<5;i++)entries[i].vector=i;
 for(int i=0;i<4;i++)vectors[i].tx.ring=vectors[i].rx.ring=(void *)1;
 memcpy(a.hw.mac.addr,addresses[0],6);memcpy(dev.dev_addr,addresses[0],6);
 INIT_LIST_HEAD(&dev.uc.list);INIT_LIST_HEAD(&dev.mc.list);
 INIT_LIST_HEAD(&a.mac_filter_list);INIT_LIST_HEAD(&a.vlan_filter_list);INIT_LIST_HEAD(&a.cloud_filter_list);
}
static struct netdev_hw_addr_list *which(int i) {return addresses[i][0]&1?&dev.mc:&dev.uc;}
static struct netdev_hw_addr *desired(int i) {
 struct netdev_hw_addr *h=calloc(1,sizeof(*h));memcpy(h->addr,addresses[i],6);h->refcount=1;
 list_add_tail(&h->list,&which(i)->list);return h;
}
static void sync_lists(void) {
 netdev_held=true;netif_addr_lock_bh(&dev);
 iavf_set_rx_mode(&dev,&dev.uc,&dev.mc);
 netif_addr_unlock_bh(&dev);netdev_held=false;
}
static void drain(void) {
 for(int n=0;n<12;n++) {
  if(a.aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER) {
   iavf_add_ether_addrs(&a);iavf_mac_add_ok(&a);a.current_op=0;
  } else if(a.aq_required&IAVF_FLAG_AQ_DEL_MAC_FILTER) {
   iavf_del_ether_addrs(&a);a.current_op=0;
  } else break;
 }
}
static void tick(void) {
 jiffies+=2000;
 drain();a.aq_required=0;netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 if(finish_pending){finish_pending=false;iavf_finish_config(&a.finish_config);}drain();
}
static bool resources_empty(void) {
 if(tx_alloc||rx_alloc)return false;
 for(int i=0;i<5;i++)if(irq_owned[i])return false;
 return !bad_irq&&!bad_lock;
}
static void discard(void) {
 struct iavf_mac_filter *f,*n;
 list_for_each_entry_safe(f,n,&a.mac_filter_list,list){list_del(&f->list);free(f);}
 for(int i=0;i<2;i++) {
  struct netdev_hw_addr_list *l=i?&dev.mc:&dev.uc;struct netdev_hw_addr *h,*next;
  list_for_each_entry_safe(h,next,&l->list,list){list_del(&h->list);free(h);}
 }
}
static int failures,passes;
#define CHECK(name,condition) do {bool ok=(condition);printf("%s %s\n",ok?"PASS":"FAIL",name);if(ok)passes++;else failures++;}while(0)
int main(void) {
 struct netdev_hw_addr *h;
 for(int id=1;id<=2;id++)for(int prepared=0;prepared<2;prepared++) {
  init();struct netdev_hw_addr *h=desired(id);sync_lists();drain();
  /* ADD(A) was acknowledged; user then drops its final non-sync reference. */
  h->refcount--;if(prepared)sync_lists();
  iavf_finish_config(&a.finish_config);drain();
  CHECK(prepared?"pending DEL survives recovery":"stale synced address is removed from PF",!pf[id]&&dels[id]==1&&!bad_lock);
  discard();
 }
 init();desired(0);desired(1);desired(2);sync_lists();a.aq_required=0;
 iavf_finish_config(&a.finish_config);drain();
 CHECK("lost ADD bit rearmed for primary UC MC",pf[0]&&pf[1]&&pf[2]&&!bad_lock);discard();

 for(int scenario=0;scenario<5;scenario++) {
  init();int target;
  if(scenario==0)target=0;
  else if(scenario==1){desired(1);target=1;}
  else if(scenario==2){desired(2);target=2;}
  else if(scenario==3){desired(1);desired(3);target=3;}
  else {desired(2);desired(4);target=4;}
  fail_mac_at=scenario==0?1:(scenario<=2?2:3);
  iavf_finish_config(&a.finish_config);
  CHECK("MAC allocation failure leaves DOWN without resources",a.state==__IAVF_DOWN&&resources_empty());
  fail_mac_at=0;tick();
  CHECK("MAC allocation failure retries without a new RX-mode event",a.state==__IAVF_RUNNING&&pf[target]&&pf[0]&&!bad_lock);
  discard();
 }
 init();desired(0);desired(1);sync_lists();int before=mac_allocations;fail_mac_at=before+2;
 iavf_finish_config(&a.finish_config);drain();
 CHECK("prepared current filters are retained without reallocating",a.state==__IAVF_RUNNING&&pf[0]&&pf[1]&&mac_allocations==before);discard();

 init();desired(0);desired(1);sync_lists();iavf_add_filter(&a,addresses[5]);a.aq_required=0;pf_capacity=2;
 iavf_finish_config(&a.finish_config);drain();
 CHECK("unsent stale ADD cannot consume PF capacity",pf[0]&&pf[1]&&!pf[5]&&!adds[5]&&!rejected_adds);discard();

 init();desired(0);desired(1);sync_lists();send_error=EIO;
 int failed_send=iavf_add_ether_addrs(&a);send_error=0;
 iavf_finish_config(&a.finish_config);drain();
 CHECK("locally failed ADD is replayed during recovery",failed_send==-EIO&&pf[0]&&pf[1]);discard();

 init();desired(0);desired(2);sync_lists();drain();desired(1);fail_mac_at=mac_allocations+1;
 iavf_finish_config(&a.finish_config);drain();
 CHECK("partial UC OOM cannot delete an unvisited current MC",a.state==__IAVF_DOWN&&pf[2]&&!dels[2]);
 fail_mac_at=0;tick();CHECK("current MC survives the subsequent retry",a.state==__IAVF_RUNNING&&pf[1]&&pf[2]);discard();

 init();desired(0);h=desired(2);sync_lists();drain();desired(1);fail_mac_at=mac_allocations+1;
 iavf_finish_config(&a.finish_config);h->refcount--;sync_lists();a.aq_required=0;
 jiffies+=2000;fail_mac_at=0;iavf_finish_config(&a.finish_config);drain();
 CHECK("pending DEL survives a prior acknowledged filter's replay flag",!pf[2]&&dels[2]==1&&pf[1]);discard();

 init();h=desired(2);sync_lists();drain();h->refcount--;sync_lists();desired(1);
 fail_mac_at=mac_allocations+2;iavf_finish_config(&a.finish_config);drain();
 CHECK("failed replay does not destroy an acknowledged pending delete",!pf[2]&&dels[2]==1);
 fail_mac_at=0;tick();CHECK("retry completes current UC after preserving delete",a.state==__IAVF_RUNNING&&pf[1]);discard();

 for(int failure=1;failure<=3;failure++) {
  init();desired(1);desired(2);setup_error=failure<3?failure:0;fail_irq=failure==3?3:-1;
  if(failure==3)vectors[1].tx.ring=vectors[1].rx.ring=NULL;
  iavf_finish_config(&a.finish_config);
  CHECK("descriptor or IRQ failure retains one-owner cleanup",a.state==__IAVF_DOWN&&resources_empty());
  setup_error=0;fail_irq=-1;tick();
  CHECK("resource retry preserves current address set",a.state==__IAVF_RUNNING&&pf[0]&&pf[1]&&pf[2]&&!bad_irq&&!bad_lock);discard();
 }
 init();dev.flags=0;netdev_held=true;int ret=iavf_open(&dev);netdev_held=false;drain();
 CHECK("ordinary ndo_open remains successful",ret==0&&a.state==__IAVF_RUNNING&&pf[0]&&!bad_irq&&!bad_lock);discard();
 init();dev.reg_state=0;dev.addr_initialized=false;a.state=__IAVF_INIT_FAILED;
 netdev_held=true;iavf_disable_vf(&a);netdev_held=false;
 CHECK("early disable avoids an uninitialized address lock",bad_lock==0);discard();
 init();dev.present=false;iavf_finish_config(&a.finish_config);
 CHECK("detached device stays stopped",starts==0);
 dev.present=true;tick();CHECK("watchdog retries after device attach",a.state==__IAVF_RUNNING);discard();
 for(int guard=0;guard<5;guard++) {
  init();if(guard==0)dev.flags=0;if(guard==1)a.flags=IAVF_FLAG_RESET_PENDING;
  if(guard==2)
   a.flags=IAVF_FLAG_RESET_NEEDED;
  if(guard==3)
   a.flags=IAVF_FLAG_PF_COMMS_FAILED;
  if(guard==4)a.crit_section=1UL<<__IAVF_IN_REMOVE_TASK;
  tick();CHECK("watchdog respects administrative reset PF remove guards",starts==0);discard();
 }
 init();dev.present=false;resume_check=true;struct device d={.priv=&pci};iavf_resume(&d);
 CHECK("resume publishes reset intent before RTNL unlock",resume_reset_visible&&!rtnl_held&&!netdev_held);discard();
 printf("RESULT passes=%d failures=%d\n",passes,failures);
 return failures?1:0;
}
'''


def build(source, core, virt):
    driver_names = ['iavf_add_filter','iavf_addr_sync','iavf_addr_unsync','iavf_set_rx_mode',
                    'iavf_request_traffic_irqs','iavf_free_traffic_irqs','iavf_reinit_mac_filters',
                    'iavf_start_queues','iavf_open','iavf_finish_config','iavf_watchdog_step','iavf_configure',
                    'iavf_disable_vf','iavf_resume']
    bodies = extract(source, 'iavf_queue_recovery_ready', optional=True) + '\n'
    bodies += '\n\n'.join(extract(source,n) for n in driver_names)
    senders = '\n\n'.join(extract(virt,n) for n in ['iavf_add_ether_addrs','iavf_del_ether_addrs','iavf_mac_add_ok'])
    flags = sorted(set(re.findall(r'\bIAVF_FLAG_\w+',bodies+senders)))
    defines = '\n'.join(f'#define {name} (1ULL << {i})' for i,name in enumerate(flags))
    p = OLD['PRELUDE']
    p = p.replace('struct net_device {', 'struct netdev_hw_addr { struct list_head list;u8 addr[6];int sync_cnt,refcount; };\nstruct netdev_hw_addr_list { struct list_head list; };\nstruct iavf_ring { int unused; };\nstruct net_device { struct netdev_hw_addr_list uc,mc;u8 dev_addr[6];')
    p += '\n#define netdev_for_each_uc_addr(ha,d) list_for_each_entry(ha,&(d)->uc.list,list)\n#define netdev_for_each_mc_addr(ha,d) list_for_each_entry(ha,&(d)->mc.list,list)\n'
    p = p.replace('struct iavf_adapter {', 'struct vsi_resource { unsigned short vsi_id; };\nstatic struct vsi_resource vsi;\nstruct iavf_adapter { struct vsi_resource *vsi_res;struct iavf_ring rx_rings[3];int current_netdev_promisc_flags_lock;')
    p = p.replace('int reg_state,flags;', 'char name[16];int reg_state,flags;')
    p = p.replace('struct work_struct finish_config,reset_task;', 'void *wq;struct work_struct finish_config,reset_task;')
    for name in ['__dev_uc_unsync','__dev_mc_unsync']:
        p = re.sub(r'^static void '+name+r'\([^\n]+\n','',p,flags=re.M)
    old_addresses = re.search(r'static const u8 addresses\[3\]\[6\]=[^;]+;',p)[0]
    p = p.replace(old_addresses,'static const u8 addresses[6][6]={{2,0,0,0,0,1},{2,0,0,0,0,2},{1,0,0,0,0,3},{2,0,0,0,0,4},{1,0,0,0,0,5},{1,0,0,0,0,6}};')
    core_bodies='\n\n'.join(extract(core,n) for n in ['__hw_addr_sync_dev','__hw_addr_unsync_dev'])
    cases = CASES.replace('iavf_add_ether_addrs(&a)', mac_add_call(virt, '&a'))
    if 'struct netdev_hw_addr_list' not in extract(source,'iavf_set_rx_mode'):
        cases = cases.replace('iavf_set_rx_mode(&dev,&dev.uc,&dev.mc);','iavf_set_rx_mode(&dev);')
    return defines+'\n'+p+EXTRA+core_bodies+WRAPPERS+bodies+senders+cases


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source',type=Path)
    ap.add_argument('--kernel-context',type=Path,required=True,
                    help='Kernel tree containing unchanged core address-list and iavf virtchnl sources')
    ap.add_argument('--keep-c',type=Path)
    ap.add_argument('--json',type=Path)
    ap.add_argument('--sanitizers',action='store_true')
    args=ap.parse_args()
    source=args.source.read_text();core=(args.kernel_context/'net/core/dev_addr_lists.c').read_text()
    virt=(args.kernel_context/'drivers/net/ethernet/intel/iavf/iavf_virtchnl.c').read_text()
    code=build(source,core,virt)
    if args.keep_c:args.keep_c.write_text(code)
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'test.c';binary=Path(d)/'test';p.write_text(code)
        flags=['-fsanitize=address,undefined','-fno-omit-frame-pointer'] if args.sanitizers else []
        subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-Wno-unused-variable',*flags,str(p),'-o',str(binary)],check=True)
        result=subprocess.run([str(binary)],capture_output=True,text=True)
        print(result.stdout,end='');print(result.stderr,end='')
    digest=lambda text:hashlib.sha256(text.encode()).hexdigest()
    summary={'source_sha256':digest(source),'core_sha256':digest(core),'virtchnl_sha256':digest(virt),
             'harness_sha256':digest(Path(__file__).read_text()),'sanitizers':args.sanitizers,
             'returncode':result.returncode,'passes':len(re.findall(r'^PASS ',result.stdout,re.M)),
             'failures':len(re.findall(r'^FAIL ',result.stdout,re.M)),'stdout':result.stdout,'stderr':result.stderr}
    if args.json:args.json.write_text(json.dumps(summary,indent=2)+'\n')
    return result.returncode


if __name__=='__main__':raise SystemExit(main())

"""C kernel-API stand-ins used by source-extraction regressions.

These stand-ins do not emulate real kernel locking, scheduling, DMA or PFs.
"""
import re

def function(source, name, optional=False):
    pattern = r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|/\*[\s\S]*?\*/|//[^\n]*'
    masked = re.sub(pattern, lambda m: ''.join('\n' if c == '\n' else ' ' for c in m[0]), source)
    match = re.search(r'^.*\b' + name + r'\([^;{}]*?\n\{', masked, re.M)
    if not match and optional:
        return ''
    if not match:
        raise ValueError(name)
    start = match.start()
    if source[:start].endswith('static int\n'):
        start -= len('static int\n')
    depth = 0
    for end in range(masked.index('{', match.start()), len(masked)):
        depth += (masked[end] == '{') - (masked[end] == '}')
        if not depth:
            return source[start:end+1]
    raise ValueError(name)


def mac_add_call(source, adapter, rollback='NULL'):
    """Build a harness-only call to either revision's extracted ADD sender."""
    declaration = function(source, 'iavf_add_ether_addrs').split('{', 1)[0]
    parameter_count = declaration.count(',') + 1
    if parameter_count == 1:
        return f'iavf_add_ether_addrs({adapter})'
    if parameter_count == 2:
        return f'iavf_add_ether_addrs({adapter}, {rollback})'
    raise ValueError('unsupported ADD sender declaration')


PRELUDE = r'''
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <limits.h>
/* Test clock uses HZ=1000. Match Linux's unsigned subtraction before the
 * signed wrap-safe comparison in time_after_eq().
 */
static unsigned long jiffies;
#define msecs_to_jiffies(ms) ((unsigned long)(ms))
#define time_after_eq(a,b) ((long)((a) - (b)) >= 0)
typedef uint8_t u8; typedef uint32_t u32; typedef uint64_t u64;
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
struct list_head { struct list_head *next, *prev; };
#define INIT_LIST_HEAD(h) ((h)->next=(h)->prev=(h))
static void list_add_tail(struct list_head *n, struct list_head *h) { n->prev=h->prev;n->next=h;h->prev->next=n;h->prev=n; }
static void list_del(struct list_head *n) { n->prev->next=n->next;n->next->prev=n->prev; }
#define list_for_each_entry(p,h,m) for(p=container_of((h)->next,__typeof__(*p),m); &p->m!=(h); p=container_of(p->m.next,__typeof__(*p),m))
#define list_for_each_entry_safe(p,n,h,m) for(p=container_of((h)->next,__typeof__(*p),m),n=container_of(p->m.next,__typeof__(*p),m); &p->m!=(h);p=n,n=container_of(n->m.next,__typeof__(*n),m))
#define IFF_UP 1
#define NETREG_REGISTERED 1
#define NONQ_VECS 1
#define GFP_ATOMIC 0
#define fallthrough __attribute__((fallthrough))
#define IAVF_VIRTCHNL_VF_RESOURCE_SIZE 8
#define IAVF_AQ_MAX_ERR 10
#define IAVF_NO_RESCHED -1
#define VIRTCHNL_OP_UNKNOWN 0
#define VIRTCHNL_VFR_VFACTIVE 1
#define VIRTCHNL_VFR_COMPLETED 2
#define IAVF_VFGEN_RSTAT 1
#define IAVF_VFGEN_RSTAT_VFR_STATE_MASK 3
#define IAVF_VF_ARQLEN1 2
#define IAVF_VF_ARQLEN1_ARQENABLE_MASK 1
#define __IAVF_IN_REMOVE_TASK 0
#define __IAVF_VSI_DOWN 0
enum { __IAVF_STARTUP,__IAVF_REMOVE,__IAVF_INIT_VERSION_CHECK,__IAVF_INIT_GET_RESOURCES,__IAVF_INIT_EXTENDED_CAPS,__IAVF_INIT_CONFIG_ADAPTER,__IAVF_INIT_SW,__IAVF_INIT_FAILED,__IAVF_RESETTING,__IAVF_COMM_FAILED,__IAVF_DOWN,__IAVF_DOWN_PENDING,__IAVF_TESTING,__IAVF_RUNNING };
struct work_struct { int type; };
struct net_device { int reg_state,flags;bool present,addr_initialized;void *priv; };
struct pci_dev { int dev;void *priv; };
struct device { void *priv; };
struct iavf_hw { u8 mac_addr[6]; struct { u8 addr[6]; } mac; };
struct iavf_mac_filter { struct list_head list;u8 macaddr[6];bool add,add_handled,is_new_mac,is_primary,remove; };
struct iavf_vlan_filter { struct list_head list; };
struct iavf_cloud_filter { struct list_head list; };
struct iavf_q_vector { struct { void *ring; } tx,rx; char name[64];int napi; };
struct msix_entry { int vector; };
struct iavf_adapter {
 struct work_struct finish_config,reset_task;
 struct net_device *netdev; struct pci_dev *pdev;struct iavf_hw hw;
 unsigned long flags,crit_section;u64 aq_required;int state,last_state,num_active_queues,current_op,aq_wait_count;
 unsigned long queue_recovery_retry;bool queue_recovery_failed;
 int mac_vlan_list_lock,cloud_filter_list_lock,num_vlan_filters,num_cloud_filters,num_msix_vectors,down_waitqueue;
 struct list_head mac_filter_list,vlan_filter_list,cloud_filter_list;
 struct { unsigned long state[1]; } vsi;
 struct msix_entry *msix_entries;struct iavf_q_vector *q_vectors;
 void *vf_res;bool link_up;
};
static struct iavf_adapter a;
static struct net_device dev;
static struct pci_dev pci;
static struct iavf_q_vector vectors[4];
static struct msix_entry entries[5];
static unsigned char vf_res[8];
static bool rtnl_held,netdev_held,addr_held,finish_pending,reset_pending,tx_alloc,rx_alloc,irq_owned[5];
static int bad_lock,bad_irq,setup_error,fail_irq,starts,irq_calls,errors,rx_sync[3],expected_filters,mac_locked;
static bool rx_present[3],resume_check,resume_reset_visible;
static const u8 addresses[3][6]={{2,0,0,0,0,1},{2,0,0,0,0,2},{1,0,0,0,0,3}};
#define netdev_priv(d) ((struct iavf_adapter *)(d)->priv)
static void rtnl_lock(void) { rtnl_held=true; }
static void rtnl_unlock(void) { if(resume_check) resume_reset_visible=(a.flags&IAVF_FLAG_RESET_PENDING)&&reset_pending;rtnl_held=false; }
static void netdev_lock(struct net_device *d) { (void)d;netdev_held=true; }
static void netdev_unlock(struct net_device *d) { (void)d;netdev_held=false; }
static void netdev_assert_locked(struct net_device *d) { (void)d;if(!netdev_held)bad_lock++; }
static void netif_addr_lock_bh(struct net_device *d) { if(!d->addr_initialized)bad_lock++;addr_held=true; }
static void netif_addr_unlock_bh(struct net_device *d) { (void)d;addr_held=false; }
static void spin_lock_bh(int *l) { if(l==&a.mac_vlan_list_lock)mac_locked++; }
static void spin_unlock_bh(int *l) { if(l==&a.mac_vlan_list_lock)mac_locked--; }
static void __dev_uc_unsync(struct net_device *d,void *cb) { (void)d;(void)cb;if(!addr_held)bad_lock++;rx_sync[0]=rx_sync[1]=0; }
static void __dev_mc_unsync(struct net_device *d,void *cb) { (void)d;(void)cb;if(!addr_held)bad_lock++;rx_sync[2]=0; }
static bool test_bit(int n,unsigned long *v) { return (*v>>n)&1; }
static void set_bit(int n,unsigned long *v) { *v|=1UL<<n; }
static bool netif_device_present(struct net_device *d) { return d->present; }
static bool netif_running(struct net_device *d) { return d->flags&IFF_UP; }
static void iavf_change_state(struct iavf_adapter *p,int state) { p->last_state=p->state;p->state=state; }
static int netif_set_real_num_rx_queues(struct net_device *d,int n) { (void)d;(void)n;return 0; }
static int netif_set_real_num_tx_queues(struct net_device *d,int n) { (void)d;(void)n;return 0; }
static int register_netdevice(struct net_device *d) { d->reg_state=NETREG_REGISTERED;d->addr_initialized=true;return 0; }
static bool net_ratelimit(void) { return true; }
#define netdev_err(d,...) ((void)(d),(void)++errors)
#define netdev_err_ratelimited netdev_err
#define dev_err(d,...) ((void)(d),(void)++errors)
#define dev_err_ratelimited dev_err
#define dev_info(d,...) ((void)(d))
#define dev_dbg(d,...) ((void)(d))
#define kfree free
#define kzalloc_obj(p,g) calloc(1,sizeof(p))
#define ether_addr_copy(d,s) memcpy(d,s,6)
#define ether_addr_equal(d,s) (!memcmp(d,s,6))
static struct iavf_mac_filter *iavf_find_filter(struct iavf_adapter *p,const u8 *mac) { struct iavf_mac_filter *f;list_for_each_entry(f,&p->mac_filter_list,list)if(ether_addr_equal(f->macaddr,mac))return f;return NULL; }
static void iavf_schedule_finish_config(struct iavf_adapter *p) { if(!test_bit(__IAVF_IN_REMOVE_TASK,&p->crit_section))finish_pending=true; }
static void queue_work(void *wq,struct work_struct *work) { (void)wq;if(work==&a.reset_task)reset_pending=true;else finish_pending=true; }
static void iavf_schedule_reset(struct iavf_adapter *p,u64 flags) { p->flags|=flags;reset_pending=true; }
static u32 rd32(struct iavf_hw *hw,int reg) { (void)hw;return reg==IAVF_VFGEN_RSTAT?VIRTCHNL_VFR_VFACTIVE:1; }
static void iavf_shutdown_adminq(struct iavf_hw *p) { (void)p; }
static bool iavf_asq_done(struct iavf_hw *p) { (void)p;return true; }
static int iavf_process_aq_command(struct iavf_adapter *p) { p->aq_required=0;return -EOPNOTSUPP; }
static void iavf_send_api_ver(struct iavf_adapter *p) { (void)p; }
static void iavf_request_stats(struct iavf_adapter *p) { (void)p; }
static void iavf_detect_recover_hung(void *p) { (void)p; }
#define STUB(name) static void name(struct iavf_adapter *p) { (void)p; }
STUB(iavf_startup) STUB(iavf_init_version_check) STUB(iavf_init_get_resources)
STUB(iavf_init_process_extended_caps) STUB(iavf_init_config_adapter)
STUB(iavf_free_rss) STUB(iavf_free_misc_irq) STUB(iavf_reset_interrupt_capability)
STUB(iavf_ptp_release) STUB(iavf_napi_disable_all) STUB(iavf_irq_disable)
STUB(iavf_free_interrupt_scheme) STUB(iavf_restore_fdir_filters)
static void netdev_update_features(struct net_device *d) { (void)d; }
static void netif_carrier_off(struct net_device *d) { (void)d; }
static void netif_tx_disable(struct net_device *d) { (void)d; }
static void wake_up(int *p) { (void)p; }
static void netif_napi_set_irq_locked(int *p,int irq) { (void)p;(void)irq; }
static int iavf_msix_clean_rings;
static int request_irq(int irq,int handler,int flags,char *name,void *p) { (void)handler;(void)flags;(void)name;(void)p;irq_calls++;if(irq==fail_irq)return -EBUSY;if(irq_owned[irq])bad_irq++;irq_owned[irq]=true;return 0; }
static void free_irq(int irq,void *p) { (void)p;if(!irq_owned[irq])bad_irq++;irq_owned[irq]=false; }
static int iavf_setup_all_tx_resources(struct iavf_adapter *p) { (void)p;starts++;tx_alloc=true;return setup_error==1?-ENOMEM:0; }
static int iavf_setup_all_rx_resources(struct iavf_adapter *p) { (void)p;rx_alloc=true;return setup_error==2?-ENOMEM:0; }
static void iavf_free_all_tx_resources(struct iavf_adapter *p) { (void)p;tx_alloc=false; }
static void iavf_free_all_rx_resources(struct iavf_adapter *p) { (void)p;rx_alloc=false; }
static void iavf_down(struct iavf_adapter *p) { if(p->state>__IAVF_DOWN_PENDING)p->state=__IAVF_DOWN; }
static void iavf_irq_enable(struct iavf_adapter *p,bool flush) { (void)p;(void)flush; }
static void iavf_up_complete(struct iavf_adapter *p) { p->state=__IAVF_RUNNING; }
static void iavf_configure(struct iavf_adapter *p);
static struct pci_dev *to_pci_dev(struct device *d) { return d->priv; }
static struct iavf_adapter *iavf_pdev_to_adapter(struct pci_dev *p) { return p->priv; }
static void pci_set_master(struct pci_dev *p) { (void)p; }
static int iavf_set_interrupt_capability(struct iavf_adapter *p) { iavf_schedule_finish_config(p);return 0; }
static int iavf_request_misc_irq(struct iavf_adapter *p) { (void)p;return 0; }
static void netif_device_attach(struct net_device *d) { d->present=true; }
'''

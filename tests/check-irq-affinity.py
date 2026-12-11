#!/usr/bin/env python3
"""Check NAPI affinity ownership after partial traffic-IRQ request failure.

Extract driver startup/cleanup and core IRQ/NAPI state transitions. API,
cpumasks, request internals and atomic operations use bounded userspace stubs.
No device access, root, module load or actual IRQ/concurrency test.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

from kernel_stubs import function, PRELUDE

TYPES = r'''
#define CONFIG_SMP 1
#define NAPI_STATE_HAS_NOTIFIER 0
#define NAPI_STATE_SCHED 1
#define NAPIF_STATE_SCHED (1UL << NAPI_STATE_SCHED)
#define NAPIF_STATE_NPSVC (1UL << 2)
#define NAPIF_STATE_DISABLED (1UL << 3)
#define NAPIF_STATE_THREADED (1UL << 4)
typedef struct cpumask { unsigned long bits; } cpumask_t;
struct kref { int refs; };
struct irq_affinity_notify { unsigned int irq;struct kref kref;struct work_struct work;void (*notify)(struct irq_affinity_notify *,const cpumask_t *);void (*release)(struct kref *); };
struct napi_config {unsigned long defer_hard_irqs,gro_flush_timeout,irq_suspend_timeout;cpumask_t affinity_mask;unsigned int napi_id;bool threaded;};
struct napi_struct {struct net_device *dev;void *thread;int irq;unsigned long state;struct irq_affinity_notify notify;struct napi_config *config;unsigned long defer_hard_irqs,gro_flush_timeout,irq_suspend_timeout;unsigned int napi_id;};
struct irqaction {const char *name;void *dev_id;};
struct irq_desc {int lock;unsigned long affinity;struct irq_affinity_notify *affinity_notify;struct irqaction *action;};
static struct irq_desc descs[5];
static struct napi_config cfgs[4];
static int kernel_warnings,premature_notifiers;
'''

HELPERS = r'''
#define WARN_ON(x) ((x)?(++kernel_warnings,1):0)
#define WARN_ON_ONCE WARN_ON
#define netdev_warn(...) ((void)0)
#define might_sleep() ((void)0)
#define netdev_assert_locked_or_invisible netdev_assert_locked
#define scoped_guard(...) for(int guarded_once=1;guarded_once;guarded_once=0)
#define INIT_WORK(w,fn) ((void)(w))
#define READ_ONCE(v) (v)
#define BUG_ON(v) do { if (v) abort(); } while (0)
static bool try_cmpxchg(unsigned long *p, unsigned long *old, unsigned long value) {
 if(*p!=*old){*old=*p;return false;}
 *p=value;return true;
}
static void clear_bit(int n,unsigned long *v) { *v&=~(1UL<<n); }
static void kref_init(struct kref *k){k->refs=1;}
static void kref_put(struct kref *k,void (*release)(struct kref *)){if(!--k->refs)release(k);}
static bool cancel_work_sync(struct work_struct *w){(void)w;return false;}
static bool test_and_clear_bit(int bit,unsigned long *state){bool old=test_bit(bit,state);*state&=~(1UL<<bit);return old;}
static struct irq_desc *irq_to_desc(unsigned int irq){return irq<5?&descs[irq]:NULL;}
static bool irq_is_nmi(struct irq_desc *d){(void)d;return false;}
static bool irq_settings_is_per_cpu_devid(struct irq_desc *d){(void)d;return false;}
static void cpumask_copy(cpumask_t *d,const cpumask_t *s){*d=*s;}
static int irq_set_affinity(int irq,const cpumask_t *mask){
 struct irq_desc *d=irq_to_desc(irq);if(!d)return -EINVAL;d->affinity=mask->bits;
 if(d->affinity_notify)
  d->affinity_notify->notify(d->affinity_notify,mask);
 return 0;
}
static struct irqaction *__free_irq(struct irq_desc *d,void *id){
 struct irqaction *action=d->action;if(!action||action->dev_id!=id){bad_irq++;return NULL;}
 d->action=NULL;irq_owned[d-descs]=false;return action;
}
static void netif_napi_affinity_release(struct kref *ref){(void)ref;}
static void napi_hash_add(struct napi_struct *n){n->napi_id=1;}
static void napi_hash_add_with_id(struct napi_struct *n,int id){n->napi_id=id;}
static int napi_set_threaded(struct napi_struct *n,bool threaded){(void)n;(void)threaded;return 0;}
'''

REQUEST = r'''
static int request_irq(int irq,int handler,int flags,char *name,void *p) {
 (void)handler;(void)flags;irq_calls++;
 if(descs[irq].affinity_notify)premature_notifiers++;
 if(irq==fail_irq)return -EBUSY;
 if(irq_owned[irq]){bad_irq++;return -EBUSY;}
 irq_owned[irq]=true;descs[irq].action=calloc(1,sizeof(struct irqaction));
 descs[irq].affinity=4;
 descs[irq].action->name=name;descs[irq].action->dev_id=p;return 0;
}
'''

MAIN = r'''
static int failures;
#define CHECK(label, condition) do { \
 bool ok=(condition);printf("%s %s\n",ok?"PASS":"FAIL",label);failures+=!ok; \
} while (0)

static bool detached(int index) {
 struct napi_struct *n=&a.q_vectors[index].napi;
 int irq=entries[index+NONQ_VECS].vector;
 return n->irq==-1&&!test_bit(NAPI_STATE_HAS_NOTIFIER,&n->state)&&
        !descs[irq].affinity_notify&&!irq_owned[irq]&&!descs[irq].action;
}

static bool attached(int index) {
 struct napi_struct *n=&a.q_vectors[index].napi;
 int irq=entries[index+NONQ_VECS].vector;
 return n->irq==irq&&test_bit(NAPI_STATE_HAS_NOTIFIER,&n->state)&&
        descs[irq].affinity_notify==&n->notify&&irq_owned[irq]&&descs[irq].action;
}

static bool none_attached(void) { return detached(0)&&detached(1)&&detached(2); }

static int start(bool recovery) {
 netdev_held=true;
 int result=recovery?iavf_start_queues(&a,true):iavf_open(&dev);
 netdev_held=false;
 return result;
}

static int close_iface(void) {
 netdev_held=true;int result=iavf_close(&dev);netdev_held=false;
 return result;
}

int main(void) {
 init();
 netdev_held=true;int allocated=iavf_alloc_q_vectors(&a);netdev_held=false;
 if(allocated) {
  CHECK("allocate q_vectors with the actual allocator",false);
  return 1;
 }
 struct iavf_q_vector *original=a.q_vectors;
 CHECK("allocating NAPI q_vectors leaves all IRQs and notifiers detached",none_attached());

 /* Stub the ring mapping step. Start with an unused hole between two
  * active vectors to check request and acquired-prefix unwind independently.
  */
 a.q_vectors[0].tx.ring=(void *)1;
 a.q_vectors[2].rx.ring=(void *)1;
 fail_irq=entries[1].vector;
 CHECK("failure on first request acquires and associates no vector",
       start(true)==-EBUSY&&irq_calls==1&&none_attached()&&!tx_alloc&&!rx_alloc);
 fail_irq=entries[3].vector;
 CHECK("partial request failure skips unused vector and detaches the acquired prefix",
       start(true)==-EBUSY&&irq_calls==3&&none_attached()&&!tx_alloc&&!rx_alloc);

 a.q_vectors[1].tx.ring=a.q_vectors[1].rx.ring=(void *)1;
 fail_irq=-1;
 CHECK("same q_vectors reattach IRQ notifiers after partial failure",
       start(true)==0&&a.q_vectors==original&&attached(0)&&attached(1)&&attached(2));
 int irq=entries[1].vector;
 CHECK("queue start applies default affinity through NAPI enable",
       descs[irq].affinity==1&&cfgs[0].affinity_mask.bits==1);
 cpumask_t user={.bits=2};irq_set_affinity(irq,&user);
 CHECK("reattached notifier persists the userspace affinity change",
       descs[irq].affinity==2&&cfgs[0].affinity_mask.bits==2);

 CHECK("close detaches all traffic IRQs before freeing without replacing vectors",
       close_iface()==0&&none_attached()&&a.q_vectors==original&&!tx_alloc&&!rx_alloc);
 fail_irq=entries[3].vector;
 CHECK("failed reopen preserves saved affinity with all traffic IRQs detached",
       start(false)==-EBUSY&&none_attached()&&cfgs[0].affinity_mask.bits==2);
 fail_irq=-1;
 CHECK("successful reopen restores saved affinity on the same vectors",
       start(false)==0&&a.q_vectors==original&&attached(0)&&attached(1)&&attached(2)&&
       descs[irq].affinity==2&&cfgs[0].affinity_mask.bits==2);
 CHECK("a second close leaves all traffic IRQs detached",close_iface()==0&&none_attached());

 netdev_held=true;iavf_free_q_vectors(&a);netdev_held=false;
 CHECK("no notifier precedes request and all lifetimes unwind without warnings",
       !a.q_vectors&&!premature_notifiers&&!bad_irq&&!bad_lock&&!kernel_warnings);
 return failures?1:0;
}
'''

INIT = r"""
#define kzalloc_objs(obj,n) calloc(n,sizeof(obj))
static int iavf_napi_poll;
static void netif_napi_add_config_locked(struct net_device *d,struct napi_struct *n,
                                        int poll,int i) {
 (void)poll;
 netdev_assert_locked(d);
 n->dev=d;n->config=&cfgs[i];
 n->state=NAPIF_STATE_SCHED|NAPIF_STATE_NPSVC|NAPIF_STATE_DISABLED;
 netif_napi_set_irq_locked(n,-1);
}
static void netif_napi_del_locked(struct napi_struct *n) {
 netdev_assert_locked(n->dev);
 netif_napi_set_irq_locked(n,-1);
 n->config=NULL;
}
static void iavf_down(struct iavf_adapter *p) {
 for(int i=0;i<p->num_msix_vectors-NONQ_VECS;i++)
  p->q_vectors[i].napi.state|=NAPIF_STATE_SCHED|NAPIF_STATE_NPSVC|NAPIF_STATE_DISABLED;
}
static int pf_disable_reply(struct iavf_adapter *p) {
 if(netdev_held)bad_lock++;
 iavf_free_all_rx_resources(p);iavf_free_all_tx_resources(p);
 iavf_change_state(p,__IAVF_DOWN);
 return 1;
}
#define wait_event_timeout(queue,condition,timeout) ((condition)?1:pf_disable_reply(adapter))
static void iavf_schedule_aq_request(struct iavf_adapter *p,u64 flags) { p->aq_required|=flags; }
static void init(void) {
 memset(&a,0,sizeof(a));memset(&dev,0,sizeof(dev));
 memset(descs,0,sizeof(descs));memset(cfgs,0,sizeof(cfgs));memset(irq_owned,0,sizeof(irq_owned));
 bad_irq=bad_lock=kernel_warnings=premature_notifiers=irq_calls=0;fail_irq=-1;
 dev.priv=&a;dev.addr_initialized=true;dev.irq_affinity_auto=true;
 a.netdev=&dev;a.pdev=&pci;a.state=__IAVF_DOWN;a.num_active_queues=3;a.num_msix_vectors=4;
 a.msix_entries=entries;
 for(int i=0;i<4;i++)entries[i].vector=1+((i+1)%4);
 for(int i=0;i<3;i++)cfgs[i].affinity_mask.bits=1;
 INIT_LIST_HEAD(&a.mac_filter_list);
}
static struct iavf_mac_filter *iavf_add_filter(struct iavf_adapter *p,const u8 *addr) {(void)p;(void)addr;return (void *)1;}
static int iavf_reinit_mac_filters(struct iavf_adapter *p) {(void)p;return 0;}
static void iavf_configure(struct iavf_adapter *p) {(void)p;}
"""


def build(inputs):
    m, core, irq = (inputs[name] for name in ['main', 'core', 'irq'])
    names = ['iavf_alloc_q_vectors', 'iavf_free_q_vectors',
             'iavf_request_traffic_irqs', 'iavf_free_traffic_irqs',
             'iavf_napi_enable_all', 'iavf_up_complete',
             'iavf_start_queues', 'iavf_open', 'iavf_close']
    driver = '\n\n'.join(function(m, name) for name in names)
    flags = sorted(set(re.findall(r'\bIAVF_FLAG_\w+', driver + PRELUDE)))
    code = '\n'.join(f'#define {name} (1ULL << {i})' for i,name in enumerate(flags))
    code += '\n' + PRELUDE
    code = code.replace('int reg_state,flags;',
                        'int reg_state,flags;char name[16];bool irq_affinity_auto,rx_cpu_rmap_auto,threaded;')
    code = code.replace('struct iavf_q_vector {', TYPES + '\nstruct iavf_q_vector {', 1)
    code = code.replace('char name[64];int napi;', 'char name[64];struct napi_struct napi;'
                        'struct iavf_adapter *adapter;void *vsi;int v_idx,reg_idx;')
    for name in ('iavf_down','iavf_up_complete'):
        code = re.sub(r'^static void '+name+r'[^\n]+\n', '', code, flags=re.M)
    old = re.search(r'^static void netif_napi_set_irq_locked[^\n]+$', code, re.M)[0]
    exact = '\n'.join([function(irq, 'irq_set_affinity_notifier'),
                        'static void\n' + function(core, 'netif_napi_irq_notify'),
                        function(core, 'netif_napi_set_irq_locked'),
                        function(core, 'napi_restore_config'),
                        function(core, 'napi_enable_locked')])
    code = code.replace(old, HELPERS + '\n' + exact, 1)
    old = re.search(r'^static int request_irq[^\n]+$', code, re.M)[0]
    code = code.replace(old, REQUEST, 1)
    old = re.search(r'^static void free_irq[^\n]+$', code, re.M)[0]
    code = code.replace(old, function(irq, 'free_irq'), 1)
    return code + INIT + driver + MAIN


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--kernel-context', type=Path, required=True)
    ap.add_argument('--revision')
    ap.add_argument('--cc', default='cc')
    ap.add_argument('--sanitizers', action='store_true')
    ap.add_argument('--keep-c', type=Path)
    ap.add_argument('--json', type=Path)
    args = ap.parse_args()
    read_source = runpy.run_path(str(Path(__file__).with_name('check-stale-mac-add.py')))['read_source']
    paths = {'main': 'drivers/net/ethernet/intel/iavf/iavf_main.c',
             'core': 'net/core/dev.c', 'irq': 'kernel/irq/manage.c'}
    inputs = {key: read_source(args.kernel_context, path, args.revision)
              for key, path in paths.items()}
    code = build(inputs)
    if args.keep_c:
        args.keep_c.write_text(code)
    with tempfile.TemporaryDirectory(prefix='iavf-irq-affinity-') as tmp:
        c, binary = Path(tmp) / 'test.c', Path(tmp) / 'test'
        c.write_text(code)
        flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                 '-Wno-unused-function', '-Wno-unused-variable']
        if args.sanitizers:
            flags += ['-fsanitize=address,undefined', '-fno-omit-frame-pointer']
        subprocess.run([args.cc, *flags, str(c), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], capture_output=True, text=True)
    report = {'revision': args.revision or 'working tree',
              'source_sha256': {paths[key]: hashlib.sha256(text.encode()).hexdigest()
                                for key, text in inputs.items()},
              'returncode': result.returncode,
              'passed': result.returncode == 0 and not result.stderr,
              'sanitizers': args.sanitizers,
              'stdout': result.stdout, 'stderr': result.stderr,
              'limits': 'Source-extracted driver/core state transitions; API/IRQ/cpumask stubs. No real IRQ delivery, concurrency, RFS or hardware.'}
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

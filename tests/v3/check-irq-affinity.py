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
typedef struct cpumask { unsigned long bits; } cpumask_t;
struct kref { int refs; };
struct irq_affinity_notify { unsigned int irq;struct kref kref;struct work_struct work;void (*notify)(struct irq_affinity_notify *,const cpumask_t *);void (*release)(struct kref *); };
struct napi_config {unsigned long defer_hard_irqs,gro_flush_timeout,irq_suspend_timeout;cpumask_t affinity_mask;unsigned int napi_id;bool threaded;};
struct napi_struct {struct net_device *dev;int irq;unsigned long state;struct irq_affinity_notify notify;struct napi_config *config;unsigned long defer_hard_irqs,gro_flush_timeout,irq_suspend_timeout;unsigned int napi_id;};
struct irqaction {const char *name;void *dev_id;};
struct irq_desc {int lock;unsigned long affinity;struct irq_affinity_notify *affinity_notify;struct irqaction *action;};
static struct irq_desc descs[5];
static struct napi_config cfgs[4];
static int kernel_warnings;
'''

HELPERS = r'''
#define WARN_ON(x) ((x)?(++kernel_warnings,1):0)
#define WARN_ON_ONCE WARN_ON
#define netdev_warn(...) ((void)0)
#define might_sleep() ((void)0)
#define netdev_assert_locked_or_invisible netdev_assert_locked
#define scoped_guard(...) for(int guarded_once=1;guarded_once;guarded_once=0)
#define INIT_WORK(w,fn) ((void)(w))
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
 if(d->affinity_notify)d->affinity_notify->notify(d->affinity_notify,mask);return 0;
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
 (void)handler;(void)flags;irq_calls++;if(irq==fail_irq)return -EBUSY;
 if(irq_owned[irq]){bad_irq++;return -EBUSY;}
 irq_owned[irq]=true;descs[irq].action=calloc(1,sizeof(struct irqaction));
 descs[irq].action->name=name;descs[irq].action->dev_id=p;return 0;
}
'''

MAIN = r'''
int main(void) {
 init();dev.flags=0;dev.irq_affinity_auto=true;a.num_msix_vectors=4;
 for(int i=0;i<3;i++) {
  cfgs[i].affinity_mask.bits=1;
  vectors[i].napi=(struct napi_struct){.dev=&dev,.irq=-1,.config=&cfgs[i]};
  netdev_held=true;netif_napi_set_irq_locked(&vectors[i].napi,i+1);netdev_held=false;
 }
 fail_irq=3;netdev_held=true;int first=iavf_open(&dev);netdev_held=false;
 printf("after failed open rc=%d q0.irq=%d q0.has=%d desc1.notify=%d warnings=%d\n",first,vectors[0].napi.irq,test_bit(NAPI_STATE_HAS_NOTIFIER,&vectors[0].napi.state),!!descs[1].affinity_notify,kernel_warnings);
 fail_irq=-1;netdev_held=true;int second=iavf_open(&dev);netdev_held=false;
 cpumask_t user={.bits=2};irq_set_affinity(1,&user);
 printf("after retry/user affinity rc=%d live=%lu saved=%lu has=%d notify=%d\n",second,descs[1].affinity,cfgs[0].affinity_mask.bits,test_bit(NAPI_STATE_HAS_NOTIFIER,&vectors[0].napi.state),!!descs[1].affinity_notify);
 /* The unchanged ordinary reset path preserves q_vectors and calls
  * iavf_up_complete -> napi_enable_locked -> actual napi_restore_config. */
 napi_restore_config(&vectors[0].napi);
 printf("after reset restore live=%lu saved=%lu has=%d notify=%d\n",descs[1].affinity,cfgs[0].affinity_mask.bits,test_bit(NAPI_STATE_HAS_NOTIFIER,&vectors[0].napi.state),!!descs[1].affinity_notify);
 bool passed=descs[1].affinity==2;
 printf("%s preserve user affinity after partial IRQ failure and retry\n",passed?"PASS":"FAIL");
 netdev_held=true;iavf_free_traffic_irqs(&a);netdev_held=false;
 return passed?0:1;
}
'''

INIT = r"""
#define IAVF_FLAG_PF_COMMS_FAILED 1
static void init(void) {
 memset(&a,0,sizeof(a));memset(&dev,0,sizeof(dev));memset(vectors,0,sizeof(vectors));
 memset(descs,0,sizeof(descs));memset(cfgs,0,sizeof(cfgs));memset(irq_owned,0,sizeof(irq_owned));
 bad_irq=bad_lock=kernel_warnings=irq_calls=0;fail_irq=-1;
 dev.priv=&a;dev.addr_initialized=true;
 a.netdev=&dev;a.pdev=&pci;a.state=__IAVF_DOWN;a.num_active_queues=3;a.num_msix_vectors=5;
 a.msix_entries=entries;a.q_vectors=vectors;
 for(int i=0;i<5;i++)entries[i].vector=i;
 for(int i=0;i<4;i++)vectors[i].tx.ring=vectors[i].rx.ring=(void *)1;
 INIT_LIST_HEAD(&a.mac_filter_list);
}
static struct iavf_mac_filter *iavf_add_filter(struct iavf_adapter *p,const u8 *addr) {(void)p;(void)addr;return (void *)1;}
static int iavf_reinit_mac_filters(struct iavf_adapter *p) {(void)p;return 0;}
static void iavf_configure(struct iavf_adapter *p) {(void)p;}
"""


def build(inputs):
    m, core, irq = (inputs[name] for name in ['main', 'core', 'irq'])
    code = '#define IAVF_FLAG_RESET_PENDING 2\n' + PRELUDE
    code = code.replace('int reg_state,flags;',
                        'int reg_state,flags;char name[16];bool irq_affinity_auto,rx_cpu_rmap_auto;')
    code = code.replace('struct iavf_q_vector {', TYPES + '\nstruct iavf_q_vector {', 1)
    code = code.replace('char name[64];int napi;', 'char name[64];struct napi_struct napi;')
    old = re.search(r'^static void netif_napi_set_irq_locked[^\n]+$', code, re.M)[0]
    exact = '\n'.join([function(irq, 'irq_set_affinity_notifier'),
                        'static void\n' + function(core, 'netif_napi_irq_notify'),
                        function(core, 'netif_napi_set_irq_locked'),
                        function(core, 'napi_restore_config')])
    code = code.replace(old, HELPERS + '\n' + exact, 1)
    old = re.search(r'^static int request_irq[^\n]+$', code, re.M)[0]
    code = code.replace(old, REQUEST, 1)
    old = re.search(r'^static void free_irq[^\n]+$', code, re.M)[0]
    code = code.replace(old, function(irq, 'free_irq'), 1)
    code += INIT
    code += function(m, 'iavf_request_traffic_irqs') + '\n'
    code += function(m, 'iavf_free_traffic_irqs') + '\n'
    code += function(m, 'iavf_start_queues', optional=True) + '\n'
    code += function(m, 'iavf_open') + '\n' + MAIN
    return code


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

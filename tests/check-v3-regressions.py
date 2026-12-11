#!/usr/bin/env python3
"""Run the previous MAC suite plus source-extracted iavf recovery cases.

ICE quota admission is a source-matched model, not an actual PF. Kernel
functions run with API stubs; this does not establish hardware/locking safety.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

MORE_CASES = r'''
 init();desired(0);desired(1);sync_lists();
 memcpy(a.hw.mac.addr,addresses[1],6);memcpy(dev.dev_addr,addresses[1],6);
 netdev_held=true;iavf_reinit_mac_filters(&a);netdev_held=false;drain();
 CHECK("recovery sends current PRIMARY and EXTRA types",types[0]==VIRTCHNL_ETHER_ADDR_EXTRA&&types[1]==VIRTCHNL_ETHER_ADDR_PRIMARY);discard();

 init();desired(0);desired(1);sync_lists();drain();
 memcpy(a.hw.mac.addr,addresses[1],6);memcpy(dev.dev_addr,addresses[1],6);
 netdev_held=true;iavf_reinit_mac_filters(&a);netdev_held=false;
 CHECK("retained filters follow the current primary MAC",!iavf_find_filter(&a,addresses[0])->is_primary&&iavf_find_filter(&a,addresses[1])->is_primary);discard();

 init();ice_mode=true;pf_capacity=20;
 for(int i=0;i<10;i++)desired(i);
 setup_error=1;iavf_finish_config(&a.finish_config);drain();
 CHECK("control: ICE admits the original ten-address batch",!last_vret&&ice_num_mac==9&&a.state==__IAVF_DOWN);
 desired(10);setup_error=0;jiffies+=2000;iavf_finish_config(&a.finish_config);drain();
 CHECK("retry does not replay acknowledged addresses into ICE quota",!last_vret&&last_elements==1);
 CHECK("new address survives retry and reaches PF",pf[10]&&iavf_find_filter(&a,addresses[10]));discard();

 init();a.state=__IAVF_RUNNING;desired(0);sync_lists();send_error=EIO;
 int single_failure=iavf_add_ether_addrs(&a);send_error=0;
 CHECK("single failed batch restores pending ADD and its AQ bit",single_failure==-EIO&&iavf_find_filter(&a,addresses[0])->add&&(a.aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER));
 netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 if(a.current_op==VIRTCHNL_OP_ADD_ETH_ADDR)iavf_mac_add_ok(&a);
 a.current_op=0;
 CHECK("running watchdog retries an unsent single batch without queue restart",pf[0]&&adds[0]==1&&!starts&&!finish_pending);discard();

 init();a.state=__IAVF_RUNNING;desired(0);desired(1);sync_lists();
 aq_capacity=sizeof(struct virtchnl_ether_addr_list)+sizeof(struct virtchnl_ether_addr);
 netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 if(a.current_op==VIRTCHNL_OP_ADD_ETH_ADDR)iavf_mac_add_ok(&a);
 a.current_op=0;send_error=EIO;
 netdev_held=true;int last_batch_delay=iavf_watchdog_step(&a);netdev_held=false;
 CHECK("last split batch rearms ADD and keeps the failed-send delay",
       pf[0]&&!pf[1]&&iavf_find_filter(&a,addresses[1])->add&&
       (a.aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER)&&last_batch_delay==2000);
 send_error=0;netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 if(a.current_op==VIRTCHNL_OP_ADD_ETH_ADDR)iavf_mac_add_ok(&a);
 a.current_op=0;
 CHECK("last split batch later reaches PF exactly once",pf[0]&&pf[1]&&adds[0]==1&&adds[1]==1);discard();

 init();desired(0);desired(1);sync_lists();
 aq_capacity=sizeof(struct virtchnl_ether_addr_list)+sizeof(struct virtchnl_ether_addr);
 send_error=EIO;int local_failure=iavf_add_ether_addrs(&a);send_error=0;
 CHECK("locally failed ADD batch remains pending",local_failure==-EIO&&iavf_find_filter(&a,addresses[0])->add&&(a.aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER));
 /* One successful small batch ACK must not mask the failed address. */
 iavf_add_ether_addrs(&a);iavf_mac_add_ok(&a);a.current_op=0;
 iavf_finish_config(&a.finish_config);drain();
 CHECK("failed batch survives a later ACK and recovery",pf[0]&&pf[1]);discard();

 u64 pending[]={IAVF_FLAG_AQ_GET_CONFIG,IAVF_FLAG_AQ_GET_OFFLOAD_VLAN_V2_CAPS,IAVF_FLAG_AQ_GET_SUPPORTED_RXDIDS,IAVF_FLAG_AQ_GET_PTP_CAPS};
 for(int i=0;i<4;i++) {
  init();a.aq_required=pending[i];iavf_finish_config(&a.finish_config);
  CHECK("pending configuration or capability keeps queues stopped",a.state==__IAVF_DOWN&&starts==0);discard();
 }
 init();a.aq_required=IAVF_FLAG_AQ_GET_PTP_CAPS;iavf_finish_config(&a.finish_config);
 a.aq_required=0;tick();
 CHECK("watchdog starts queues after negotiation completes",a.state==__IAVF_RUNNING&&starts==1);discard();
 init();dev.present=false;netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 CHECK("watchdog avoids detached recovery work",!finish_pending);discard();
 init();a.flags=IAVF_FLAG_RESET_PENDING;netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 CHECK("watchdog avoids recovery work before pending reset",!finish_pending);discard();

 init();setup_error=1;ratelimit_allowed=false;iavf_finish_config(&a.finish_config);
 CHECK("restart failure honors the logging rate limiter",starts==1&&errors==0);
 ratelimit_allowed=true;jiffies+=2000;iavf_finish_config(&a.finish_config);
 CHECK("restart failure can still be logged",errors==1);discard();

 init();setup_error=1;iavf_finish_config(&a.finish_config);setup_error=0;drain();
 int stats_sent=0,next_delay=0;
 for(int i=0;i<10;i++) {
  jiffies+=200;
  a.aq_required|=IAVF_FLAG_AQ_REQUEST_STATS;
  netdev_held=true;next_delay=iavf_watchdog_step(&a);netdev_held=false;
  if(a.current_op==VIRTCHNL_OP_GET_STATS)stats_sent++;
  /* The ordered finish worker runs before the statistics reply. */
  if(finish_pending){finish_pending=false;iavf_finish_config(&a.finish_config);}
  a.current_op=0;
 }
 CHECK("continuous successful statistics cannot starve queue restart",a.state==__IAVF_RUNNING&&starts==2&&stats_sent==10);discard();

 init();setup_error=1;jiffies=100;iavf_finish_config(&a.finish_config);drain();
 unsigned long first_deadline=a.queue_recovery_retry;
 bool fast_stats=true, no_finish_queued=true, no_extra_attempts=true;
 /* Keep a PF GET_STATS outstanding and deliver another request during it. */
 a.aq_required|=IAVF_FLAG_AQ_REQUEST_STATS;
 netdev_held=true;int first_stats_delay=iavf_watchdog_step(&a);netdev_held=false;
 no_finish_queued &= !finish_pending;
 if(finish_pending){finish_pending=false;iavf_finish_config(&a.finish_config);}
 for(int i=1;i<=99;i++) {
  jiffies=100+20*i;a.aq_required|=IAVF_FLAG_AQ_REQUEST_STATS;
  netdev_held=true;next_delay=iavf_watchdog_step(&a);netdev_held=false;
  fast_stats &= next_delay==20&&a.current_op==VIRTCHNL_OP_GET_STATS;
  no_finish_queued &= !finish_pending;
  if(finish_pending){finish_pending=false;iavf_finish_config(&a.finish_config);}
  no_extra_attempts &= starts==1;
 }
 CHECK("statistics still send and keep 20ms AQ cadence during queue cooldown",
       first_stats_delay==2000&&fast_stats);
 CHECK("20ms stats burst never queues or attempts expensive recovery before deadline",
       first_deadline==2100&&no_finish_queued&&no_extra_attempts&&starts==1);
 jiffies=2099;iavf_finish_config(&a.finish_config);
 CHECK("direct finish worker cannot bypass its deadline or hold locks across delay",
       starts==1&&a.queue_recovery_failed&&a.queue_recovery_retry==first_deadline&&
       !rtnl_held&&!netdev_held);
 jiffies=2100;netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 bool scheduled_at_deadline=finish_pending;
 if(finish_pending){finish_pending=false;iavf_finish_config(&a.finish_config);}
 CHECK("watchdog and worker allow a retry at the exact deadline",
       scheduled_at_deadline&&starts==2&&a.queue_recovery_failed&&a.queue_recovery_retry==4100);
 jiffies=4099;iavf_finish_config(&a.finish_config);
 CHECK("a second failed restart applies the same fixed interval",starts==2);
 setup_error=0;jiffies=4100;iavf_finish_config(&a.finish_config);
 CHECK("successful recovery removes cooldown validity",starts==3&&
       a.state==__IAVF_RUNNING&&!a.queue_recovery_failed);discard();

 init();setup_error=1;jiffies=ULONG_MAX-1999;
 netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 bool first_queued_near_wrap=finish_pending;finish_pending=false;
 iavf_finish_config(&a.finish_config);drain();
 CHECK("zero-initialized adapter permits first attempt near wrap and can target zero",
       first_queued_near_wrap&&starts==1&&a.queue_recovery_failed&&!a.queue_recovery_retry);
 jiffies=ULONG_MAX;netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 bool queued_before_wrap=finish_pending;
 iavf_finish_config(&a.finish_config);
 CHECK("zero-valued deadline blocks both recovery gates before wrap",!queued_before_wrap&&starts==1);
 finish_pending=false;jiffies=0;netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 setup_error=0;iavf_finish_config(&a.finish_config);
 CHECK("zero-valued deadline permits both recovery gates after wrap",finish_pending&&starts==2&&
       a.state==__IAVF_RUNNING&&!a.queue_recovery_failed);discard();

 init();setup_error=1;jiffies=(unsigned long)-300000L;iavf_finish_config(&a.finish_config);
 struct net_device other_dev={.reg_state=1,.flags=IFF_UP,.present=true,.addr_initialized=true};
 struct iavf_adapter other={.netdev=&other_dev,.pdev=&pci,.state=__IAVF_DOWN};
 other_dev.priv=&other;int first_adapter_starts=starts;
 INIT_LIST_HEAD(&other_dev.uc.list);INIT_LIST_HEAD(&other_dev.mc.list);
 INIT_LIST_HEAD(&other.mac_filter_list);
 memcpy(other.hw.mac.addr,addresses[0],6);
 /* Stop the second attempt at TX allocation so it uses no global PF/IRQ stubs. */
 iavf_finish_config(&other.finish_config);
 CHECK("cooldown belongs to one adapter and INITIAL_JIFFIES-like time admits a first start",
       first_adapter_starts==1&&starts==2&&a.queue_recovery_failed&&other.queue_recovery_failed&&
       a.queue_recovery_retry==other.queue_recovery_retry);
 struct iavf_mac_filter *other_filter=iavf_find_filter(&other,addresses[0]);
 if(other_filter)free(other_filter);
 discard();

 init();desired(1);setup_error=1;iavf_finish_config(&a.finish_config);
 for(int i=0;i<10;i++) {
  a.aq_required|=IAVF_FLAG_AQ_REQUEST_STATS;
  netdev_held=true;next_delay=iavf_watchdog_step(&a);netdev_held=false;
  if(finish_pending){finish_pending=false;iavf_finish_config(&a.finish_config);}
  if(a.current_op==VIRTCHNL_OP_ADD_ETH_ADDR)iavf_mac_add_ok(&a);
  a.current_op=0;
 }
 CHECK("persistent allocation failure still drains ADD and keeps idle delay",a.state==__IAVF_DOWN&&pf[1]&&adds[1]==1&&next_delay==2000);discard();

 init();desired(1);iavf_finish_config(&a.finish_config);drain();
 struct sockaddr sa={0};memcpy(sa.sa_data,addresses[1],6);
 send_error=EIO;netdev_held=true;int promotion=iavf_set_mac(&dev,&sa);netdev_held=false;
 send_error=0;desired(3);sync_lists();drain();
 CHECK("failed primary promotion cannot leak into an unrelated ADD",promotion<0&&ether_addr_equal(dev.dev_addr,addresses[0])&&adds[1]==1&&types[1]==VIRTCHNL_ETHER_ADDR_EXTRA);discard();

 init();a.state=__IAVF_RUNNING;desired(0);sync_lists();drain();
 struct sockaddr new_primary={0};memcpy(new_primary.sa_data,addresses[3],6);
 send_error=EIO;netdev_held=true;int primary_failure=iavf_set_mac(&dev,&new_primary);netdev_held=false;
 send_error=0;
 CHECK("failed new primary alone rolls back without rearming ADD",
       primary_failure==-EIO&&ether_addr_equal(a.hw.mac.addr,dev.dev_addr)&&
       !iavf_find_filter(&a,addresses[3])&&!(a.aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER));discard();

 init();a.state=__IAVF_RUNNING;desired(0);desired(1);sync_lists();drain();
 /* Stage a fresh AQ ADD for an existing extra; ndo_set_mac rollback
  * has historically removed all new records on rejection.
  */
 iavf_find_filter(&a,addresses[1])->add=true;
 a.aq_required|=IAVF_FLAG_AQ_ADD_MAC_FILTER;send_error=EIO;
 netdev_held=true;primary_failure=iavf_set_mac(&dev,&new_primary);netdev_held=false;
 send_error=0;
 CHECK("mixed primary rollback preserves the independently pending extra",
       primary_failure==-EIO&&ether_addr_equal(a.hw.mac.addr,dev.dev_addr)&&
       !iavf_find_filter(&a,addresses[3])&&iavf_find_filter(&a,addresses[1])->add&&
       (a.aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER));
 netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 if(a.current_op==VIRTCHNL_OP_ADD_ETH_ADDR)iavf_mac_add_ok(&a);
 a.current_op=0;
 CHECK("mixed failed batch later sends only the eligible extra",
       pf[0]&&pf[1]&&!pf[3]&&adds[1]==2&&types[1]==VIRTCHNL_ETHER_ADDR_EXTRA);discard();

 init();a.state=__IAVF_RUNNING;struct netdev_hw_addr *removed=desired(1);sync_lists();
 send_error=EIO;cancel_during_send=removed;
 CHECK("cancelled in-flight ADD remains a deletion and does not rearm",
       iavf_add_ether_addrs(&a)==-EIO&&iavf_find_filter(&a,addresses[1])->remove&&
       !iavf_find_filter(&a,addresses[1])->add&&!(a.aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER)&&
       (a.aq_required&IAVF_FLAG_AQ_DEL_MAC_FILTER));
 send_error=0;drain();
 CHECK("dispatch removes cancelled record without retrying its ADD",!pf[1]&&!adds[1]&&!iavf_find_filter(&a,addresses[1]));discard();

 init();desired(0);desired(1);sync_lists();
 aq_capacity=sizeof(struct virtchnl_ether_addr_list)+sizeof(struct virtchnl_ether_addr);
 send_error=EIO;bool delayed=true;
 for(int i=0;i<5;i++) {
  netdev_held=true;next_delay=iavf_watchdog_step(&a);netdev_held=false;
  delayed &= next_delay==2000&&!a.current_op;
 }
 CHECK("persistent split-batch send failure does not create a 20ms retry loop",delayed&&(a.aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER)&&iavf_find_filter(&a,addresses[0])->add&&iavf_find_filter(&a,addresses[1])->add);
 send_error=0;aq_capacity=4096;
 netdev_held=true;iavf_watchdog_step(&a);netdev_held=false;
 if(a.current_op==VIRTCHNL_OP_ADD_ETH_ADDR)
  iavf_mac_add_ok(&a);
 a.current_op=0;
 CHECK("split-batch retry still makes progress when transport recovers",pf[0]&&pf[1]&&!(a.aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER));discard();

 init();desired(0);desired(1);sync_lists();a.state=__IAVF_RUNNING;
 a.aq_required|=IAVF_FLAG_AQ_EXTENDED_CAPS;bool fast_caps=true;
 for(int i=0;i<3;i++) {
  netdev_held=true;next_delay=iavf_watchdog_step(&a);netdev_held=false;
  fast_caps &= next_delay==20&&!a.current_op;
 }
 CHECK("unsupported capabilities do not trigger failed-ADD backoff",fast_caps&&!(a.aq_required&IAVF_FLAG_AQ_EXTENDED_CAPS)&&(a.aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER));discard();
'''


def build(source, core, virt, header):
    m = runpy.run_path(str(Path(__file__).with_name('check-mac-recovery.py')))
    extra = m['EXTRA']
    extra = extra.replace('static bool pf[6];',
        'static bool pf[20],ice_mode,ratelimit_allowed;\n'
        'static int ice_num_mac,last_vret,last_elements;static size_t aq_capacity;\n'
        'static u8 types[20];\n'
        '#define net_ratelimit() ratelimit_allowed')
    extra = extra.replace('static int send_error,pf_capacity,rejected_adds;',
        'static int send_error,pf_capacity,rejected_adds;\n'
        'static struct netdev_hw_addr *cancel_during_send;\n'
        'static void sync_lists(void);')
    extra = extra.replace('adds[6], dels[6]', 'adds[20], dels[20]')
    extra = extra.replace('#define IAVF_MAX_AQ_BUF_SIZE 4096',
        '#define IAVF_MAX_AQ_BUF_SIZE aq_capacity')
    extra = extra.replace('unsigned char addr[6];', 'unsigned char addr[6],type,pad;')
    stub = 'static void iavf_set_mac_addr_type(struct virtchnl_ether_addr *e,struct iavf_mac_filter *f) { (void)e;(void)f; }'
    real_type = 'static void\n' + m['extract'](virt, 'iavf_set_mac_addr_type')
    extra = extra.replace(stub, '#define VIRTCHNL_ETHER_ADDR_PRIMARY 1\n'
        '#define VIRTCHNL_ETHER_ADDR_EXTRA 2\n' + real_type)
    extra = extra.replace('if(send_error)return -send_error;',
        'if(cancel_during_send) {cancel_during_send->refcount--;\n'
        ' cancel_during_send=NULL;sync_lists();}\n'
        ' if(send_error)return -send_error;\n'
        ' last_vret=0;last_elements=q->num_elements;\n'
        ' if(ice_mode&&op==VIRTCHNL_OP_ADD_ETH_ADDR&&ice_num_mac+q->num_elements>18) {last_vret=-EINVAL;return 0;}')
    extra = extra.replace('bool next[6]', 'bool next[20]').replace('i<6', 'i<20')
    extra = extra.replace('pf[i]=true;adds[i]++;',
        'if(ice_mode&&i&&!pf[i])ice_num_mac++;pf[i]=true;adds[i]++;types[i]=q->list[j].type;')
    extra = extra.replace('pf[i]=false;dels[i]++;',
        'if(ice_mode&&i&&pf[i])ice_num_mac--;pf[i]=false;dels[i]++;')
    cases = m['CASES'].replace('send_error=rejected_adds=0;pf_capacity=6;',
        'send_error=rejected_adds=0;pf_capacity=6;ice_mode=false;ice_num_mac=last_vret=last_elements=0;'
        'aq_capacity=4096;ratelimit_allowed=true;cancel_during_send=NULL;memset(types,0,sizeof(types));')
    cases = cases.replace('iavf_add_ether_addrs(&a);iavf_mac_add_ok(&a);a.current_op=0;',
        'int ret=iavf_add_ether_addrs(&a);if(ret)break;'
        'if(last_vret)iavf_mac_add_reject(&a);else iavf_mac_add_ok(&a);a.current_op=0;')
    cases = cases.replace(' printf("RESULT passes=', MORE_CASES + '\n printf("RESULT passes=')
    g = m['build'].__globals__
    g['EXTRA'] = extra
    caller_helpers = r'''
struct sockaddr { unsigned char sa_data[14]; };
static bool is_valid_ether_addr(const u8 *p) { return p[0]==2; }
static void iavf_schedule_aq_request(struct iavf_adapter *p,u64 flags) { p->aq_required|=flags; }
'''
    sync_call = m['mac_add_call'](virt, 'p', rollback='addr')
    caller_helpers += (
        'static int iavf_set_mac_sync(struct iavf_adapter *p,const u8 *addr) '
        f'{{ (void)addr;return {sync_call}; }}\n'
    )
    caller_helpers += m['extract'](source,'iavf_replace_primary_mac')+'\n'+m['extract'](source,'iavf_set_mac')
    g['CASES'] = m['extract'](virt, 'iavf_mac_add_reject') + '\n' + caller_helpers + '\n' + cases
    code = m['build'](source, core, virt)
    sender_decl = m['extract'](virt, 'iavf_add_ether_addrs').split('{', 1)[0].rstrip()
    code = code.replace('static int iavf_process_aq_command(',
        sender_decl + ';\nstatic int iavf_process_aq_command(',1)
    aq_call = m['mac_add_call'](virt, 'p')
    code = code.replace('p->aq_required=0;return -EOPNOTSUPP;',
        'if(p->aq_required&IAVF_FLAG_AQ_EXTENDED_CAPS){u64 bits=p->aq_required&IAVF_FLAG_AQ_EXTENDED_CAPS;p->aq_required&=~(bits&-bits);return -EOPNOTSUPP;}'
        f'if(p->aq_required&IAVF_FLAG_AQ_ADD_MAC_FILTER){{{aq_call};return 0;}}'
        'if(p->aq_required&IAVF_FLAG_AQ_REQUEST_STATS){p->aq_required&=~IAVF_FLAG_AQ_REQUEST_STATS;'
        'p->current_op=VIRTCHNL_OP_GET_STATS;return 0;}p->aq_required=0;return -EOPNOTSUPP;',1)
    original = re.search(r'static const u8 addresses\[6\]\[6\]=([^;]+);', code)
    addresses = original[1][:-1] + ',' + ','.join('{2,0,0,0,0,'+str(i+1)+'}' for i in range(6,20)) + '}'
    code = code.replace(original[0], 'static const u8 addresses[20][6]=' + addresses + ';')
    # Use real AQ bit assignments, including the composite extended-caps mask.
    aq = dict(re.findall(r'#define\s+(IAVF_FLAG_AQ_\w+)\s+BIT_ULL\((\d+)\)', header))
    for name, bit in aq.items():
        code = re.sub(r'^#define '+name+r' .*\n', '', code, flags=re.M)
    code = re.sub(r'^#define IAVF_FLAG_AQ_EXTENDED_CAPS .*\n', '', code, flags=re.M)
    defines = '\n'.join('#define '+name+' (1ULL << '+bit+')' for name,bit in aq.items())
    defines += '\n#define IAVF_FLAG_AQ_EXTENDED_CAPS (IAVF_FLAG_AQ_GET_OFFLOAD_VLAN_V2_CAPS | IAVF_FLAG_AQ_GET_SUPPORTED_RXDIDS | IAVF_FLAG_AQ_GET_PTP_CAPS)\n'
    return '#define VIRTCHNL_OP_GET_STATS 99\n' + defines + code


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--kernel-context', type=Path, required=True)
    ap.add_argument('--revision', help='read every input from this Git revision')
    ap.add_argument('--cc', default='cc')
    ap.add_argument('--keep-c', type=Path)
    ap.add_argument('--json', type=Path)
    args = ap.parse_args()
    driver = 'drivers/net/ethernet/intel/iavf'
    paths = {'main':f'{driver}/iavf_main.c','core':'net/core/dev_addr_lists.c',
             'virt':f'{driver}/iavf_virtchnl.c','header':f'{driver}/iavf.h'}
    read_source = runpy.run_path(str(Path(__file__).with_name('check-stale-mac-add.py')))['read_source']
    inputs = {key:read_source(args.kernel_context, path, args.revision) for key,path in paths.items()}
    code = build(inputs['main'], inputs['core'], inputs['virt'], inputs['header'])
    if args.keep_c: args.keep_c.write_text(code)
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp)/'test.c'; binary = Path(tmp)/'test'; c.write_text(code)
        subprocess.run([args.cc,'-std=gnu11','-Wall','-Wextra','-Werror',
            '-Wno-unused-function','-Wno-unused-variable','-fsanitize=address,undefined',
            '-fno-omit-frame-pointer',str(c),'-o',str(binary)],check=True)
        result = subprocess.run([str(binary)],capture_output=True,text=True)
    report = {'revision':args.revision or 'working tree',
              'source_sha256':{paths[k]:hashlib.sha256(v.encode()).hexdigest() for k,v in inputs.items()},
              'returncode':result.returncode,'passes':result.stdout.count('PASS '),
              'failures':result.stdout.count('FAIL '),'sanitizers':True,
              'stdout':result.stdout,'stderr':result.stderr}
    if args.json: args.json.write_text(json.dumps(report,indent=2)+'\n')
    print(result.stdout,end='');print(result.stderr,end='')
    return result.returncode


if __name__ == '__main__': raise SystemExit(main())

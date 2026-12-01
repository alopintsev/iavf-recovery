#!/usr/bin/env python3
"""Check iavf recovery after one injected Admin Queue failure in a lab VM."""

import argparse
from contextlib import contextmanager
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time


HOOK = "iavf_reset_reinit_adminq"
ADMINQ_ERROR = -53
ULONG_MASK = (1 << (struct.calcsize("L") * 8)) - 1
FAULT = Path("/sys/kernel/debug/fail_function")
NET = Path("/sys/class/net")
RING_STEP = 32
MIN_RX_DESCRIPTORS = 64
IFF_UP = 1
RTMGRP_LINK = 1
RTM_NEWLINK = 16
RTM_DELLINK = 17
NLMSG_OVERRUN = 4
NLMSG = struct.Struct("=IHHII")
IFINFO = struct.Struct("=BBHiII")


class SkipTest(Exception):
    pass


class Regression(Exception):
    pass


def command(*args, check=True):
    return subprocess.run(
        args, check=check, capture_output=True, text=True, timeout=45,
        env=dict(os.environ, LC_ALL="C"),
    )


def read(path):
    return path.read_text().strip()


def write(path, value):
    path.write_text(f"{value}\n")


def get_rings(interface):
    output = command("ethtool", "-g", interface).stdout
    maximums, separator, current = output.partition("Current hardware settings:")
    rx_max = re.search(r"^RX:\s+(\d+)$", maximums, re.MULTILINE)
    rx = re.search(r"^RX:\s+(\d+)$", current, re.MULTILINE)
    if not (separator and rx_max and rx):
        raise RuntimeError("could not read current and maximum RX descriptor counts")
    return int(rx[1]), int(rx_max[1])


def alternate_ring(original, maximum):
    alternate = original + RING_STEP
    if alternate > maximum:
        alternate = original - RING_STEP
    if not MIN_RX_DESCRIPTORS <= alternate <= maximum or original % RING_STEP:
        raise SkipTest(f"unsupported RX descriptor configuration ({original}/{maximum})")
    return alternate


def interface_up(link):
    return bool(int(read(link / "flags"), 16) & IFF_UP)


def check_link_events(events, ifindex):
    while True:
        try:
            data = events.recv(65536)
        except BlockingIOError:
            return
        offset = 0
        while offset < len(data):
            length, kind, _, _, _ = NLMSG.unpack_from(data, offset)
            if length < NLMSG.size or offset + length > len(data):
                raise RuntimeError("truncated rtnetlink event during recovery")
            if kind == NLMSG_OVERRUN:
                raise RuntimeError("rtnetlink lost events during recovery")
            if kind in (RTM_NEWLINK, RTM_DELLINK):
                if length < NLMSG.size + IFINFO.size:
                    raise RuntimeError("truncated link state in rtnetlink event")
                _, _, _, index, flags, _ = IFINFO.unpack_from(data, offset + NLMSG.size)
                if index == ifindex and (kind == RTM_DELLINK or not flags & IFF_UP):
                    raise Regression("VF was removed or IFF_UP cleared during recovery")
            offset += (length + 3) & ~3


def ping(interface, peer):
    try:
        result = subprocess.run(
            ("ping", "-6", "-n", "-I", interface, "-c", "1", "-W", "1", str(peer)),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2,
        )
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def wait_for_traffic(link, peer, seconds, events=None, ifindex=None):
    deadline = time.monotonic() + seconds
    successes = 0
    while time.monotonic() < deadline:
        if events is not None:
            check_link_events(events, ifindex)
            if not interface_up(link):
                raise Regression("IFF_UP cleared during recovery")
        if interface_up(link) and read(link / "carrier") == "1" and ping(link.name, peer):
            successes += 1
            if successes == 3 and time.monotonic() <= deadline:
                if events is not None:
                    check_link_events(events, ifindex)
                return True
        else:
            successes = 0
        time.sleep(0.25)
    if events is not None:
        check_link_events(events, ifindex)
    return False


@contextmanager
def inject_once():
    controls = {"probability": 100, "interval": 1, "space": 0, "task-filter": "N"}
    if (FAULT / "stacktrace-depth").exists():
        controls.update({
            "require-start": "0x0",
            "require-end": hex(ULONG_MASK),
            "reject-start": "0x0",
            "reject-end": "0x0",
        })
    saved = {name: read(FAULT / name) for name in (*controls, "times")}
    if read(FAULT / "inject"):
        raise SkipTest("another fail_function target is configured")
    try:
        write(FAULT / "times", 0)
        write(FAULT / "inject", HOOK)
        for name, value in controls.items():
            write(FAULT / name, value)
        write(FAULT / HOOK / "retval", hex(ADMINQ_ERROR & ULONG_MASK))
        write(FAULT / "times", 1)
        yield
    finally:
        cleanup_errors = []
        try:
            write(FAULT / "times", 0)
        except OSError as exc:
            cleanup_errors.append(str(exc))
        removed = False
        try:
            targets = read(FAULT / "inject").splitlines()
            if any(HOOK in target.split() for target in targets):
                write(FAULT / "inject", "!" + HOOK)
            removed = True
        except OSError as exc:
            cleanup_errors.append(str(exc))
        for name in saved:
            if name == "times" and not removed:
                continue
            try:
                write(FAULT / name, saved[name])
            except OSError as exc:
                cleanup_errors.append(str(exc))
        if cleanup_errors:
            raise RuntimeError("could not restore fail_function controls: " + ", ".join(cleanup_errors))


def preflight(interface, peer):
    if sys.platform != "linux" or os.geteuid() != 0:
        raise SkipTest("requires root in the isolated Linux test VM")
    for tool in ("ethtool", "ip", "ping"):
        if shutil.which(tool) is None:
            raise SkipTest(f"missing command: {tool}")
    link = NET / interface
    driver = link / "device" / "driver"
    if not driver.is_symlink() or driver.resolve().name != "iavf":
        raise SkipTest(f"{interface} is not bound to iavf")
    bindings = list(driver.resolve().glob("????:??:??.?"))
    if len(bindings) != 1:
        raise SkipTest("requires exactly one PCI function bound to iavf")
    if not (FAULT / "injectable").is_file():
        raise SkipTest("requires debugfs and CONFIG_FAIL_FUNCTION")
    if not any(row.split()[:1] == [HOOK] for row in read(FAULT / "injectable").splitlines()):
        raise SkipTest("the iavf test hook is missing from this kernel")
    if read(FAULT / "inject"):
        raise SkipTest("another fail_function target is configured")
    addresses = json.loads(command("ip", "-j", "-6", "addr", "show").stdout)
    if any(ipaddress.IPv6Address(info["local"]) == peer
           for entry in addresses for info in entry.get("addr_info", [])):
        raise SkipTest("the peer IPv6 address must belong to a separate endpoint")
    return link


def run_test(link, peer, timeout):
    if not wait_for_traffic(link, peer, min(timeout, 5)):
        raise SkipTest("baseline needs IFF_UP, carrier, and a reachable IPv6 peer")
    original, maximum = get_rings(link.name)
    alternate = alternate_ring(original, maximum)
    print(f"Control reset with RX descriptors {original} -> {alternate}", flush=True)
    command("ethtool", "-G", link.name, "rx", str(alternate))
    if get_rings(link.name)[0] != alternate or not wait_for_traffic(link, peer, timeout):
        raise RuntimeError("the control reset did not change RX descriptors and restore traffic")

    ifindex = int(read(link / "ifindex"))
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE) as events:
        events.bind((0, RTMGRP_LINK))
        events.setblocking(False)
        print(f"Injected reset with RX descriptors {alternate} -> {original}", flush=True)
        with inject_once():
            result = command("ethtool", "-G", link.name, "rx", str(original), check=False)
            injected = read(FAULT / "times") == "0"
        if not injected:
            message = result.stderr.strip() or f"ethtool exit status {result.returncode}"
            raise RuntimeError(f"Admin Queue fault was not consumed ({message})")
        if not wait_for_traffic(link, peer, timeout, events, ifindex):
            raise Regression(f"traffic did not recover within {timeout:g}s (carrier {read(link / 'carrier')})")


def interrupted(signum, frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("interface", help="name of the iavf interface in an isolated guest")
    parser.add_argument("peer", type=ipaddress.IPv6Address, help="link-local IPv6 address of a lab peer")
    parser.add_argument("--timeout", type=int, default=30, help="recovery deadline in seconds (default: 30)")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}", args.interface):
        parser.error("invalid interface name")
    if not args.peer.is_link_local or args.peer.scope_id is not None:
        parser.error("provide a link-local IPv6 address without a scope suffix")
    if args.timeout < 3:
        parser.error("--timeout must be at least 3 seconds")
    signal.signal(signal.SIGTERM, interrupted)

    try:
        link = preflight(args.interface, args.peer)
        with open("/run/lock/iavf-reset-regression.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run_test(link, args.peer, args.timeout)
    except SkipTest as exc:
        print(f"SKIP {exc}", file=sys.stderr)
        return 4
    except Regression as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"ERROR {exc.stderr.strip() or exc}", file=sys.stderr)
        return 2
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, struct.error) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("ERROR test interrupted", file=sys.stderr)
        return 2
    print("PASS fault consumed, carrier and IPv6 traffic recovered with IFF_UP intact")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""Jinja filters used by the kmetal-validate playbooks.

IPv4 arithmetic (CIDRs, MetalLB "a-b" ranges, Kube-OVN "a..b" ranges, single addresses)
and a few parsers that would be unreadable in Jinja. Each filter is a short plain function;
playbooks/selftest.yml shows examples.
"""

import ipaddress
import json
import re


# --- IPv4 ------------------------------------------------------------------------------

def _lohi(r):
    """(lo, hi) integers for 'a-b', 'a..b', 'a/len' or 'a'. Raises ValueError if invalid."""
    r = str(r).replace(' ', '').replace('..', '-')
    if '-' in r:
        a, b = r.split('-', 1)
        lo, hi = int(ipaddress.IPv4Address(a)), int(ipaddress.IPv4Address(b))
        if hi < lo:
            raise ValueError('range %s ends before it starts' % r)
        return lo, hi
    if '/' in r:
        net = ipaddress.IPv4Network(r, strict=False)
        return int(net.network_address), int(net.broadcast_address)
    n = int(ipaddress.IPv4Address(r))
    return n, n


def kmv_valid_ip(s):
    """True for a dotted IPv4 address."""
    try:
        ipaddress.IPv4Address(str(s))
        return True
    except ValueError:
        return False


def kmv_valid_cidr(s):
    """True for a.b.c.d/len (host bits may be set)."""
    s = str(s)
    if '/' not in s:
        return False
    try:
        ipaddress.IPv4Network(s, strict=False)
        return True
    except ValueError:
        return False


def kmv_cidr_canonical(s):
    """True when the CIDR is a network address (no host bits set)."""
    try:
        ipaddress.IPv4Network(str(s), strict=True)
        return '/' in str(s)
    except ValueError:
        return False


def kmv_overlaps(a, b):
    """True when two ranges, CIDRs or addresses share at least one address."""
    try:
        a1, a2 = _lohi(a)
        b1, b2 = _lohi(b)
    except ValueError:
        return False
    return a1 <= b2 and b1 <= a2


def kmv_within(inner, outer):
    """True when every address of inner lies inside outer."""
    try:
        a1, a2 = _lohi(inner)
        b1, b2 = _lohi(outer)
    except ValueError:
        return False
    return a1 >= b1 and a2 <= b2


def kmv_contains(rng, ip):
    """True when the range or CIDR contains the address."""
    return kmv_within(kmv_ip(ip), rng)


def kmv_same_range(a, b):
    """True when two ranges cover the same addresses (10.0.0.0/30 == 10.0.0.0-10.0.0.3)."""
    try:
        return _lohi(a) == _lohi(b)
    except ValueError:
        return False


def kmv_host(cidr, offset=1):
    """Address at offset from the network address: '10.0.0.0/24' | kmv_host(1) -> 10.0.0.1."""
    net = ipaddress.IPv4Network(str(cidr), strict=False)
    return str(net.network_address + int(offset))


def kmv_ip(addr):
    """Address part of 'a.b.c.d/len'."""
    return str(addr).split('/')[0]


def kmv_prefix(addr, cidr):
    """Prefix length of a node address: its own /len, else the network's."""
    addr = str(addr)
    return addr.split('/')[1] if '/' in addr else str(cidr).split('/')[1]


# --- Kubernetes objects ------------------------------------------------------------------

def kmv_condition(obj, ctype='Ready'):
    """Status of the first condition of that type: 'True', 'False', 'Unknown' or ''."""
    for c in ((obj or {}).get('status') or {}).get('conditions') or []:
        if c.get('type') == ctype:
            return str(c.get('status', ''))
    return ''


def kmv_condition_message(obj, ctype='Ready'):
    """Message of the first condition of that type, or ''."""
    for c in ((obj or {}).get('status') or {}).get('conditions') or []:
        if c.get('type') == ctype:
            return str(c.get('message', ''))
    return ''


def kmv_ready(obj):
    """Ready condition True, or .status.ready true."""
    st = (obj or {}).get('status') or {}
    return kmv_condition(obj, 'Ready') == 'True' or st.get('ready') is True


def kmv_pod_ok(pod):
    """Succeeded, or Running with every container ready."""
    st = (pod or {}).get('status') or {}
    if st.get('phase') == 'Succeeded':
        return True
    return st.get('phase') == 'Running' and all(
        c.get('ready') for c in st.get('containerStatuses') or [])


def kmv_ready_output(text, marker='@@table@@'):
    """Readiness from `kubectl get X -o json`, a marker line, then `kubectl get X`.

    Returns {'ready': bool, 'status': dict}: ready when the Ready condition is True,
    .status.ready is true, or the READY printer column is True. An absent or unreadable
    part counts as not ready (the object may not exist yet).
    """
    parts = str(text or '').split(marker, 1)
    obj = {}
    try:
        if parts[0].strip():
            obj = json.loads(parts[0])
    except ValueError:
        obj = {}
    if not isinstance(obj, dict):
        obj = {}
    table = parts[1] if len(parts) > 1 else ''
    ready = kmv_ready(obj) or kmv_table_col(table, 'READY') == 'True'
    return {'ready': bool(ready), 'status': obj.get('status') or {}}


def kmv_table_col(text, column):
    """Value of a printer column in the first row of `kubectl get` table output.

    The column is located by its header's character offset, so multi-word headers and
    empty cells read the way the eye reads them.
    """
    lines = [ln for ln in str(text or '').splitlines() if ln.strip()]
    if len(lines) < 2:
        return ''
    head = lines[0]
    start = (' ' + head + ' ').find(' ' + column + ' ')
    if start < 0:
        return ''
    # the column ends where the next header starts (kubectl pads every column)
    end = len(lines[1])
    for i in range(start + len(column), len(head)):
        if head[i] != ' ' and head[i - 1] == ' ':
            end = i
            break
    cell = lines[1][start:end].strip()
    return cell.split(' ')[0] if cell else ''


# --- nodes -------------------------------------------------------------------------------

def kmv_link(links, iface):
    """The entry of `ip -d -j link` for an interface, or {}."""
    for l in links or []:
        if l.get('ifname') == iface:
            return l
    return {}


def kmv_link_parent(links, iface):
    """Physical parent of an interface in `ip -d -j link` output, following VLAN links."""
    name = iface
    for _ in range(4):
        nxt = kmv_link(links, name).get('link')
        if not nxt:
            break
        name = nxt
    return name


def kmv_ipv4(addrs, iface, with_prefix=True):
    """IPv4 addresses of an interface in `ip -j addr` output."""
    out = []
    for a in addrs or []:
        if a.get('ifname') != iface:
            continue
        for i in a.get('addr_info') or []:
            if i.get('family') == 'inet':
                out.append('%s/%s' % (i['local'], i['prefixlen']) if with_prefix else i['local'])
    return out


def kmv_ping_loss(text):
    """Packet loss percentage from ping output, as a string; '100' when unreadable."""
    m = re.search(r'([0-9.]+)% packet loss', str(text or ''))
    return m.group(1) if m else '100'


def kmv_netplan_has(yaml_text, iface):
    """True when an interface appears as a key in `netplan get` output."""
    rx = re.compile(r'^\s+"?%s"?:' % re.escape(iface), re.M)
    return bool(rx.search(str(yaml_text or '')))


def kmv_clusters_up(text, envs, keys):
    """Keys whose tenant Cluster is up, from `kubectl get clusters -o json`, a '---' line and
    `kubectl get machines -o json`.

    Up means: an Available or Ready condition is True, and at least `workers` Machines of
    the cluster are Running. envs: {key: {ns, cluster, workers}}.
    """
    parts = str(text or '').split('\n---\n')
    if len(parts) != 2:
        return []
    try:
        clusters = json.loads(parts[0]).get('items') or []
        machines = json.loads(parts[1]).get('items') or []
    except ValueError:
        return []
    up = []
    for k in keys or []:
        e = envs[k]
        c = next((c for c in clusters if c['metadata']['name'] == e['cluster']
                  and c['metadata']['namespace'] == e['ns']), None)
        if not c:
            continue
        if not any(kmv_condition(c, t) == 'True' for t in ('Available', 'Ready')):
            continue
        running = [m for m in machines if m['metadata']['namespace'] == e['ns']
                   and (m['metadata'].get('labels') or {}).get('cluster.x-k8s.io/cluster-name') == e['cluster']
                   and (m.get('status') or {}).get('phase') == 'Running']
        if len(running) >= int(e['workers']):
            up.append(k)
    return up


# --- misc --------------------------------------------------------------------------------

def kmv_seconds(v):
    """'30m' -> 1800, '1h' -> 3600, '90s' -> 90, '120' -> 120."""
    v = str(v).strip()
    mult = {'h': 3600, 'm': 60, 's': 1}.get(v[-1:])
    return int(v[:-1]) * mult if mult else int(v)


def kmv_joinc(items):
    """Comma-separated list."""
    return ', '.join(str(i) for i in items or [])


def kmv_version_status(version, target):
    """'match', 'prerelease', 'patch', 'minor' or 'unknown' for a chart version against the target.

    target 1.0.1: '1.0.1' -> match, 'v1.0.1-rc10' or '1.0.1-rc10+abc' -> prerelease,
    '1.0.0', '1.0.2', '1.0.2-rc1' -> patch (same minor), '1.1.0', '2.0.0', '0.9.0' -> minor,
    not X.Y.Z -> unknown.
    """
    v = str(version or '').lstrip('v').split('+')[0]
    if v == target:
        return 'match'
    if v.startswith(target + '-'):
        return 'prerelease'
    m = re.match(r'^(\d+)\.(\d+)\.\d+(-.*)?$', v)
    t = re.match(r'^(\d+)\.(\d+)\.\d+$', str(target))
    if not m or not t:
        return 'unknown'
    return 'patch' if m.groups()[:2] == t.groups() else 'minor'


def _k8s_version(v):
    """(major, minor, patch) of a Kubernetes version, with or without the leading v, or None."""
    m = re.match(r'^v?(\d+)\.(\d+)\.(\d+)', str(v or ''))
    return tuple(int(x) for x in m.groups()) if m else None


def _artifact(obj):
    """What the checks need of an image-builder Artifact.

    usable follows the os-image extension of the ClusterClass: Ready, not deprecated, booting
    straight into the installed system, with a delivered containerDisk or golden DataVolume.
    """
    status = obj.get('status') or {}
    methods = status.get('methods') or {}
    registry, volume = methods.get('registry') or {}, methods.get('dataVolume') or {}
    layout = ((obj.get('spec') or {}).get('disk') or {}).get('layout') or {}
    delivered = bool((registry.get('completed') and registry.get('containerDiskImage'))
                     or (volume.get('completed') and volume.get('dataVolumeRef')))
    why = ''
    if 'images.kmetal.io/deprecated' in (obj['metadata'].get('annotations') or {}):
        why = 'deprecated'
    elif status.get('phase') != 'Ready':
        why = 'phase ' + (status.get('phase') or 'unknown')
    elif not delivered:
        why = 'no containerDisk or golden DataVolume delivered'
    elif layout.get('bootActive') is False:
        why = 'disk.layout.bootActive is off'
    return {'name': obj['metadata']['name'], 'version': status.get('kubernetesVersion') or '',
            'usable': not why, 'why': why, 'created': obj['metadata'].get('creationTimestamp') or ''}


def kmv_artifact_for(artifacts, version):
    """The Artifact a Cluster at this Kubernetes version boots from, or {}.

    Only the minor has to match: usable ones first, then the exact version, then the newest.
    """
    want = _k8s_version(version)
    found = [a for a in map(_artifact, artifacts or [])
             if want and (_k8s_version(a['version']) or ())[:2] == want[:2]]
    return max(found, default={}, key=lambda a: (
        a['usable'], _k8s_version(a['version']) == want, a['created']))


def kmv_artifact_versions(artifacts):
    """Kubernetes versions of the usable Artifacts, newest first."""
    versions = {a['version'] for a in map(_artifact, artifacts or [])
                if a['usable'] and _k8s_version(a['version'])}
    return sorted(versions, key=_k8s_version, reverse=True)


def kmv_image_test_version(artifacts, requested=''):
    """Kubernetes version of the test image: {'version': 'vX.Y.Z' or '', 'why': reason when empty}.

    Clusters that pin no image follow the highest usable Artifact of a minor not above theirs,
    the newest one on a tie. The test image must stay below it, or their workers would roll onto it.
    """
    usable = [_k8s_version(v) for v in kmv_artifact_versions(artifacts)]
    if requested:
        want = _k8s_version(requested)
        if not want:
            return {'version': '', 'why': '%s is not a vX.Y.Z version' % requested}
        rivals = [u for u in usable if u[:2] <= want[:2]]
        if rivals and max(rivals) <= want:
            return {'version': '', 'why': 'Clusters without a pinned image would switch from v%d.%d.%d to a v%d.%d.%d test image; '
                                          'choose a lower patch of an available image' % (max(rivals) + want)}
    else:
        want = next(((u[0], u[1], u[2] - 1) for u in usable if u[2] > 0), None)
        if not want:
            return {'version': '', 'why': 'no usable Artifact to stay one patch below (found: %s); set kmv_e2e_image_k8s_version'
                                          % (', '.join('v%d.%d.%d' % u for u in usable) or 'none')}
    return {'version': 'v%d.%d.%d' % want, 'why': ''}


# --- bare metal provisioning ---------------------------------------------------------------

def kmv_baremetal_ip_problems(bm):
    """What is wrong with the addresses of KMetal spec.bareMetal: a list of sentences."""
    net = bm.get('provisioning') or {}
    cidr, leases = net.get('cidrBlock') or '', net.get('dhcpRange') or ''
    if not kmv_valid_cidr(cidr):
        return ['provisioning.cidrBlock %s is not an IPv4 CIDR' % (cidr or '(empty)')]
    fixed = [('bootAPI', bm.get('bootAPI')), ('bootServer', bm.get('bootServer')),
             ('dnsmasqAddress', net.get('dnsmasqAddress')), ('gateway', net.get('gateway'))]
    out, seen = [], {}
    if not kmv_within(leases, cidr):
        out.append('dhcpRange %s is invalid or not inside cidrBlock %s' % (leases or '(empty)', cidr))
    for name, ip in fixed:
        if not kmv_valid_ip(ip or ''):
            out.append('%s %s is not an IPv4 address' % (name, ip or '(empty)'))
            continue
        if not kmv_contains(cidr, ip):
            out.append('%s %s is outside cidrBlock %s' % (name, ip, cidr))
        if kmv_contains(leases, ip):
            out.append('%s %s is inside dhcpRange %s: dnsmasq could lease it to a host' % (name, ip, leases))
        if ip in seen:
            out.append('%s and %s are both %s' % (seen[ip], name, ip))
        seen.setdefault(ip, name)
    return out


# --- live migration ------------------------------------------------------------------------

def kmv_rwx_block(claim_property_sets):
    """True when one CDI claimPropertySet pairs ReadWriteMany with Block."""
    return any(s.get('volumeMode') == 'Block' and 'ReadWriteMany' in (s.get('accessModes') or [])
               for s in claim_property_sets or [])


def kmv_pinned_vms(items):
    """VMs with a disk on a PVC that is not ReadWriteMany: [{'vm': 'ns/name', 'pvcs': [...]}].

    items: the mixed list of `kubectl get virtualmachines,virtualmachineinstances,pvc -A`. The
    VMI is read too, for the volumes hotplugged into the running machine.
    """
    modes, disks = {}, {}
    for o in items or []:
        ns, name, spec = o['metadata']['namespace'], o['metadata']['name'], o.get('spec') or {}
        if o['kind'] == 'PersistentVolumeClaim':
            modes[(ns, name)] = spec.get('accessModes') or []
            continue
        if o['kind'] == 'VirtualMachine':
            spec = (spec.get('template') or {}).get('spec') or {}
        for v in spec.get('volumes') or []:
            pvc = (v.get('persistentVolumeClaim') or {}).get('claimName') or (v.get('dataVolume') or {}).get('name')
            if pvc:
                disks.setdefault((ns, name), set()).add(pvc)
    out = []
    for (ns, name), pvcs in sorted(disks.items()):
        pinned = sorted(p for p in pvcs if (ns, p) in modes and 'ReadWriteMany' not in modes[(ns, p)])
        if pinned:
            out.append({'vm': '%s/%s' % (ns, name), 'pvcs': pinned})
    return out


def kmv_unpaired_cpus(nodes):
    """Nodes whose host CPU model no other node can run: ['name (model)'].

    A VM with the default host-model CPU only migrates to a node that KubeVirt labelled as
    supporting the model of the node it leaves.
    """
    host, target = 'host-model-cpu.node.kubevirt.io/', 'cpu-model-migration.node.kubevirt.io/'
    labels = {n['metadata']['name']: n['metadata'].get('labels') or {} for n in nodes or []}
    out = []
    for name, own in labels.items():
        for model in (k[len(host):] for k, v in own.items() if k.startswith(host) and v == 'true'):
            if not any(o.get(target + model) == 'true' for n, o in labels.items() if n != name):
                out.append('%s (%s)' % (name, model))
    return out


class FilterModule(object):
    def filters(self):
        return {name: fn for name, fn in globals().items()
                if name.startswith('kmv_') and callable(fn)}

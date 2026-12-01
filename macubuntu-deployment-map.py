"""Produce static, non-executing tool and MCP configuration inventories.

Outputs indicate declarations and the initial dispatcher predicate for empty
arguments, not end-to-end functionality, security, or host compatibility.
"""
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from celina_pkg import approval, config, tools

ROOT = Path('/home/user/macubuntu')
schema = json.loads((ROOT / 'features/celina/config/neural-schema.json').read_text())
manifest = json.loads((ROOT / 'system/capabilities/celina-capabilities.json').read_text())
category = defaultdict(list)
for domain, spec in schema['tool_domains'].items():
    for tool in spec.get('tools', []):
        category[tool].append(domain)
tiers = schema['security_policy']
schema_names = {t['function']['name'] for t in tools.TOOL_SCHEMAS}
impl_names = set(tools._AUTO_TOOL_MAP) | set(tools._APPROVAL_TOOL_MAP) | {'run_skill', 'autonomous_gui_task'}
cfg_names = config.TIER1_AUTO_TOOLS | config.TIER2_APPROVAL_TOOLS
disk_names = set(tiers['tier1_auto_tools']) | set(tiers['tier2_approval_tools'])
dom_names = set(category)
manifest_names = set(manifest['tools'])
risk_names = set(approval.TOOL_RISK_MAP)
with open('/home/user/macubuntu-workspace-tool-map.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['name', 'schema_domains', 'tier', 'handler_map', 'empty_args_risk',
                'initial_dispatcher_gate_empty_args', 'manifest_network_egress', 'limitations'])
    for name in sorted(schema_names):
        auto = name in tools._AUTO_TOOL_MAP
        ap = name in tools._APPROVAL_TOOL_MAP
        tier2 = name in config.TIER2_APPROVAL_TOOLS
        tier1 = name in config.TIER1_AUTO_TOOLS
        risk = approval.classify_risk(name, {})
        denied = tier2 or not tier1 or ap or name in {'run_skill', 'autonomous_gui_task'} or risk != approval.RiskLevel.READ_ONLY
        w.writerow([name, '|'.join(category[name]), 'tier2' if tier2 else 'tier1' if tier1 else 'unknown',
                    ('auto' if auto else '') + ('+approval' if ap else '') or ('special' if name in {'run_skill', 'autonomous_gui_task'} else 'not_mapped'),
                    risk.value, 'denied' if denied else 'passes_initial_gate_only',
                    manifest['tools'].get(name, {}).get('network_egress', ''),
                    'Static only; real arguments, later gates, guards, dependencies and host can change result'])
print('TOOL_COUNTS', {k:len(v) for k,v in {'schema':schema_names, 'implementation':impl_names, 'config':cfg_names, 'disk':disk_names, 'domain':dom_names, 'risk_map':risk_names, 'manifest':manifest_names}.items()})
print('NON_RISK_PARITY', schema_names == impl_names == cfg_names == disk_names == dom_names == manifest_names)
print('RISK_EXTRA', sorted(risk_names - schema_names), 'RISK_MISSING', sorted(schema_names-risk_names))
with open('/home/user/macubuntu-workspace-tool-map.csv', encoding='utf-8', newline='') as f:
    print('INITIAL_GATE_EMPTY_ARGS', dict(Counter(row['initial_dispatcher_gate_empty_args'] for row in csv.DictReader(f))))
mcp = json.loads((ROOT / 'features/celina/config/mcp-servers.json').read_text())
with open('/home/user/macubuntu-workspace-mcp-map.csv', 'w', newline='', encoding='utf-8') as f:
    w=csv.writer(f)
    w.writerow(['catalog', 'name', 'enabled_in_repo_config', 'role', 'transport', 'command_or_url', 'sandbox_declared', 'integrity', 'notes'])
    for catalog in ('mcpServers','servers'):
        for name, item in mcp.get(catalog,{}).items():
            cmd=item.get('command', item.get('url', ''))
            if isinstance(cmd,list): cmd=' '.join(cmd)
            extra=[]
            if '@latest' in str(cmd) or '@latest' in str(item.get('args','')): extra.append('floating_latest')
            if 'placeholder' in str(item.get('integrity','')): extra.append('placeholder_integrity')
            extra.append('declared configuration only; no server launched')
            w.writerow([catalog,name,item.get('enabled'),item.get('role',''),item.get('transport',''),cmd,item.get('sandbox',''),item.get('integrity',''),'; '.join(extra)])
for cat in ('mcpServers','servers'):
    s=mcp.get(cat,{})
    print('MCP_CATALOG',cat,'count',len(s),'enabled',sum(bool(i.get('enabled')) for i in s.values()),
          'placeholder',sum('placeholder' in str(i.get('integrity','')) for i in s.values()),
          'floating_latest',sum('@latest' in str(i.get('command','')) or '@latest' in str(i.get('args','')) for i in s.values()))
print('MAPS_WRITTEN /home/user/macubuntu-workspace-tool-map.csv /home/user/macubuntu-workspace-mcp-map.csv')

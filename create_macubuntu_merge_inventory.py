#!/usr/bin/env python3
"""Read-only, point-in-time physical inventory and conservative merge map."""
from __future__ import annotations

import ast
import csv
import hashlib
import os
import re
import stat
import subprocess
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

MAIN = Path('/home/user/macubuntu')
GATE = Path('/home/user/celina-gate47')
BASE = Path('/home/user')
CSV_PATH = BASE / 'macubuntu-complete-file-merge-map.csv'
DIR_CSV = BASE / 'macubuntu-complete-folder-map.csv'
GIT_CSV = BASE / 'macubuntu-git-metadata-inventory.csv'
SYMBOL_CSV = BASE / 'macubuntu-changed-python-symbol-map.csv'
HUNK_CSV = BASE / 'macubuntu-changed-file-hunks.csv'
XLSX = BASE / 'macubuntu-complete-integration-inventory.xlsx'
SUMMARY = BASE / 'macubuntu-complete-integration-inventory.md'


def git(root, *args, input_bytes=None, okay=(0,)):
    proc = subprocess.run(['git', '-C', str(root), *args], input=input_bytes,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode not in okay:
        raise RuntimeError(f"git {args} at {root}: {proc.stderr.decode(errors='replace')}")
    return proc.stdout


def git_info(root):
    tracked = {os.fsdecode(x) for x in git(root, 'ls-files', '-z').split(b'\0') if x}
    ignored = {os.fsdecode(x) for x in git(root, 'ls-files', '--others', '--ignored', '--exclude-standard', '-z').split(b'\0') if x}
    untracked = {os.fsdecode(x) for x in git(root, 'ls-files', '--others', '--exclude-standard', '-z').split(b'\0') if x}
    raw = git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all').split(b'\0')
    status = {}
    i = 0
    while i < len(raw) and raw[i]:
        item = raw[i]
        code = item[:2].decode('ascii')
        path = os.fsdecode(item[3:])
        status[path] = code
        i += 2 if ('R' in code or 'C' in code) else 1
    return {'tracked': tracked, 'ignored': ignored, 'untracked': untracked, 'status': status,
            'head': git(root, 'rev-parse', 'HEAD').decode().strip(),
            'branch': git(root, 'branch', '--show-current').decode().strip()}


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def scan(root):
    objects, dirs, errors = {}, {}, []
    def failed(e): errors.append(str(e))
    for here, children, filenames in os.walk(root, topdown=True, followlinks=False, onerror=failed):
        here = Path(here)
        if here == root and '.git' in children:
            children.remove('.git')
        keep = []
        for name in children:
            p = here / name
            rel = p.relative_to(root).as_posix()
            try:
                st = p.lstat()
                if stat.S_ISLNK(st.st_mode):
                    objects[rel] = {'type': 'symlink to directory', 'size': st.st_size,
                                    'mode': oct(stat.S_IMODE(st.st_mode)), 'sha256': '', 'target': os.readlink(p)}
                elif stat.S_ISDIR(st.st_mode):
                    dirs[rel] = {'mode': oct(stat.S_IMODE(st.st_mode))}
                    keep.append(name)
                else:
                    errors.append('Unexpected directory entry: ' + str(p))
            except OSError as exc:
                errors.append(f'{p}: {exc}')
        children[:] = keep
        for name in filenames:
            if here == root and name == '.git':
                continue
            p = here / name
            rel = p.relative_to(root).as_posix()
            try:
                st = p.lstat()
                if stat.S_ISLNK(st.st_mode):
                    typ, sha, target = 'symlink', '', os.readlink(p)
                elif stat.S_ISREG(st.st_mode):
                    typ, sha, target = 'regular file', digest(p), ''
                else:
                    typ, sha, target = 'special file', '', ''
                objects[rel] = {'type': typ, 'size': st.st_size, 'mode': oct(stat.S_IMODE(st.st_mode)),
                                'sha256': sha, 'target': target}
            except OSError as exc:
                errors.append(f'{p}: {exc}')
    if errors:
        raise RuntimeError('Physical inventory incomplete: ' + '; '.join(errors))
    return objects, dirs


def meta_scan(root):
    result, errors = [], []
    def failed(e): errors.append(str(e))
    for here, children, files in os.walk(root, topdown=True, followlinks=False, onerror=failed):
        here = Path(here)
        for name in children + files:
            path = here / name
            try:
                st = path.lstat()
                typ = ('symlink' if stat.S_ISLNK(st.st_mode) else 'folder' if stat.S_ISDIR(st.st_mode)
                       else 'regular file' if stat.S_ISREG(st.st_mode) else 'special file')
                result.append({'path': str(path), 'relative_to_git': path.relative_to(root).as_posix(),
                               'type': typ, 'bytes': st.st_size if typ != 'folder' else '',
                               'action': 'Git internal: do not merge/copy manually'})
            except OSError as exc:
                errors.append(f'{path}: {exc}')
    if errors:
        raise RuntimeError('Git metadata inventory incomplete: ' + '; '.join(errors))
    return sorted(result, key=lambda x: x['relative_to_git'])


def group(path):
    p = PurePosixPath(path).parts
    if len(p) == 1: return '(root)'
    if p[0] == 'features' and len(p) >= 3: return '/'.join(p[:3])
    if p[0] in {'tests', 'audit-reports', 'system', 'docs', 'apps'} and len(p) >= 3:
        return '/'.join(p[:2])
    return p[0]


def kind(path):
    if path.startswith('tests/') or '/tests/' in path: return 'test'
    ext = PurePosixPath(path).suffix.lower()
    if ext == '.py': return 'Python source'
    if ext in ('.sh', '.bash'): return 'shell'
    if ext in ('.md', '.rst', '.txt'): return 'documentation/evidence'
    if ext in ('.so', '.a', '.o', '.bin'): return 'native/binary'
    if ext in ('.json', '.toml', '.yaml', '.yml', '.ini', '.conf', '.service', '.timer'):
        return 'config/data/service'
    return 'other'


def state(path, info):
    if path in info['tracked']:
        code = info['status'].get(path, '  ')
        return 'tracked, clean' if code == '  ' else f'tracked, Git status {code}'
    if path in info['ignored']: return 'ignored, untracked'
    if path in info['untracked']: return 'untracked, not ignored'
    return 'not listed by Git (check manually)'


def diff_stats(path):
    proc = subprocess.run(['git', 'diff', '--no-index', '--numstat', '--', str(MAIN / path), str(GATE / path)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode not in (0, 1): return ('', '', 'diff unavailable')
    first = proc.stdout.splitlines()[0].split(b'\t', 2) if proc.stdout else []
    if len(first) < 2: return ('', '', 'no line summary')
    if first[0] == b'-': return ('', '', 'binary or not line-comparable')
    return (int(first[0]), int(first[1]), 'lines added/deleted: main -> Gate; not semantic review')


def symbols(root, path):
    source = (root / path).read_text(encoding='utf-8')
    tree = ast.parse(source, filename=str(root / path))
    found = {}
    occurrence = Counter()
    class Visitor(ast.NodeVisitor):
        def __init__(self): self.scope = []
        def collect(self, node, typ):
            qual = '.'.join(self.scope + [node.name])
            occurrence[(qual, typ)] += 1
            key = (qual, typ, occurrence[(qual, typ)])
            canonical = ast.dump(node, include_attributes=False)
            found[key] = {'line': node.lineno, 'hash': hashlib.sha256(canonical.encode()).hexdigest()}
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()
        def visit_ClassDef(self, node): self.collect(node, 'class')
        def visit_FunctionDef(self, node): self.collect(node, 'function')
        def visit_AsyncFunctionDef(self, node): self.collect(node, 'async function')
    Visitor().visit(tree)
    top = [n for n in tree.body if not isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))]
    canonical = ast.dump(ast.Module(body=top, type_ignores=[]), include_attributes=False)
    found[('<module non-definition statements>', 'module', 1)] = {'line': 1, 'hash': hashlib.sha256(canonical.encode()).hexdigest()}
    return found


def diff_hunks(path):
    proc = subprocess.run(['git', 'diff', '--no-index', '--unified=0', '--no-color', '--', str(MAIN / path), str(GATE / path)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode not in (0, 1):
        return [{'relative path': path, 'main range': '', 'Gate range': '', 'context': 'Diff unavailable; inspect manually.'}]
    rows = []
    for line in proc.stdout.decode('utf-8', errors='replace').splitlines():
        match = re.match(r'^@@ -(\d+(?:,\d+)?) \+(\d+(?:,\d+)?) @@(.*)$', line)
        if match:
            rows.append({'relative path': path, 'main range': match.group(1), 'Gate range': match.group(2),
                         'context': match.group(3).strip()})
    return rows


def notes(path):
    if path == 'ARCHITECTURE.md':
        return 'Main has preserved uncommitted edits; reconcile Gate text surgically, never overwrite main wholesale.'
    if path == 'features/celina/celina_pkg/config.py':
        return 'Protected: user chose main SmolLM fallback baseline. Do not replace with Gate version; reconcile only approved scope.'
    if path == 'selfimprove/protected_hashes.json':
        return 'Protected six-source manifest: preserve main config hash; only approval.py hash separately authorized with its change.'
    if path == 'features/celina/celina_pkg/approval.py':
        return 'Protected: scoped approval-card/token fixes only; legacy callbacks remain unauthenticated. Do not claim secure.'
    if path.startswith('features/celina/celina_pkg/approval_'):
        return 'Gate WIP prototype; not wired/authenticated/confined. Review and complete before production integration.'
    if path == 'features/celina/celina_pkg/calendar_bridge.py':
        return 'Reconcile calendar text fixes; legacy approval binding unresolved. Do not treat callback as secure.'
    if path == 'tests/test_gate47_calendar_binding.py':
        return 'Seven cases previously failed; preserve intent and adapt only to reviewed secure approval design.'
    if path == 'tests/test_gate47_worker_approval_session.py':
        return 'First run failed collection due to stray line, since removed; cases not rerun.'
    if path in {
        'features/celina/celina_pkg/capability_bus.py', 'features/celina/celina_pkg/cli_bridge.py',
        'features/celina/celina_pkg/autonomy/engine.py', 'features/celina/celina_pkg/everyday_agents.py',
        'features/celina/celina_pkg/gear0_media.py', 'features/celina/celina_pkg/router.py',
        'features/celina/celina_pkg/tools.py', 'features/celina/celina_pkg/seed_knowledge.py'}:
        return 'Gate WIP includes temporary feature-disabling guards. Preserve main functionality and restore via reviewed secure dispatch.'
    if path.startswith('audit-reports/'):
        return 'Historical audit/evidence: preserve both versions and main-only artifacts; do not discard as generated.'
    if path == 'features/celina/celina_pkg/celina_gear0_ffi.so':
        return 'Ignored main-only native binary: preserve; provenance/compatibility not assessed.'
    if path == '.coverage': return 'Ignored main-only coverage database: preserve pending separate review; not source code.'
    if path == 'GATE47_APPROVAL_SECURITY_DESIGN.md': return 'Gate design/evidence document; preserve approval context and reconcile with main documentation.'
    if path.startswith('tests/test_gate47_'): return 'Gate hardening test: add after review; test intent/compatibility must be retained.'
    return ''


def init_sheet(ws, headers, widths=None):
    ws.append(headers)
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = f'A1:{get_column_letter(len(headers))}1'
    for cell in ws[1]:
        cell.fill = PatternFill('solid', fgColor='17365D')
        cell.font = Font(color='FFFFFF', bold=True)
        cell.alignment = Alignment(vertical='center', wrap_text=True)
    ws.row_dimensions[1].height = 30
    for i, head in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(head, min(max(len(head)+4, 16), 42))


def write_dicts(path, headers, rows):
    with path.open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=headers, extrasaction='ignore')
        w.writeheader(); w.writerows(rows)


def main():
    before = {name: git_info(root) for name, root in [('main', MAIN), ('gate', GATE)]}
    ma, md = scan(MAIN)
    ga, gd = scan(GATE)
    after = {name: git_info(root) for name, root in [('main', MAIN), ('gate', GATE)]}
    if before != after: raise RuntimeError('Git status/HEAD changed during inventory; retry after activity stops')
    for label, objs, info in [('main', ma, before['main']), ('gate', ga, before['gate'])]:
        absent = (info['tracked'] | info['untracked'] | info['ignored']) - set(objs)
        documented_deletions = {p for p in absent if p in info['tracked'] and 'D' in info['status'].get(p, '')}
        unexpected = absent - documented_deletions
        if unexpected: raise RuntimeError(f'{label}: Git-listed paths unexpectedly missing physically: {sorted(unexpected)[:10]}')

    gate_only = sorted(set(ga) - set(ma))
    check = git(MAIN, 'check-ignore', '-z', '--stdin', input_bytes=b''.join(os.fsencode(p)+b'\0' for p in gate_only), okay=(0,1))
    ignored_if_added = {os.fsdecode(x) for x in check.split(b'\0') if x}
    byname, byhash = defaultdict(list), defaultdict(list)
    for path, obj in ma.items():
        byname[PurePosixPath(path).name].append(path)
        if obj['sha256']: byhash[obj['sha256']].append(path)
    rows = []
    for path in sorted(set(ma) | set(ga)):
        a, b = ma.get(path), ga.get(path)
        adds = dels = ''; diff_note = ''
        if a and b:
            if a['type'] != b['type']:
                category = 'Type differs'
            elif a['sha256'] != b['sha256'] or a['target'] != b['target']:
                category = 'Content differs'
                if a['type'] == b['type'] == 'regular file': adds, dels, diff_note = diff_stats(path)
            elif a['mode'] != b['mode']:
                category = 'Mode differs only'
            else:
                category = 'Identical'
        else: category = 'Main only' if a else 'Gate only'
        if category == 'Identical': action = 'Keep main; no file copy required.'
        elif category == 'Mode differs only': action = 'Keep contents; review mode. Restore approved main executable bit at integration, not before.'
        elif category in ('Content differs', 'Type differs'): action = 'Reconcile into same relative main path; do not blindly replace.'
        elif category == 'Main only': action = 'Preserve main path; do not delete because Gate lacks it.'
        else: action = 'Proposed addition at same relative main path, subject to semantic/security review and tests.'
        n = notes(path)
        if a and not b and path.startswith('apps/') and 'D' in before['gate']['status'].get(path, ''):
            n = (n + ' ' if n else '') + 'Removed from Gate at user request after equality verification; preserve main and do not propagate the Gate deletion.'
        if path in ignored_if_added: n = (n + ' ' if n else '') + 'Gate-only path matches main ignore rules; review explicit tracking, do not silently omit.'
        if a and path in before['main']['ignored']:
            n = (n + ' ' if n else '') + 'Ignored main file exists physically; preserve pending separate review.'
        candidates_hash = byhash.get(b['sha256'], []) if category == 'Gate only' and b and b['sha256'] else []
        candidates_name = byname.get(PurePosixPath(path).name, []) if category == 'Gate only' else []
        rows.append({
            'subsystem': group(path), 'relative path': path, 'kind': kind(path), 'comparison': category,
            'suggested action': action, 'main path / intended destination': str(MAIN / path),
            'Gate source path': str(GATE / path) if b else '',
            'main present': 'yes' if a else 'no', 'Gate present': 'yes' if b else 'no',
            'main Git state': state(path, before['main']) if a else '',
            'Gate Git state': state(path, before['gate']) if b or path in before['gate']['tracked'] else '',
            'main type': a['type'] if a else '', 'Gate type': b['type'] if b else '',
            'main size bytes': a['size'] if a else '', 'Gate size bytes': b['size'] if b else '',
            'main mode': a['mode'] if a else '', 'Gate mode': b['mode'] if b else '',
            'main SHA-256': a['sha256'] if a else '', 'Gate SHA-256': b['sha256'] if b else '',
            'main symlink target': a['target'] if a else '', 'Gate symlink target': b['target'] if b else '',
            'diff lines added': adds, 'diff lines deleted': dels, 'diff explanation': diff_note,
            'Gate only: exact-content candidate main paths': ' | '.join(candidates_hash),
            'Gate only: same-filename candidate main paths': ' | '.join(candidates_name),
            'Gate-only ignored by main rules': 'yes' if path in ignored_if_added else '',
            'review notes': n})

    symbol_rows, hunk_rows = [], []
    for row in rows:
        path, category = row['relative path'], row['comparison']
        if category == 'Content differs' and row['main type'] == row['Gate type'] == 'regular file':
            hunk_rows.extend(diff_hunks(path))
        if not path.endswith('.py') or category in ('Identical', 'Mode differs only', 'Type differs'):
            continue
        try:
            m = symbols(MAIN, path) if path in ma else {}
            g = symbols(GATE, path) if path in ga else {}
        except (OSError, UnicodeError, SyntaxError) as exc:
            symbol_rows.append({'relative path': path, 'symbol': '<unavailable>', 'kind': '', 'occurrence': '',
                                'comparison': 'Parse failed', 'main line': '', 'Gate line': '',
                                'main destination': str(MAIN / path), 'note': f'Manual review required: {exc}'})
            continue
        for key in sorted(set(m) | set(g)):
            a, b = m.get(key), g.get(key)
            if a and b and a['hash'] == b['hash']:
                continue
            comparison = 'modified' if a and b else 'main only' if a else 'Gate only'
            symbol_rows.append({'relative path': path, 'symbol': key[0], 'kind': key[1], 'occurrence': key[2],
                                'comparison': comparison, 'main line': a['line'] if a else '',
                                'Gate line': b['line'] if b else '', 'main destination': str(MAIN / path),
                                'note': 'AST structural comparison only; nested changes also mark their containing function/class. Not semantic review.'})

    drows = []
    for path in sorted(set(md) | set(gd)):
        a, b = md.get(path), gd.get(path)
        cat = 'both' if a and b else 'main only' if a else 'Gate only'
        prefix = path + '/'
        def counts(objects, directories):
            return (sum(x.startswith(prefix) for x in objects), sum(x.startswith(prefix) for x in directories))
        af, ad = counts(ma, md); bf, bd = counts(ga, gd)
        drows.append({'folder relative path': path, 'main folder': str(MAIN / path) if a else '',
                      'Gate folder': str(GATE / path) if b else '', 'intended main folder': str(MAIN / path),
                      'presence': cat, 'main recursive files': af if a else '', 'Gate recursive files': bf if b else '',
                      'main descendant folders': ad if a else '', 'Gate descendant folders': bd if b else '',
                      'action': 'Preserve' if cat == 'main only' else 'Create as needed after reviewed additions' if cat == 'Gate only' else 'Use existing main folder; review contained files individually'})

    metas = meta_scan(MAIN / '.git')
    mheaders = ['path', 'relative_to_git', 'type', 'bytes', 'action']
    headers = list(rows[0]) if rows else []
    dheaders = list(drows[0]) if drows else []
    syheaders = ['relative path', 'symbol', 'kind', 'occurrence', 'comparison', 'main line', 'Gate line', 'main destination', 'note']
    hheaders = ['relative path', 'main range', 'Gate range', 'context']
    pointer = {'path': str(GATE/'.git'), 'relative_to_git': '(Gate worktree pointer file)', 'type': 'regular file',
               'bytes': (GATE/'.git').lstat().st_size, 'action': 'Do not merge/copy manually'}
    write_dicts(CSV_PATH, headers, rows); write_dicts(DIR_CSV, dheaders, drows); write_dicts(GIT_CSV, mheaders, metas+[pointer])
    write_dicts(SYMBOL_CSV, syheaders, symbol_rows); write_dicts(HUNK_CSV, hheaders, hunk_rows)
    status_count = Counter(row['comparison'] for row in rows)
    main_types = Counter(x['type'] for x in ma.values()); gate_types = Counter(x['type'] for x in ga.values())
    meta_types = Counter(x['type'] for x in metas)
    subs = defaultdict(Counter)
    for row in rows:
        subs[row['subsystem']]['union'] += 1
        subs[row['subsystem']][row['comparison']] += 1
        subs[row['subsystem']]['main'] += row['main present'] == 'yes'
        subs[row['subsystem']]['gate'] += row['Gate present'] == 'yes'
    sh = ['subsystem','main files','Gate files','union','identical','content/type differs','mode differs','main only','Gate only']
    srows = []
    for key, c in sorted(subs.items()):
        srows.append([key,c['main'],c['gate'],c['union'],c['Identical'],c['Content differs']+c['Type differs'],c['Mode differs only'],c['Main only'],c['Gate only']])

    wb = Workbook(); overview = wb.active; overview.title = 'Overview'
    overview.append(['MACUBUNTU — COMPLETE PHYSICAL INVENTORY AND MERGE MAP'])
    overview['A1'].font = Font(bold=True, size=15, color='17365D')
    values = [
      ('Scope', 'Physical worktrees recursively, including hidden and ignored project files. .git listed separately; no symlink targets followed.'),
      ('Main checkout', str(MAIN)), ('Main HEAD / branch', before['main']['head']+' / '+before['main']['branch']),
      ('Main project folders (excluding .git and root)', len(md)), ('Main project regular files', main_types['regular file']),
      ('Main project symlinks / special files', len(ma)-main_types['regular file']),
      ('Main ignored untracked project files', len(before['main']['ignored'])),
      ('Gate worktree', str(GATE)), ('Gate HEAD / branch', before['gate']['head']+' / '+before['gate']['branch']),
      ('Gate project folders (excluding root/.git pointer)', len(gd)), ('Gate project regular files', gate_types['regular file']),
      ('Gate project symlinks / special files', len(ga)-gate_types['regular file']),
      ('Gate ignored untracked project files', len(before['gate']['ignored'])),
      ('Project union paths', len(rows)), ('Identical', status_count['Identical']),
      ('Content/type differs', status_count['Content differs']+status_count['Type differs']),
      ('Mode only', status_count['Mode differs only']), ('Main only', status_count['Main only']), ('Gate only', status_count['Gate only']),
      ('Gate-only paths ignored by main rules', len(ignored_if_added)),
      ('Shared main .git internal folders (excluding .git root)', meta_types['folder']),
      ('Shared main .git internal regular files', meta_types['regular file']),
      ('Gate .git pointer', '1 file, separately listed; points to shared main Git metadata, not project code.'),
      ('Important', 'Do not copy/merge Git metadata. Preserve ignored and main-only data. Counts are a point-in-time inventory, not a semantic or security audit.'),
      ('Status', 'No changes were made to either worktree. Gate WIP is incomplete; no production merge or test claim.'),
    ]
    for key,val in values: overview.append([key,val])
    overview.column_dimensions['A'].width=44; overview.column_dimensions['B'].width=115
    overview.freeze_panes='A2'
    for row in overview.iter_rows(min_row=2):
        row[0].font=Font(bold=True); row[1].alignment=Alignment(wrap_text=True, vertical='top')
    ws=wb.create_sheet('File map'); init_sheet(ws,headers,{'relative path':68,'suggested action':62,'main path / intended destination':75,'Gate source path':75,'main SHA-256':66,'Gate SHA-256':66,'review notes':80,'Gate only: exact-content candidate main paths':75,'Gate only: same-filename candidate main paths':75})
    fills={'Identical':'E8F3EA','Content differs':'FFF2CC','Type differs':'FCE4D6','Mode differs only':'E7E6FF','Main only':'DAE8FC','Gate only':'FCE4D6'}
    for r in rows:
        ws.append([r[h] for h in headers]); ws.cell(ws.max_row,4).fill=PatternFill('solid',fgColor=fills.get(r['comparison'],'FFFFFF'))
    ws.auto_filter.ref=f'A1:{get_column_letter(len(headers))}{ws.max_row}'
    wsd=wb.create_sheet('Folder map'); init_sheet(wsd,dheaders,{'folder relative path':60,'main folder':70,'Gate folder':70,'intended main folder':70,'action':65})
    for r in drows: wsd.append([r[h] for h in dheaders])
    wsd.auto_filter.ref=f'A1:{get_column_letter(len(dheaders))}{wsd.max_row}'
    wss=wb.create_sheet('Subsystem totals'); init_sheet(wss,sh,{'subsystem':46})
    for r in srows:wss.append(r)
    wss.auto_filter.ref=f'A1:I{wss.max_row}'
    wsy=wb.create_sheet('Changed Python symbols'); init_sheet(wsy,syheaders,{'relative path':66,'symbol':60,'main destination':76,'note':82})
    for r in symbol_rows:wsy.append([r[h] for h in syheaders])
    wsy.auto_filter.ref=f'A1:{get_column_letter(len(syheaders))}{wsy.max_row}'
    wsh=wb.create_sheet('Changed file hunks'); init_sheet(wsh,hheaders,{'relative path':76,'context':90})
    for r in hunk_rows:wsh.append([r[h] for h in hheaders])
    wsh.auto_filter.ref=f'A1:{get_column_letter(len(hheaders))}{wsh.max_row}'
    wsg=wb.create_sheet('Git metadata'); init_sheet(wsg,mheaders,{'path':85,'relative_to_git':70,'action':43})
    for r in metas: wsg.append([r[h] for h in mheaders])
    wsg.append([pointer[h] for h in mheaders])
    wsg.auto_filter.ref=f'A1:E{wsg.max_row}'
    wb.save(XLSX)

    action_rows=[r for r in rows if r['comparison'] != 'Identical']
    safe=lambda s:str(s).replace('|','\\|').replace('\n',' ')
    report = [
      '# Complete macubuntu / Gate file and folder map', '',
      'This is a point-in-time, read-only physical inventory of `/home/user/macubuntu` and `/home/user/celina-gate47`. The workbook and CSVs contain the **complete path-by-path list**, including nested files and hidden/ignored project files. It is a file mapping, not an exhaustive line-by-line semantic review or approval to merge.', '',
      '## Project counts (excluding Git metadata)', '',
      f"| Item | Main | Gate |\n|---|---:|---:|\n| Folders, including nested; excluding checkout root | {len(md)} | {len(gd)} |\n| Regular project files | {main_types['regular file']} | {gate_types['regular file']} |\n| Symlink/special project entries | {len(ma)-main_types['regular file']} | {len(ga)-gate_types['regular file']} |\n| Ignored, untracked project files included in counts | {len(before['main']['ignored'])} | {len(before['gate']['ignored'])} |", '',
      f"Across both worktrees there are **{len(rows)} distinct relative project file paths**: {status_count['Identical']} identical; {status_count['Content differs']+status_count['Type differs']} content/type differences; {status_count['Mode differs only']} mode-only differences; {status_count['Main only']} main-only; {status_count['Gate only']} Gate-only. Identical and mode-only are based on current bytes/types/modes, not the Git commit trees.", '',
      f"The main checkout also contains a shared `.git` directory with **{meta_types['folder']} nested folders and {meta_types['regular file']} regular files**, excluding the `.git` root itself. Gate has one `.git` pointer file to that shared metadata. These are listed in the separate Git metadata sheet/CSV and are **not project files to merge**. The Git metadata can change as Git operates.", '',
      '## How to use the complete list', '',
      '- **File map**: every union path, current source and intended main destination, comparison, recommended action, actual Git state/mode, hashes and relevant cautions. Filter by subsystem or comparison.',
      '- **Folder map**: every union folder with recursive file/folder counts. Root folders are excluded from folder totals.',
      '- **Subsystem totals**: an index of counts by component.',
      '- **Changed Python symbols**: functions/classes within changed or one-sided Python files, with source lines and proposed destination. An AST comparison is a navigation aid, not a semantic review; containing classes/functions can appear alongside nested changes.',
      '- **Changed file hunks**: line ranges and context for each textual difference, useful for locating non-Python or module-level changes.',
      '- **Git metadata**: list of internals and the Gate pointer; never copy them as merge inputs.',
      '- A Gate-only item is a *candidate addition*, not a promise it is safe or needed. Same-name/hash candidates are leads only, not confirmed substitutions.',
      '- Main-only and ignored files are preserved. Do not infer that ignored audit evidence or the native `.so` is disposable. Gate `apps/` was deliberately removed after matching main; its Git deletions must never be propagated to main.',
      '- Main `config.py` fallback is the chosen baseline; its protected manifest hash must match. Main `ARCHITECTURE.md` has preserved uncommitted edits. Existing Gate WIP, disablement guards and tests need review; security approval is incomplete.',
      '- No projects were edited, merged, committed or deleted by this inventory. Existing prior test results do not establish current production readiness.', '',
      '## Non-identical and one-sided paths (complete action index)', '',
      '| Category | Relative path / target under main | Planned handling |', '|---|---|---|']
    for r in action_rows:
        report.append('| '+safe(r['comparison'])+' | `'+safe(r['relative path'])+'` | '+safe(r['suggested action'])+' |')
    report += ['', '## Files', '',
        '- `macubuntu-complete-integration-inventory.xlsx` — full workbook.',
        '- `macubuntu-complete-file-merge-map.csv` — all project paths.',
        '- `macubuntu-complete-folder-map.csv` — all project folders.',
        '- `macubuntu-git-metadata-inventory.csv` — Git-internal path inventory (no contents).',
        '- `macubuntu-changed-python-symbol-map.csv` — changed or one-sided Python functions/classes and source lines.',
        '- `macubuntu-changed-file-hunks.csv` — textual difference line ranges.',
        '- `create_macubuntu_merge_inventory.py` — reproducible read-only scanner.', '',
        'Each row maps by relative path. A more detailed semantic review is required before deciding whether different implementations replace, merge, remain side by side, or are not suitable for release.']
    SUMMARY.write_text('\n'.join(report)+'\n', encoding='utf-8')
    print('main files',len(ma),'folders',len(md),'ignored',len(before['main']['ignored']))
    print('gate files',len(ga),'folders',len(gd),'ignored',len(before['gate']['ignored']))
    print('union file categories',dict(status_count),'total',len(rows))
    print('git metadata',dict(meta_types),'gate .git pointer 1')
    print('gate-only matching main ignore rules',len(ignored_if_added))
    print('changed Python symbols',len(symbol_rows),'diff hunks',len(hunk_rows))
    print('symbol parse failures',sum(r['comparison']=='Parse failed' for r in symbol_rows))
    for p in (XLSX,CSV_PATH,DIR_CSV,GIT_CSV,SYMBOL_CSV,HUNK_CSV,SUMMARY): print(p, 'bytes',p.stat().st_size,'sha256',digest(p))

if __name__ == '__main__': main()

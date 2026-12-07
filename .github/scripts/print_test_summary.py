# Prints one line per skip reason followed by the overall surefire totals.
# JUnit assumption skips are resolved to the assume*()/abort call site (and the source comment right
# above it) from the surefire stack trace; reason-less @Disabled skips are resolved to the annotation
# line in the test source. Notes on environment-dependent skips are printed after the reasons.
# Usage: print_test_summary.py [reports-root] [source-root]
import collections, glob, os, re, sys, xml.etree.ElementTree as ET
sys.stdout.reconfigure(errors="replace")
root = sys.argv[1] if len(sys.argv) > 1 else '.'
src = sys.argv[2] if len(sys.argv) > 2 else root
FRAME = re.compile(r'at (io\.netty\.[\w.$]+)\.[\w$<>]+\((\w+\.java):(\d+)\)')
DISABLED = re.compile(r'^(?:public |protected )?(?:\w+ )*void ([\w.$]+)\.(\w+)\(.*is @Disabled$', re.S)
index = collections.defaultdict(list)
for p in glob.glob(os.path.join(src, '**', 'src', '*', 'java', '**', '*.java'), recursive=True):
    index[os.path.basename(p)].append(p)
cache = {}


def source(cls, fname):
    pkg = cls.split('$')[0].rsplit('.', 1)[0].replace('.', '/')
    cands = [p for p in index.get(fname, []) if p.replace(os.sep, '/').endswith(pkg + '/' + fname)] or index.get(fname, [])
    if not cands:
        return None
    if cands[0] not in cache:
        with open(cands[0], encoding='utf-8', errors='replace') as fh:
            cache[cands[0]] = fh.read().splitlines()
    return cache[cands[0]]


def comment_above(lines, i):
    out = []
    j = i - 1
    while j >= 0 and len(out) < 3:
        s = lines[j].strip()
        if s.startswith('//') or s.startswith('*') or s.startswith('/*'):
            out.insert(0, s.lstrip('/* ').rstrip('*/ '))
            j -= 1
        else:
            break
    return ' '.join(x for x in out if x)


def call_site(trace):
    for m in FRAME.finditer(trace or ''):
        cls, fname, line = m.group(1), m.group(2), int(m.group(3))
        lines = source(cls, fname)
        if lines is None:
            return '%s:%d' % (fname, line)
        stmt, i = '', line - 1
        while i < len(lines) and i < line + 5:
            stmt += ' ' + lines[i].strip(); i += 1
            if ';' in stmt or stmt.count('(') <= stmt.count(')') and stmt.count('(') > 0:
                break
        stmt = re.sub(r'\s+', ' ', stmt).strip().rstrip(';')
        note = comment_above(lines, line - 1)
        return '%s:%d %s%s' % (fname, line, stmt[:140], (' // ' + note[:200]) if note else '')
    return None


def disabled_site(msg):
    m = DISABLED.match(msg)
    if not m:
        return None
    cls, method = m.group(1), m.group(2)
    fname = cls.split('$')[0].rsplit('.', 1)[-1] + '.java'
    lines = source(cls, fname) or []
    for i, l in enumerate(lines):
        if re.search(r'\bvoid %s\(' % re.escape(method), l):
            for j in range(i - 1, max(i - 8, -1), -1):
                if '@Disabled' in lines[j]:
                    ann = lines[j].strip()
                    note = comment_above(lines, j)
                    text = ann + ((' // ' + note) if note else '')
                    if text.strip() == '@Disabled':
                        text = '@Disabled (upstream annotation carries no reason string)'
                    return '%s.%s disabled in upstream source %s:%d: %s' % (
                        fname[:-5], method, fname, j + 1, text[:200])
    return '%s.%s is @Disabled in upstream source' % (cls.rsplit('.', 1)[-1], method)


t = f = e = s = 0
skipped = collections.defaultdict(collections.Counter)
for p in glob.glob(os.path.join(root, '**', 'target', 'surefire-reports', 'TEST-*.xml'), recursive=True):
    r = ET.parse(p).getroot()
    t += int(r.get('tests', 0)); f += int(r.get('failures', 0))
    e += int(r.get('errors', 0)); s += int(r.get('skipped', 0))
    for tc in r.iter('testcase'):
        sk = tc.find('skipped')
        if sk is None:
            continue
        msg = (sk.get('message') or '').strip()
        reason = msg.splitlines()[0][:160] if msg else 'no reason given by the test'
        dis = disabled_site(msg) if msg.endswith('is @Disabled') else None
        if dis:
            reason = dis
        elif 'TestAbortedException' in (sk.get('type') or '') or not msg:
            site = call_site(sk.text)
            if site:
                reason = '%s [at %s]' % (reason, site)
        skipped[reason][tc.get('classname', '').rsplit('.', 1)[-1]] += 1
for reason, classes in sorted(skipped.items(), key=lambda kv: -sum(kv[1].values())):
    names = ', '.join('%s(%d)' % kv for kv in classes.most_common())
    print('SKIPPED (%d) reason: %s -> %s' % (sum(classes.values()), reason, names[:300] + (' ...' if len(names) > 300 else '')))

# Environment facts the skip reasons above depend on, read from this leg's own build output.
logs = [p for p in ('build-leak.output',) if os.path.exists(p)]
for lp in logs:
    with open(lp, encoding='utf-8', errors='replace') as fh:
        text = fh.read()
    for m in re.finditer(r'(\d+) tests, (\d+) passed, (\d+) skipped, (\d+) failed', text):
        print('NOTE: h2spec (testsuite-http2) reported "%s"; the h2spec plugin counts the cases listed in '
              '<excludeSpecs> of testsuite-http2/pom.xml as ignored, not failed (see its "All test cases passed" line).'
              % m.group(0))
print('TEST SUMMARY: tests run=%d, passed=%d, failures=%d, errors=%d, skipped=%d' % (t, t - f - e - s, f, e, s))

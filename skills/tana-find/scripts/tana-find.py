#!/usr/bin/env python3
"""Find Tana nodes by tag or name through the Tana Local API and print them. GET only."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get('TANA_API_URL', 'http://127.0.0.1:8262')
CONFIG = Path(os.environ.get('TANA_CLAUDE_CONFIG', Path.home() / '.claude.json'))
SERVER = 'tana-outliner-local'
APP = 'Tana Outliner'
LIMIT = 1000  # API maximum; search has no offset or sort
DEPTH = 10    # API maximum


def auth_header():
    token = os.environ.get('TANA_API_TOKEN')
    if token:
        return f'Bearer {token}'
    try:
        return json.loads(CONFIG.read_text())['mcpServers'][SERVER]['headers']['Authorization']
    except (OSError, KeyError, ValueError):
        sys.exit(f'No Tana token: set TANA_API_TOKEN, or add the {SERVER} server to {CONFIG}.')


def healthy():
    try:
        with urllib.request.urlopen(f'{BASE}/health', timeout=3) as response:
            return json.load(response).get('nodeSpaceReady') is True
    except (OSError, ValueError):
        return False


def ensure_running():
    if healthy():
        return
    if subprocess.run(['open', '-g', '-a', APP]).returncode:
        sys.exit(f'Could not open "{APP}". Is it installed on this machine?')
    print(f'NOTE: opened {APP} in the background and left it running.')
    for _ in range(30):
        time.sleep(2)
        if healthy():
            return
    sys.exit(f'Tana Local API not ready at {BASE}. Check that it is enabled in Tana settings.')


def get(path, params=None):
    url = BASE + path + ('?' + urllib.parse.urlencode(params) if params else '')
    request = urllib.request.Request(url, headers={'Authorization': auth_header()})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            sys.exit(f'Tana rejected the token (HTTP {error.code}).')
        sys.exit(f'Tana API error: HTTP {error.code} on {path}')
    except OSError as error:
        sys.exit(f'Tana API unreachable: {error}')


def as_list(payload, key):
    return payload if isinstance(payload, list) else payload.get(key, [])


def fold(text):
    """Compare text ignoring case, curly quotes and unusual spaces."""
    text = unicodedata.normalize('NFKC', text).translate(str.maketrans('‘’“”', '\'\'""'))
    return ' '.join(text.split()).casefold()


def slug(tag):
    return re.sub(r'[\s_-]+', '', fold(tag.lstrip('#')))


def tag_ids(name):
    found, names = [], set()
    for workspace in as_list(get('/workspaces'), 'workspaces'):
        tags = as_list(get(f"/workspaces/{workspace['id']}/tags", {'limit': LIMIT}), 'tags')
        names.update(tag.get('name', '') for tag in tags)
        found += [tag['id'] for tag in tags if slug(tag.get('name', '')) == slug(name)]
    if not found:
        words = set(re.findall(r'\w+', fold(name)))
        near = sorted(n for n in names if words & set(re.findall(r'\w+', fold(n))))
        hint = f' Similar tags: {", ".join(near)}.' if near else ' Try --name.'
        sys.exit(f'No tag named "{name}" in any workspace.{hint}')
    return found


def search(conditions, days=None):
    if days:
        conditions = conditions + [('created][last', days)]
    params = {f'query[and][{i}][{key}]': value for i, (key, value) in enumerate(conditions)}
    params['limit'] = LIMIT
    nodes = as_list(get('/nodes/search', params), 'nodes')
    if len(nodes) >= LIMIT:
        print(f'WARNING: hit the {LIMIT}-result cap; matches may be missing. Narrow with --days.')
    return [node for node in nodes if not node.get('inTrash')]


def text_query(name):
    """The API compares raw characters, so fall back to the longest word without punctuation."""
    if not re.search(r'[\'"‘’“”]', name):
        return [name]
    words = re.findall(r'\w+', name)
    return [name, max(words, key=len)] if words else [name]


def matches(args):
    """Return (nodes newest first, whether they are only loose matches)."""
    tags = [[('hasType', tag)] for tag in tag_ids(args.tag)] if args.tag else [[]]
    found = {}
    for text in text_query(args.name) if args.name else [None]:
        for tag in tags:
            query = tag + ([('textContains', text)] if text else [])
            found.update((node['id'], node) for node in search(query, args.days))
    nodes = sorted(found.values(), key=lambda node: node.get('created', ''), reverse=True)
    if not args.name:
        return nodes, False
    exact = [node for node in nodes if fold(args.name) in fold(node.get('name', ''))]
    return (exact, False) if exact else (nodes, True)


def show(node_id):
    node = get(f'/nodes/{urllib.parse.quote(node_id, safe="")}', {'maxDepth': DEPTH})
    print(node.get('markdown', '').rstrip())
    if node.get('hasAttachments') or 'hasAttachments' not in node:
        print('NOTE: this node may have attachments (for example a voice memo).')
    print(f'NOTE: children are fetched to depth {DEPTH}; deeper ones are not shown.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag', help='exact tag name, with or without #')
    parser.add_argument('--name', help='case-insensitive substring of the node name')
    parser.add_argument('--id', help='show this node ID')
    parser.add_argument('--days', type=int, help='only nodes created in the last N days')
    parser.add_argument('--list', action='store_true', help='list matches instead of showing the newest')
    args = parser.parse_args()
    if not (args.tag or args.name or args.id):
        parser.error('give --tag, --name or --id')
    ensure_running()
    if args.id:
        return show(args.id)
    nodes, loose = matches(args)
    if not nodes:
        sys.exit('No matching node.')
    kind = 'loose match(es), none containing the exact text' if loose else 'match(es)'
    print(f'{len(nodes)} {kind}, newest first:')
    for node in nodes[:20 if args.list or loose else 3]:
        where = ' / '.join(node.get('breadcrumb', []))
        print(f"{node.get('created')}  {node['id']}  {node.get('name')!r}  [{where}]")
    if not (args.list or loose):
        print()
        show(nodes[0]['id'])


if __name__ == '__main__':
    main()

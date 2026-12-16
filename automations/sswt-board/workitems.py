"""Worktree ownership and Reap policy shared by grouped and ungrouped views."""
import stages as S

FIELDS = ('id', 'workspace_id', 'name', 'branch', 'repo', 'project', 'host', 'host_id', 'local',
          'path', 'root', 'pr', 'git', 'url', 'complete', 'stale', 'last_activity', 'agent_worktree', 'preview_url', 'previews')


def decorate(cards):
    """Build worktree action records, count every sibling tab and choose one card per tree."""
    items = {}
    for c in cards:
        targets = c.get('targets') or ([c] if c.get('kind') == 'worktree' else [])
        for t in targets:
            kind = t.get('worktree_kind', t.get('kind'))
            if kind not in ('sswt', 'git_worktree'):
                continue
            wid = t.get('worktree_id') or t['id']
            if wid not in items:
                items[wid] = {k: t.get(k) for k in FIELDS}
                items[wid].update(id=wid, kind='worktree', worktree_kind=kind, worktree_id=wid,
                                  terminals=list(t.get('ws_terminals', t.get('terminals')) or []))
            item = items[wid]
            # A linked terminal may live in a root or no-repo workspace. It still blocks its target.
            terms = {t['id']: t for t in item['terminals']}
            terms.update({t['id']: t for t in c.get('terminals') or []})
            item['terminals'] = list(terms.values())
    for c in sorted(cards, key=lambda c: c.get('last_activity') or 0, reverse=True):  # a worktree lists the previews of its sessions, newest session first
        item = items.get(c.get('worktree_id'))
        if item and c.get('previews') and c.get('role') == 'worker':
            seen = {p['url']: p for p in item.get('previews') or []}
            for p in c['previews']:
                if p['url'] in seen:
                    seen[p['url']]['context'] = seen[p['url']].get('context') or p.get('context') or ''
                else:
                    seen[p['url']] = dict(p)
            item['previews'] = list(seen.values())
            item['preview_url'] = item['previews'][0]['url']
    for item in items.values():
        item['ws_terminals'] = item['terminals']
        item['column'] = S.classify(item)
        item['needs_jake'] = S.needs_jake(item)
        item['actions'] = S.actions_for(item)
    for c in cards:
        wid = c.get('worktree_id')
        item = items.get(wid)
        c['reap_rep'] = False
        if item:
            c['ws_terminals'] = item['terminals']
    for wid, item in items.items():
        candidates = [c for c in cards if c.get('worktree_id') == wid
                      and (c.get('kind') == 'worktree' or c.get('role') == 'worker')]
        if candidates:
            pick = min(candidates, key=lambda c: (c.get('kind') != 'worktree', c['id']))
            pick['reap_rep'] = True
            item['representative'] = pick['id']
    return list(items.values())

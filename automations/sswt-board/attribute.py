"""Pure session-to-work-item attribution. The first usable source wins."""


def resolve(session, catalog):
    targets = [t for t in catalog if t.get("kind") == "sswt" and t.get("workspace_id") == session.get("workspace_id")]
    if targets:
        return targets[:1], {"source": "workspace", "confidence": "certain", "evidence": ["Terminal belongs to this worktree workspace"]}
    return [], {"source": "none", "confidence": None, "evidence": []}

"""Invariant shared by all writers of the group hierarchy."""


def has_group_cycle(parents):
    checked = set()
    for child in parents:
        current = child
        path = set()
        while current in parents and current not in checked:
            if current in path:
                return True
            path.add(current)
            current = parents[current]
        checked.update(path)
    return False

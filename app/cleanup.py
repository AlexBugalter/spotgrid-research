"""Carefully scoped local data cleanup operations."""
from pathlib import Path


def clear_logs(directory):
    """Truncate top-level regular .log files only; never recurse or follow links."""
    root=Path(directory)
    if not root.exists():
        return {'cleared':0,'skipped':0}
    cleared=skipped=0
    for path in root.glob('*.log'):
        if path.is_symlink() or not path.is_file():
            skipped+=1
            continue
        try:
            with path.open('wb'):
                pass
            cleared+=1
        except OSError:
            skipped+=1
    return {'cleared':cleared,'skipped':skipped}

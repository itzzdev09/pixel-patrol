"""Memory available to this process, including limits set on its cgroup.

``psutil.virtual_memory()`` reports the whole machine. Batch schedulers such as Slurm,
and container runtimes, limit a job through its cgroup instead.
"""
from pathlib import Path
from typing import Iterator, NamedTuple, Optional, Tuple

import psutil

_CGROUP_ROOT = Path("/sys/fs/cgroup")
_PROC_SELF_CGROUP = Path("/proc/self/cgroup")


class MemoryInfo(NamedTuple):
    """Memory in bytes."""
    total:     int
    available: int


def _read_int(path: Path) -> Optional[int]:
    """Integer content of a cgroup file; None if it is missing or holds "max"."""
    try:
        return int(path.read_text())
    except (OSError, ValueError):
        return None


def _reclaimable_bytes(cgroup_dir: Path, key: str) -> int:
    """Inactive page cache, which counts as cgroup usage but is freed under pressure."""
    try:
        for line in (cgroup_dir / "memory.stat").read_text().splitlines():
            name, _, value = line.partition(" ")
            if name == key:
                return int(value)
    except (OSError, ValueError):
        pass
    return 0


def _cgroup_memory() -> Iterator[Tuple[int, int]]:
    """Yield (limit, available) for each memory limit on this process's cgroup and its parents."""
    try:
        lines = _PROC_SELF_CGROUP.read_text().splitlines()
    except OSError:
        return
    for line in lines:
        _, _, rest = line.partition(":")
        controllers, _, path = rest.partition(":")
        if controllers == "":  # cgroup v2
            root = _CGROUP_ROOT
            limit_file, usage_file, cache_key = "memory.max", "memory.current", "inactive_file"
        elif "memory" in controllers.split(","):  # cgroup v1
            root = _CGROUP_ROOT / "memory"
            limit_file, usage_file, cache_key = (
                "memory.limit_in_bytes", "memory.usage_in_bytes", "total_inactive_file")
        else:
            continue
        # Any level can hold the limit: Slurm sets it on the job or step, above the task.
        cgroup_dir = root / path.lstrip("/")
        for level in (cgroup_dir, *cgroup_dir.parents):
            limit = _read_int(level / limit_file)
            usage = _read_int(level / usage_file)
            if limit is not None and usage is not None:
                used = max(0, usage - _reclaimable_bytes(level, cache_key))
                yield limit, max(0, limit - used)
            if level == root:
                break


def memory_info() -> MemoryInfo:
    """Total and available memory for this process: the machine's, or less if a cgroup limits it."""
    vm = psutil.virtual_memory()
    total, available = vm.total, vm.available
    for limit, limit_available in _cgroup_memory():
        total = min(total, limit)
        available = min(available, limit_available)
    return MemoryInfo(total=total, available=available)

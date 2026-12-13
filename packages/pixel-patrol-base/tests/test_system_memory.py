from types import SimpleNamespace

import pytest

from pixel_patrol_base.core import system_memory

GB = 1024**3


@pytest.fixture
def fake_system(tmp_path, monkeypatch):
    """A 1.5 TB machine; returns a function that writes the cgroup files."""
    monkeypatch.setattr(system_memory, "_CGROUP_ROOT", tmp_path / "cgroup")
    monkeypatch.setattr(system_memory, "_PROC_SELF_CGROUP", tmp_path / "self_cgroup")
    monkeypatch.setattr(system_memory.psutil, "virtual_memory",
                        lambda: SimpleNamespace(total=1500 * GB, available=1400 * GB))

    def write(self_cgroup, files):
        (tmp_path / "self_cgroup").write_text(self_cgroup)
        for name, content in files.items():
            path = tmp_path / "cgroup" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{content}\n")

    return write


def test_without_cgroups_uses_the_machine(fake_system):
    assert system_memory.memory_info() == (1500 * GB, 1400 * GB)


def test_cgroup_v2_limit_on_a_parent(fake_system):
    job = "system.slice/slurmstepd.scope/job_1"
    fake_system(f"0::/{job}/step_0/user/task_0\n", {
        f"{job}/memory.max": 64 * GB,
        f"{job}/memory.current": 10 * GB,
        f"{job}/memory.stat": f"anon {6 * GB}\ninactive_file {4 * GB}",
        f"{job}/step_0/user/task_0/memory.max": "max",
        f"{job}/step_0/user/task_0/memory.current": GB,
    })
    assert system_memory.memory_info() == (64 * GB, 58 * GB)


def test_cgroup_v1_limit(fake_system):
    job = "memory/slurm/uid_1000/job_1"
    fake_system("5:cpu,cpuacct:/slurm\n4:memory:/slurm/uid_1000/job_1/step_0\n", {
        # v1 reports "no limit" as a huge number
        "memory/memory.limit_in_bytes": 9223372036854771712,
        "memory/memory.usage_in_bytes": 100 * GB,
        f"{job}/memory.limit_in_bytes": 64 * GB,
        f"{job}/memory.usage_in_bytes": 4 * GB,
        f"{job}/memory.stat": f"total_inactive_file {GB}",
    })
    assert system_memory.memory_info() == (64 * GB, 61 * GB)


def test_tightest_limit_wins(fake_system):
    fake_system("0::/job/step\n", {
        "job/memory.max": 64 * GB,
        "job/memory.current": 60 * GB,
        "job/step/memory.max": 32 * GB,
        "job/step/memory.current": 2 * GB,
    })
    assert system_memory.memory_info() == (32 * GB, 4 * GB)

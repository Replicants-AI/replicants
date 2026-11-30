import asyncio
import base64
import json
import os
import sys

import pytest

from replicants.desktop.archive import ReplicantArchive
from replicants.desktop.genome import conceive
from replicants.desktop.room_computer import LinuxComputerProcess, RoomComputer, MEMORY_BYTES
from replicants.desktop.room_computer_worker import respond
from replicants.desktop.room_disk import DISK_BYTES, DiskError, file_path


def encoded(value):
    return base64.b64encode(value.encode()).decode('ascii')


class Worker:
    def __init__(self):
        self.closed = 0
        self.entered = asyncio.Event()

    async def request(self, request):
        self.entered.set()
        if request['op'] == 'wait':
            await asyncio.Event().wait()
        return respond(request)

    async def close(self):
        self.closed += 1


@pytest.mark.parametrize('path', [
    '..', '../sample', 'project/../sample', '/sample', 'C:/sample', 'C:sample',
    '//machine/share/sample', '\\machine\\share\\sample', '\\?\\C:\\sample',
    'project/NUL.txt', 'LPT².txt', 'trailing.', 'dir//note', 'dir\\note',
])
def test_room_disk_rejects_nonportable_paths(path):
    with pytest.raises(DiskError, match='invalid_room_path'):
        file_path(path)
    assert respond({'op': 'read', 'path': path})['error'] == 'invalid_room_path'


async def test_processing_disk_writes_stay_bounded_and_portable(tmp_path):
    path = tmp_path / 'first.replicant'
    being = ReplicantArchive.create(conceive(), path, tmp_path / 'first-data')
    try:
        computer = RoomComputer(being.life / 'room-computer.json', Worker())
        note = {'op': 'write', 'path': 'project/notes.txt', 'bytes': encoded('A place to begin.')}
        assert await computer.request(note) == {'ok': True}
        assert (await computer.request({**note, 'path': 'project'}))['error'] == 'room_path_conflict'
        assert (await computer.request({**note, 'path': 'PROJECT/NOTES.TXT'}))['error'] == 'invalid_room_disk'
        big = {'op': 'write', 'path': 'big', 'bytes': encoded('x' * DISK_BYTES)}
        assert (await computer.request(big))['error'] == 'room_disk_size_limit'
        assert (await computer.request({'op': 'symlink', 'path': 'alias'}))['error'] == 'room_operation_unavailable'
        assert (await computer.request({'op': 'list'}))['paths'] == ['project/notes.txt']
        await computer.stop()
        being.checkpoint()
    finally:
        being.close()
    moved = tmp_path / 'moved.replicant'
    path.rename(moved)
    reopened = ReplicantArchive.open(moved, tmp_path / 'second-data')
    try:
        computer = RoomComputer(reopened.life / 'room-computer.json', Worker())
        assert (await computer.request({'op': 'read', 'path': note['path']}))['bytes'] == note['bytes']
    finally:
        reopened.close()


async def test_suspension_interrupts_the_worker_and_rejects_queued_requests(tmp_path):
    worker = Worker()
    computer = RoomComputer(tmp_path / 'disk.json', worker)
    active = asyncio.create_task(computer.request({'op': 'wait', 'seconds': 60}))
    await worker.entered.wait()
    queued = asyncio.create_task(computer.request({'op': 'write', 'path': 'late', 'bytes': 'AA=='}))
    await asyncio.sleep(0)
    await computer.stop()
    for task in (active, queued):
        assert (await task)['error'] == 'room_computer_interrupted'
    assert worker.closed == 1 and not computer.path.exists()


async def test_wall_time_closes_a_stalled_worker(tmp_path, monkeypatch):
    from replicants.desktop import room_computer

    monkeypatch.setattr(room_computer, 'WALL_SECONDS', .02)
    worker = Worker()
    computer = RoomComputer(tmp_path / 'disk.json', worker)
    assert (await computer.request({'op': 'wait', 'seconds': 60}))['error'] == 'room_computer_wall_time_limit'
    assert worker.closed == 1


async def inspect(container):
    command = await asyncio.create_subprocess_exec('docker', 'inspect', container,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    output, _ = await asyncio.wait_for(command.communicate(), 5)
    return json.loads(output)[0] if command.returncode == 0 else None


def linux_image():
    image = os.environ.get('REPLICANTS_TEST_COMPUTER_IMAGE')
    if not image or os.environ.get('GITHUB_ACTIONS') != 'true' or sys.platform != 'linux':
        pytest.skip('requires the isolated GitHub Actions Linux job')
    return image


async def test_linux_computer_container_enforces_limits_and_has_no_mounts(tmp_path):
    worker = LinuxComputerProcess(linux_image())
    computer = RoomComputer(tmp_path / 'disk.json', worker)
    try:
        assert (await computer.request({'op': 'limits'}))['ok'] is True
        info = await inspect(worker.container)
        config = info['HostConfig']
        assert config['NetworkMode'] == 'none' and config['ReadonlyRootfs']
        assert config['Memory'] == config['MemorySwap'] == MEMORY_BYTES
        assert config['NanoCpus'] == 500_000_000 and config['PidsLimit'] == 16
        assert config['CapDrop'] == ['ALL'] and config['SecurityOpt'] == ['no-new-privileges']
        assert info['Mounts'] == []
    finally:
        await computer.stop()
    assert await inspect(worker.container) is None


async def test_linux_worker_exits_after_supervisor_is_killed(tmp_path):
    fixture = '''
import asyncio, sys
from pathlib import Path
from replicants.desktop.room_computer import LinuxComputerProcess, RoomComputer

async def run():
    worker = LinuxComputerProcess(sys.argv[1])
    print(worker.container, flush=True)
    computer = RoomComputer(Path(sys.argv[2]), worker)
    result = await computer.request({'op': 'limits'})
    if result['ok']:
        print('ready', flush=True)
        await asyncio.Event().wait()

asyncio.run(run())
'''
    owner = await asyncio.create_subprocess_exec(sys.executable, '-c', fixture, linux_image(), str(tmp_path / 'disk.json'),
        stdout=asyncio.subprocess.PIPE)
    name = (await asyncio.wait_for(owner.stdout.readline(), 5)).decode().strip()
    try:
        assert (await asyncio.wait_for(owner.stdout.readline(), 15)).strip() == b'ready'
        assert await inspect(name) is not None
        owner.kill()
        await owner.wait()
        for _ in range(30):
            if await inspect(name) is None:
                break
            await asyncio.sleep(.2)
        assert await inspect(name) is None
    finally:
        if owner.returncode is None:
            owner.kill()
            await owner.wait()
        if name.startswith('replicants-room-') and await inspect(name) is not None:
            cleanup = await asyncio.create_subprocess_exec('docker', 'rm', '-f', name,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await asyncio.wait_for(cleanup.wait(), 5)

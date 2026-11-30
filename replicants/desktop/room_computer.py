"""Host supervisor for a portable, offline Room computer."""
from __future__ import annotations

import asyncio
import json
import os
import re
import uuid

from replicants.desktop.protocol import private_write
from replicants.desktop.room import ReaderProcess, RoomError
from replicants.desktop.room_disk import PACKET_BYTES, DiskError, disk_files, file_path


WALL_SECONDS = 10
MEMORY_BYTES = 256 * 1024 * 1024
CPU_SECONDS = 12


class LinuxComputerProcess(ReaderProcess):
    def __init__(self, image):
        self.container = 'replicants-room-' + uuid.uuid4().hex
        super().__init__([
            'docker', 'run', '--rm', '-i', '--init', '--name', self.container, '--pull', 'never',
            '--network', 'none', '--read-only', '--user', '65532:65532', '--cap-drop', 'ALL',
            '--security-opt', 'no-new-privileges', '--pids-limit', '16', '--cpus', '0.5',
            '--memory', str(MEMORY_BYTES), '--memory-swap', str(MEMORY_BYTES), image,
        ], startup_timeout=WALL_SECONDS, request_timeout=WALL_SECONDS, accept_failure=True)

    async def close(self):
        had_process = self.process is not None
        try:
            await super().close()
        finally:
            if had_process:
                cleanup = await asyncio.create_subprocess_exec('docker', 'rm', '-f', self.container,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                try:
                    await asyncio.wait_for(cleanup.wait(), 5)
                except TimeoutError:
                    cleanup.kill()
                    await cleanup.wait()


def computer_transport():
    if os.name == 'nt':
        from replicants.desktop.room_sandbox import packaged_reader
        return packaged_reader(computer=True)
    image = os.environ.get('REPLICANTS_ROOM_COMPUTER_IMAGE', '')
    if image and re.fullmatch(r'[a-z0-9][a-z0-9._:/@-]{0,240}', image):
        return LinuxComputerProcess(image)
    return None


class RoomComputer:
    def __init__(self, path, transport):
        self.path, self.transport = path, transport
        self.lock = asyncio.Lock()
        self.running = None
        self.generation = 0
        self.disk = {}
        self.error = ''
        if path.is_file():
            try:
                if path.stat().st_size > PACKET_BYTES:
                    raise DiskError('room_disk_size_limit')
                state = json.loads(path.read_text(encoding='utf-8'))
                if state['version'] != 1:
                    raise DiskError('invalid_room_disk')
                self.disk = disk_files(state['files'])
            except (ValueError, TypeError, OSError, KeyError):
                self.error = 'invalid_room_disk'

    async def request(self, command):
        if self.error or self.transport is None:
            return {'ok': False, 'error': self.error or 'room_computer_unavailable'}
        generation = self.generation
        async with self.lock:
            if generation != self.generation:
                return {'ok': False, 'error': 'room_computer_interrupted'}
            op = command.get('op')
            try:
                files = self.disk
                if op == 'write':
                    path = file_path(command.get('path'))
                    command = {**command, 'path': path}
                    disk_files({**self.disk, path: command.get('bytes')})
                    files = {key: value for key, value in self.disk.items() if key != path}
                payload = {**command, 'files': files}
                if len(json.dumps(payload).encode('utf-8')) >= PACKET_BYTES:
                    raise DiskError('room_packet_size_limit')
                self.running = asyncio.create_task(self.transport.request(payload))
                result = await asyncio.wait_for(self.running, WALL_SECONDS)
                if generation != self.generation:
                    return {'ok': False, 'error': 'room_computer_interrupted'}
                if result.get('ok') and op == 'write':
                    updated = disk_files(result['files'])
                    private_write(self.path, {'version': 1, 'files': updated})
                    self.disk = updated
                    return {'ok': True}
                return result
            except asyncio.CancelledError:
                if generation != self.generation:
                    return {'ok': False, 'error': 'room_computer_interrupted'}
                raise
            except TimeoutError:
                await self.transport.close()
                return {'ok': False, 'error': 'room_computer_wall_time_limit'}
            except DiskError as exc:
                return {'ok': False, 'error': str(exc)}
            except (KeyError, OSError, RoomError, TypeError):
                return {'ok': False, 'error': 'room_computer_worker_failed'}
            finally:
                self.running = None

    async def stop(self):
        self.generation += 1
        if self.running is not None:
            self.running.cancel()
        async with self.lock:
            if self.transport is not None:
                await self.transport.close()

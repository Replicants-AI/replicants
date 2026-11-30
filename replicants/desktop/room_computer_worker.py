"""Offline Room computer worker with a data-only request protocol."""
from __future__ import annotations

import json
import os
from queue import Queue
import sys
import threading
import time

from replicants.desktop.room_disk import DISK_BYTES, DISK_FILES, PACKET_BYTES, DiskError, disk_files, file_path


def respond(request):
    try:
        op = request['op']
        files = disk_files(request.get('files', {}))
        if op == 'list':
            prefix = request.get('path', '')
            prefix = file_path(prefix) + '/' if prefix else ''
            return {'ok': True, 'paths': sorted(path for path in files if path.startswith(prefix))}
        if op == 'read':
            path = file_path(request['path'])
            if path not in files:
                return {'ok': False, 'error': 'room_file_missing'}
            return {'ok': True, 'bytes': files[path]}
        if op == 'write':
            path = file_path(request['path'])
            content = request['bytes']
            revised = disk_files({**files, path: content})
            return {'ok': True, 'files': revised}
        if op == 'limits':
            return {'ok': True, 'pid': os.getpid(), 'disk_bytes': DISK_BYTES, 'disk_files': DISK_FILES}
        if op == 'wait':
            seconds = request['seconds']
            if type(seconds) is not int or not 0 <= seconds <= 60:
                raise DiskError('invalid_room_wait')
            time.sleep(seconds)
            return {'ok': True}
        return {'ok': False, 'error': 'room_operation_unavailable'}
    except DiskError as exc:
        return {'ok': False, 'error': str(exc)}
    except (KeyError, TypeError, ValueError):
        return {'ok': False, 'error': 'invalid_room_request'}


def main():
    # Finishing stdin terminates the worker even while a request is active.
    # A graceful caller keeps that pipe open until it has received its receipts.
    pending = Queue(maxsize=1)

    def receive():
        while line := sys.stdin.buffer.readline(PACKET_BYTES + 1):
            if len(line) > PACKET_BYTES or not line.endswith(b'\n'):
                break
            pending.put(line)
        os._exit(0)

    threading.Thread(target=receive, daemon=True).start()
    while True:
        try:
            request = json.loads(pending.get())
            reply = respond(request) if isinstance(request, dict) else {'ok': False, 'error': 'invalid_room_request'}
        except (ValueError, RecursionError):
            reply = {'ok': False, 'error': 'invalid_room_request'}
        print(json.dumps(reply), flush=True)


if __name__ == '__main__':
    main()

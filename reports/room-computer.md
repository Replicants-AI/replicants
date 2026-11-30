# The Room computer

The Room computer starts an offline worker on demand. The being's writable disk is a file table inside its portable `.replicant` archive. The host supervisor sends bounded JSON messages over pipes and checkpoints accepted disk changes with the rest of the life. The first interface supports reading, writing and listing files.

## Guarantees

- The disk stores at most 128 files and one million bytes of file content. Each accepted write is a validated replacement. The archive carries the data when a being reopens or moves machines.
- The file table uses portable relative names. Path traversal, absolute paths, UNC and device names, alternate data streams, and case collisions produce failures. The file table represents regular files and their relative names. Directory paths come from file prefixes.
- On Windows the AppContainer receives its own profile, the packaged worker and three I/O handles. The job caps the worker at one process, 256 MiB and twelve seconds of process CPU time. The process enters the job during creation and the kernel closes the job when its launcher exits.
- The Linux worker runs as an unprivileged UID in a read-only container with no bind mounts or Docker socket, no network, dropped capabilities and a process limit of sixteen. Its cgroup limits are half a CPU and 256 MiB of memory with the same memory-plus-swap allowance.
- The supervisor gives each request ten wall seconds. Sleep, quit and disconnect cancel active operations before a new disk state can be committed. The Windows launcher watches its parent, and the Linux worker watches the input pipe for EOF.
- Public reads follow the existing Room broker. The computer worker receives values through its pipes. Its own interfaces provide file-table operations and process lifecycle control.

## Assumptions

- The Windows sandbox relies on the installed AppContainer and job-object implementation and on the platform ACLs for system bundles. The sandbox has its private AppContainer profile and the operating system provides runtime files.
- The Linux sandbox relies on the local Docker engine, its default seccomp policy, its namespaces and active cgroup enforcement. The operator builds the supplied image from the reviewed source. The engine provides its usual container identity files and closes the input stream when the attached parent disconnects.
- The supervisor, installed worker code, model runtime and existing Room broker belong to the trusted app. The shipped worker processes only its documented protocol. Any future executable runtime needs to preserve the same absence of host file and network capabilities.
- The life archive preserves committed writes. A write whose worker has yet to return can be interrupted. Recovery uses the archive's existing last-good checkpoints.

On a Linux validation runner, build the worker with `docker build -f scripts/room/computer.Dockerfile -t replicants-room-computer .` and select that reviewed image with `REPLICANTS_ROOM_COMPUTER_IMAGE`.

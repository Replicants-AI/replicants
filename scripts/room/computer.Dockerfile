FROM mcr.microsoft.com/playwright/python:v1.56.0-noble@sha256:a7f6cf3ae520c9d670ad956572c13747ed5abdbba5123a01526f873ed1662528
WORKDIR /room
COPY replicants/desktop/room_disk.py replicants/desktop/room_computer_worker.py /room/replicants/desktop/
USER 65532:65532
ENTRYPOINT ["python", "-B", "-m", "replicants.desktop.room_computer_worker"]

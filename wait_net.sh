#!/bin/sh
# Wait (up to 2 min) for DNS before a job runs: after the laptop wakes from sleep, timers fire before Wi-Fi is back.
for i in $(seq 1 24); do
  getent hosts discord.com >/dev/null 2>&1 && exit 0
  sleep 5
done
exit 0  # give up waiting; the job's own retries handle the rest

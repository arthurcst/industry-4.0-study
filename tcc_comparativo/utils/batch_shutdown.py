"""Coordena parada do cron e término dos jobs antes do marco batch."""
import subprocess


def finish_batch(marker, lock_path='/tmp/tcc_batch_cron.lock', sentinel='/tmp/tcc_batch_stopped'):
    import fcntl
    subprocess.run(['service', 'cron', 'stop'], check=True, timeout=30)
    with open(lock_path, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(sentinel, 'x'):
            pass
        marker('batch')

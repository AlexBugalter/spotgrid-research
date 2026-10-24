"""One research-service owner per project, including across different ports."""
import os


class ServiceLock:
    def __init__(self,path):
        self.path=path;self.handle=None

    def acquire(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        handle=self.path.open('a+b')
        handle.seek(0,2)
        if handle.tell()==0:handle.write(b'0');handle.flush()
        handle.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            raise ValueError('Spot Grid service already owns this project. Use the existing service/port; do not start another research owner.') from exc
        self.handle=handle
        return self

    def close(self):
        if self.handle:
            self.handle.close();self.handle=None

    def __enter__(self):return self.acquire()
    def __exit__(self,*args):self.close()

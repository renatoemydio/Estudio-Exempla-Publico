"""GPU exclusion for cooperating Estudio instances in one Windows session.
The named Windows mutex is the sole authority; JSON is observability only.
"""
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone, timedelta
import json
import msvcrt
import os
from pathlib import Path
import tempfile
import threading
import uuid
from ambiente_execucao import MUTEX_GPU, METADATA_GPU

MUTEX_NAME = MUTEX_GPU
WAIT_OBJECT_0 = 0x00000000
WAIT_ABANDONED = 0x00000080
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF
WAIT_NAMES = {WAIT_OBJECT_0:"WAIT_OBJECT_0", WAIT_ABANDONED:"WAIT_ABANDONED",
              WAIT_TIMEOUT:"WAIT_TIMEOUT", WAIT_FAILED:"WAIT_FAILED"}
METADATA_PATH = METADATA_GPU
K = ctypes.WinDLL("kernel32", use_last_error=True)
K.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
K.CreateMutexW.restype = wintypes.HANDLE
K.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
K.WaitForSingleObject.restype = wintypes.DWORD
K.ReleaseMutex.argtypes = [wintypes.HANDLE]
K.ReleaseMutex.restype = wintypes.BOOL
K.CloseHandle.argtypes = [wintypes.HANDLE]
K.CloseHandle.restype = wintypes.BOOL
K.CreateFileW.argtypes = [wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,
                         ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
K.CreateFileW.restype = wintypes.HANDLE
INVALID_HANDLE = ctypes.c_void_p(-1).value

def stamp():
    return datetime.now(timezone(timedelta(hours=-3))).isoformat(timespec="microseconds")

def _read_metadata():
    # Share deletion too: an observer never prevents the owner's atomic replace.
    handle = K.CreateFileW(str(METADATA_PATH),0x80000000,7,None,3,0x80,None)
    if handle == INVALID_HANDLE:
        error = ctypes.get_last_error()
        if error in (2,3): return None,None,False
        return None,"Win32 error "+str(error),True
    try:
        descriptor = msvcrt.open_osfhandle(handle,os.O_RDONLY|os.O_BINARY)
    except BaseException:
        K.CloseHandle(handle)
        raise
    try:
        with os.fdopen(descriptor,"rb") as source:
            value = json.loads(source.read().decode("utf-8-sig"))
        if not isinstance(value,dict): return None,"Metadata must be an object",True
        return value,None,True
    except (ValueError,OSError) as error:
        return None,str(error),True

def _valid_metadata(value):
    if not isinstance(value,dict): return False
    if not isinstance(value.get("pid"),int) or isinstance(value.get("pid"),bool) or value["pid"]<=0:
        return False
    for key in ("instance_id","worker","job_id","desde","data_dir","versao"):
        if not isinstance(value.get(key),str) or not value[key]: return False
    try: uuid.UUID(value["instance_id"])
    except (ValueError,AttributeError): return False
    return True

class MutexBusy(RuntimeError):
    def __init__(self,status):
        self.status = status
        details = {key:status.get(key) for key in ("worker","pid","job_id","desde","instance_id")}
        message = ("GPU ocupada nesta instância do Estúdio Exempla." if status.get("owned_by_this_instance")
                   else "GPU ocupada por outra instância do Estúdio Exempla.")
        super().__init__(message+" "+json.dumps(details,ensure_ascii=False))

class GpuGlobalLock:
    def __init__(self,data_dir,version="0.53",logger=None):
        self.instance_id = str(uuid.uuid4())
        self.data_dir = str(Path(data_dir).resolve())
        self.version = version
        self.logger = logger
        self.events = []
        self.logging_error = None
        self.owned = False
        self.owner_thread = None
        self.metadata = None
        self.last_wait_code = None
        self._guard = threading.RLock()
        self.handle = K.CreateMutexW(None,False,MUTEX_NAME)
        if not self.handle: raise ctypes.WinError(ctypes.get_last_error())
        self._emit("GPU_GLOBAL_HANDLE_CRIADO",instance_id=self.instance_id,pid=os.getpid())

    def _emit(self,event,**values):
        record = {"at":stamp(),"event":event,"mutex":MUTEX_NAME,**values}
        self.events.append(record)
        if self.logger:
            try: self.logger(record)
            except OSError as error: self.logging_error = str(error)

    def _wait(self):
        if not self.handle: raise RuntimeError("Handle do mutex já fechado.")
        code = K.WaitForSingleObject(self.handle,0)
        self.last_wait_code = code
        if code == WAIT_FAILED: raise ctypes.WinError(ctypes.get_last_error())
        if code not in (WAIT_OBJECT_0,WAIT_ABANDONED,WAIT_TIMEOUT):
            raise RuntimeError("Código Win32 inesperado: "+hex(code))
        return code

    def _write_metadata(self,value):
        METADATA_PATH.parent.mkdir(parents=True,exist_ok=True)
        descriptor,temporary = tempfile.mkstemp(prefix="gpu_reservation_v1.",suffix=".tmp",dir=METADATA_PATH.parent)
        try:
            with os.fdopen(descriptor,"w",encoding="utf-8",newline="\n") as output:
                json.dump(value,output,ensure_ascii=False,indent=2)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary,METADATA_PATH)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)

    def _remove_own_metadata(self):
        value,error,present = _read_metadata()
        if value and value.get("instance_id") == self.instance_id:
            try: METADATA_PATH.unlink()
            except FileNotFoundError: pass
            except OSError as failure:
                self._emit("GPU_GLOBAL_METADATA_REMOCAO_ERRO",erro=str(failure))
        elif error:
            self._emit("GPU_GLOBAL_METADATA_LEITURA_ERRO",erro=error)

    def acquire(self,worker,job_id):
        with self._guard:
            if self.owned:
                # Windows mutexes are recursive; never take a second acquisition.
                raise MutexBusy(self.snapshot())
            if not isinstance(worker,str) or not worker or not isinstance(job_id,str) or not job_id:
                raise ValueError("worker e job_id são obrigatórios.")
            code = self._wait()
            if code == WAIT_TIMEOUT:
                status = self._busy_snapshot(code)
                self._emit("GPU_GLOBAL_REJEITADA",wait_code=code,owner=status)
                raise MutexBusy(status)
            self.owned = True
            self.owner_thread = threading.get_native_id()
            self.metadata = {"instance_id":self.instance_id,"pid":os.getpid(),"worker":worker,
                "job_id":job_id,"desde":stamp(),"data_dir":self.data_dir,"versao":self.version}
            try:
                self._write_metadata(self.metadata)
                if code == WAIT_ABANDONED:
                    self._emit("GPU_GLOBAL_ABANDONED_RECUPERADO",wait_code=code,metadata=dict(self.metadata))
                self._emit("GPU_GLOBAL_ADQUIRIDA",wait_code=code,metadata=dict(self.metadata))
                return {"wait_code":code,"wait_name":WAIT_NAMES[code],"metadata":dict(self.metadata)}
            except BaseException:
                self._remove_own_metadata()
                if not K.ReleaseMutex(self.handle): raise ctypes.WinError(ctypes.get_last_error())
                self.owned = False
                self.owner_thread = None
                self.metadata = None
                raise

    def _format(self,busy,owned,value,stale,code,error=None,raw_stale=None):
        return {"busy":busy,"owned_by_this_instance":owned,
            "worker":value.get("worker","") if value else "",
            "job_id":value.get("job_id","") if value else "",
            "pid":value.get("pid") if value else None,
            "instance_id":value.get("instance_id","") if value else "",
            "desde":value.get("desde","") if value else "",
            "data_dir":value.get("data_dir","") if value else "",
            "versao":value.get("versao","") if value else "",
            "metadata_stale":stale,"metadata_error":error,"stale_metadata":raw_stale,
            "mutex_name":MUTEX_NAME,"metadata_path":str(METADATA_PATH),
            "wait_code":code,"wait_name":WAIT_NAMES.get(code),"logging_error":self.logging_error}

    def _busy_snapshot(self,code):
        value,error,present = _read_metadata()
        valid = _valid_metadata(value)
        return self._format(True,False,value if valid else None,present and not valid,code,error,
                            value if present and not valid else None)

    def snapshot(self):
        with self._guard:
            if self.owned:
                return self._format(True,True,self.metadata,False,self.last_wait_code)
            code = self._wait()
            if code == WAIT_TIMEOUT: return self._busy_snapshot(code)
            # A successful nonblocking probe owns the mutex just for this read.
            # Never publish probe ownership as an active GPU reservation.
            try:
                value,error,present = _read_metadata()
                if code == WAIT_ABANDONED:
                    self._emit("GPU_GLOBAL_ABANDONED_OBSERVADO",wait_code=code,stale_metadata=value)
                return self._format(False,False,None,present,code,error,value if present else None)
            finally:
                if not K.ReleaseMutex(self.handle): raise ctypes.WinError(ctypes.get_last_error())

    def release(self):
        with self._guard:
            if not self.owned: return False
            if threading.get_native_id() != self.owner_thread:
                raise RuntimeError("Somente a thread proprietária pode liberar o mutex.")
            previous = dict(self.metadata)
            # Delete while still owning the mutex; a next owner cannot race this.
            try: self._remove_own_metadata()
            finally:
                if not K.ReleaseMutex(self.handle): raise ctypes.WinError(ctypes.get_last_error())
                self.owned = False
                self.owner_thread = None
                self.metadata = None
            self._emit("GPU_GLOBAL_LIBERADA",metadata=previous)
            return True

    def close(self):
        with self._guard:
            if not self.handle: return
            if self.owned: self.release()
            handle = self.handle
            if not K.CloseHandle(handle): raise ctypes.WinError(ctypes.get_last_error())
            self.handle = None
            self._emit("GPU_GLOBAL_HANDLE_FECHADO",instance_id=self.instance_id,pid=os.getpid())

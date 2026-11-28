"""Identifica o processo criado pelo Estúdio por PID, hora de criação e executável."""
from ctypes import WinDLL, byref, create_unicode_buffer, get_last_error
from ctypes import wintypes as w
from contextlib import contextmanager
import os

k = WinDLL("kernel32", use_last_error=True)
k.OpenProcess.argtypes = [w.DWORD,w.BOOL,w.DWORD]
k.OpenProcess.restype = w.HANDLE
k.GetProcessTimes.argtypes = [w.HANDLE]+[__import__("ctypes").POINTER(w.FILETIME)]*4
k.QueryFullProcessImageNameW.argtypes = [w.HANDLE,w.DWORD,w.LPWSTR,__import__("ctypes").POINTER(w.DWORD)]
k.TerminateProcess.argtypes = [w.HANDLE,w.UINT]
k.WaitForSingleObject.argtypes = [w.HANDLE,w.DWORD]
k.CloseHandle.argtypes = [w.HANDLE]


@contextmanager
def processo(pid, encerrar=False):
    handle = k.OpenProcess(0x1000 | 0x100000 | int(encerrar),False,pid)
    if not handle and get_last_error()!=87:
        raise OSError(get_last_error(),"Falha ao consultar o processo da GPU")
    try:
        yield handle
    finally:
        if handle: k.CloseHandle(handle)


def identidade(handle, pid):
    tempos = [w.FILETIME() for _ in range(4)]
    buf, n = create_unicode_buffer(32768), w.DWORD(32768)
    if not k.GetProcessTimes(handle, *(byref(v) for v in tempos)) or not k.QueryFullProcessImageNameW(handle,0,buf,byref(n)):
        raise OSError(get_last_error(),"Falha ao verificar a identidade do processo")
    return {"pid":pid,"criacao":tempos[0].dwLowDateTime+(tempos[0].dwHighDateTime<<32),"exe":os.path.normcase(buf.value)}


def registrar(data, proc, tentativa, modelo, api):
    with processo(proc.pid) as handle:
        if not handle: raise ValueError("O trabalhador já encerrou.")
        row = {**identidade(handle,proc.pid),"tentativa":tentativa,"modelo":modelo}
    api.write(data/"gpu_processo_proprio.json",row)
    return row


def liberar(data, api):
    row = api.read(data/"gpu_processo_proprio.json",{})
    if not row: return None
    with processo(row["pid"],True) as handle:
        if handle and identidade(handle,row["pid"]) == {k:row[k] for k in ("pid","criacao","exe")}:
            if k.WaitForSingleObject(handle,0)!=0:
                if not k.TerminateProcess(handle,0) or k.WaitForSingleObject(handle,5000)!=0:
                    raise OSError(get_last_error(),"Não foi possível encerrar o processo próprio.")
        # Um PID reutilizado identifica outro processo. O processo registrado já encerrou.
    return {"confirmada":True,"motivo":"PROCESSO_PROPRIO_ENCERRADO","pid_medido":row["pid"],"criacao":row["criacao"],
            "modelo":row["modelo"],"tentativa_conciliada":row["tentativa"],"solicitada_em":api.utc()}

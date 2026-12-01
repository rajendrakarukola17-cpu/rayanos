"""Block creation of non-Unix sockets and io_uring; not an OS sandbox."""
import ctypes, errno, os, platform, sys
class Ins(ctypes.Structure):
    _fields_ = [('code',ctypes.c_ushort),('jt',ctypes.c_ubyte),('jf',ctypes.c_ubyte),('k',ctypes.c_uint32)]
class Prog(ctypes.Structure):
    _fields_ = [('length',ctypes.c_ushort),('instructions',ctypes.POINTER(Ins))]
if platform.machine() not in ('x86_64','amd64') or sys.platform!='linux':
    raise SystemExit('unsupported seccomp architecture')
LD, JEQ, JGE, RET=0x20,0x15,0x35,0x06
ALLOW=0x7fff0000; DENY=0x00050000|errno.EPERM; KILL=0x80000000
instructions=[Ins(LD,0,0,4),Ins(JEQ,1,0,0xc000003e),Ins(RET,0,0,KILL),Ins(LD,0,0,0),
              Ins(JGE,0,1,0x40000000),Ins(RET,0,0,DENY),Ins(JEQ,0,1,425),Ins(RET,0,0,DENY),
              Ins(JEQ,1,0,41),Ins(JEQ,0,4,53),Ins(LD,0,0,16),Ins(JEQ,1,0,1),Ins(RET,0,0,DENY),
              Ins(RET,0,0,ALLOW),Ins(RET,0,0,ALLOW)]
array=(Ins*len(instructions))(*instructions); program=Prog(len(array),array)
lib=ctypes.CDLL(None,use_errno=True);lib.prctl.argtypes=[ctypes.c_int,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_ulong];lib.prctl.restype=ctypes.c_int
if lib.prctl(38,1,0,0,0) or lib.prctl(22,2,ctypes.addressof(program),0,0):
    raise OSError(ctypes.get_errno(),'seccomp setup failed')
os.execvp(sys.argv[1],sys.argv[1:])

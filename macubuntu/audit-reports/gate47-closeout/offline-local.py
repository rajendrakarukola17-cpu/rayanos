"""Test-only inherited seccomp filter: no Internet socket creation, with Unix connect permitted.
AF_UNIX socketpairs and local listeners remain available for protocol tests.
"""
import ctypes
import ctypes.util
import errno
import os
import socket
import sys
lib=ctypes.CDLL(ctypes.util.find_library('seccomp'), use_errno=True)
class Cmp(ctypes.Structure):
    _fields_=[('arg',ctypes.c_uint),('op',ctypes.c_int),('datum_a',ctypes.c_uint64),('datum_b',ctypes.c_uint64)]
lib.seccomp_init.argtypes=[ctypes.c_uint32]; lib.seccomp_init.restype=ctypes.c_void_p
lib.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p]; lib.seccomp_syscall_resolve_name.restype=ctypes.c_int
lib.seccomp_rule_add_array.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.c_int,ctypes.c_uint,ctypes.POINTER(Cmp)]
lib.seccomp_load.argtypes=[ctypes.c_void_p]
ctx=lib.seccomp_init(0x7fff0000)
if not ctx: raise RuntimeError('seccomp_init failed')
deny=0x00050000 | errno.EPERM
cmp=Cmp(0,1,socket.AF_UNIX,0)
if lib.seccomp_rule_add_array(ctx,deny,lib.seccomp_syscall_resolve_name(b'socket'),1,ctypes.byref(cmp)): raise RuntimeError('socket rule failed')
for name in (b'io_uring_setup',b'socketcall'):
    n=lib.seccomp_syscall_resolve_name(name)
    if n>=0 and lib.seccomp_rule_add_array(ctx,deny,n,0,None): raise RuntimeError('rule failed: '+repr(name))
if lib.seccomp_load(ctx): raise RuntimeError('seccomp_load failed')
os.execvp(sys.argv[1],sys.argv[1:])

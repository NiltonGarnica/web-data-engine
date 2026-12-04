"""Evita que Windows pase el proceso medido a los nucleos lentos de una CPU hibrida.

Sin esto, tras unos 2 s el planificador ralentizaba un 60 % a los motores de un solo hilo y casi
nada a los multihilo, lo que sesgaba la comparacion. Solo afecta al proceso que la llama.
"""

import ctypes
import sys

_PROCESS_POWER_THROTTLING = 4
_EXECUTION_SPEED = 1


class _ThrottlingState(ctypes.Structure):
    _fields_ = [
        ("Version", ctypes.c_ulong),
        ("ControlMask", ctypes.c_ulong),
        ("StateMask", ctypes.c_ulong),
    ]


def disable_power_throttling() -> bool:
    """True si se aplico; fuera de Windows no hace falta."""
    if sys.platform != "win32":
        return False
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.SetProcessInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_ulong,
    ]
    # Controlar la velocidad y dejar su estado a 0: sin limitacion.
    state = _ThrottlingState(1, _EXECUTION_SPEED, 0)
    return bool(
        kernel.SetProcessInformation(
            kernel.GetCurrentProcess(),
            _PROCESS_POWER_THROTTLING,
            ctypes.byref(state),
            ctypes.sizeof(state),
        )
    )

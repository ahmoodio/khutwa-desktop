"""Read the compositor's pin flag; GTK3 may cache ABOVE after it is removed."""
import ctypes as C


class WindowPinState:
    def __init__(self):
        self.x = C.CDLL("libX11.so.6")
        self.x.XOpenDisplay.argtypes = [C.c_char_p]
        self.x.XOpenDisplay.restype = C.c_void_p
        self.x.XInternAtom.argtypes = [C.c_void_p, C.c_char_p, C.c_int]
        self.x.XInternAtom.restype = C.c_ulong
        self.x.XGetWindowProperty.argtypes = [
            C.c_void_p, C.c_ulong, C.c_ulong, C.c_long, C.c_long, C.c_int,
            C.c_ulong, C.POINTER(C.c_ulong), C.POINTER(C.c_int),
            C.POINTER(C.c_ulong), C.POINTER(C.c_ulong), C.POINTER(C.POINTER(C.c_ubyte))]
        self.x.XGetWindowProperty.restype = C.c_int
        self.x.XFree.argtypes = [C.c_void_p]
        self.x.XCloseDisplay.argtypes = [C.c_void_p]
        self.display = self.x.XOpenDisplay(None)
        if not self.display:
            raise RuntimeError("Cannot open the companion's Xwayland display")
        self.property = self.x.XInternAtom(self.display, b"_NET_WM_STATE", False)
        self.above = self.x.XInternAtom(self.display, b"_NET_WM_STATE_ABOVE", False)

    def read(self, xid):
        if not self.display:
            return None
        actual_type, count, remaining = C.c_ulong(), C.c_ulong(), C.c_ulong()
        actual_format = C.c_int()
        data = C.POINTER(C.c_ubyte)()
        status = self.x.XGetWindowProperty(
            self.display, xid, self.property, 0, 64, False, 0,
            C.byref(actual_type), C.byref(actual_format), C.byref(count),
            C.byref(remaining), C.byref(data))
        try:
            if status != 0:
                return None
            if not actual_type.value:
                return False
            if actual_format.value != 32:
                return None
            values = C.cast(data, C.POINTER(C.c_ulong))
            return self.above in (values[i] for i in range(count.value))
        finally:
            if data:
                self.x.XFree(data)

    def close(self):
        if self.display:
            self.x.XCloseDisplay(self.display)
            self.display = None

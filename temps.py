"""CPU and GPU temperatures, without admin rights where Windows allows it.

GPU: AMD's own driver library (atiadlxx.dll, ships with Adrenalin), PM log sensors: edge and hotspot.
CPU: a Ryzen's temperature sensor needs a kernel driver, so it is read from LibreHardwareMonitor
(or OpenHardwareMonitor) when one is running; otherwise it stays None.
"""
import ctypes as C
import time


class _Sensor(C.Structure):
    _fields_ = [("supported", C.c_int), ("value", C.c_int)]


class _PMLog(C.Structure):
    _fields_ = [("size", C.c_int), ("sensors", _Sensor * 256)]


EDGE, HOTSPOT = 8, 27  # ADL_PMLOG_TEMPERATURE_EDGE, ADL_PMLOG_TEMPERATURE_HOTSPOT


class AmdGpu:
    def __init__(self):
        self.ok = False
        try:
            self.adl = C.WinDLL("atiadlxx.dll")
        except OSError:
            return
        self._bufs = []
        alloc = C.WINFUNCTYPE(C.c_void_p, C.c_int)

        def malloc(n):
            b = C.create_string_buffer(n)
            self._bufs.append(b)  # ADL keeps these for the life of the context
            return C.addressof(b)
        self._malloc = alloc(malloc)
        self.ctx = C.c_void_p()
        if self.adl.ADL2_Main_Control_Create(self._malloc, 1, C.byref(self.ctx)) != 0:
            return
        n = C.c_int()
        self.adl.ADL2_Adapter_NumberOfAdapters_Get(self.ctx, C.byref(n))
        for i in range(n.value):
            act = C.c_int()
            self.adl.ADL2_Adapter_Active_Get(self.ctx, i, C.byref(act))
            if act.value and self._read(i):
                self.index, self.ok = i, True
                return

    def _read(self, i):
        log = _PMLog()
        log.size = C.sizeof(_PMLog)
        if self.adl.ADL2_New_QueryPMLogData_Get(self.ctx, i, C.byref(log)) != 0 or not log.sensors[EDGE].supported:
            return None
        hot = log.sensors[HOTSPOT]
        return float(log.sensors[EDGE].value), float(hot.value) if hot.supported else None

    def read(self):
        """(edge °C, hotspot °C or None), or None if unavailable."""
        return self._read(self.index) if self.ok else None


class HwMonitorCpu:
    """CPU temperature from LibreHardwareMonitor / OpenHardwareMonitor's WMI sensors (when one is running)."""

    def __init__(self):
        self.next_try = 0.0
        self.wmi = None

    def read(self):
        if self.wmi is None:
            if time.monotonic() < self.next_try:
                return None
            self.next_try = time.monotonic() + 60
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()  # this runs on the sampler thread
            for ns in ("LibreHardwareMonitor", "OpenHardwareMonitor"):
                try:
                    w = win32com.client.GetObject(f"winmgmts:\\\\.\\root\\{ns}")
                    w.ExecQuery("SELECT Name FROM Sensor WHERE SensorType='Temperature'").Count
                    self.wmi = w
                    break
                except Exception:
                    continue
            if self.wmi is None:
                return None
        try:
            best = None
            for s in self.wmi.ExecQuery("SELECT Name, Value, Parent FROM Sensor WHERE SensorType='Temperature'"):
                parent = str(s.Parent).lower()
                if "cpu" not in parent:
                    continue
                name = str(s.Name).lower()
                rank = 0 if "tctl" in name or "package" in name else 1 if "ccd" in name or "core" in name else 2
                if best is None or rank < best[0]:
                    best = (rank, float(s.Value))
            return best[1] if best else None
        except Exception:
            self.wmi = None  # the monitor was closed; look again in a minute
            return None


class Temps:
    def __init__(self):
        self.gpu = AmdGpu()
        self.cpu = HwMonitorCpu()

    def read(self):
        g = self.gpu.read()
        return {"cpu_temp": self.cpu.read(), "gpu_temp": g[0] if g else None, "gpu_hotspot": g[1] if g else None}

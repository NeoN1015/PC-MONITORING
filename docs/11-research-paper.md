# 11. NeoN PC Monitor: Software-Based Estimation of Desktop PC Energy Use and Electricity Cost from Operating-System Utilization Counters

*A research-style write-up of the method behind the app, with IEEE-style references.*

← Back to [README](README.md)

---

**Abstract.** Home PC users pay for electricity per kilowatt-hour, but few own a wall-plug power meter,
and Windows doesn't report how many watts the whole system draws. This paper describes NeoN PC Monitor, a
Windows desktop application that estimates whole-system power from operating-system utilization counters.
It turns that into energy and cost for each billing cycle, and splits the dynamic energy among the
applications that caused it. The model is the linear utilization model used in data-centre power research
[1], [3], [4]. It is applied per component: CPU and GPU, then a constant base load, then display power gated by
the display's on/off state, then power-supply conversion loss [10]. GPU utilization comes from the
per-engine counters Windows has exposed since 2017 [12], [13]. Energy is attributed to applications in
proportion to their CPU time and GPU-engine time, an approach related to smartphone and virtual-machine
energy accounting [8], [9], [11]. All arithmetic was checked independently against 2,828 real readings: per-reading power, cycle
totals, sessions, billing-cycle boundaries and per-app sums. The check found and fixed three defects:
an app-ranking sort, GPU energy lost for processes with no CPU share, and empty per-part columns in
readings saved before those columns existed. A second part flags unusual use with an LSTM autoencoder
[17]–[20] adapted from an open-source detector [21], plus crash flags from the Windows event log [22]. The method's main limit is that every figure is an
*estimate* whose accuracy depends on the user-entered idle and maximum wattages.

**Index Terms**: power modeling, energy accounting, utilization-based estimation, desktop computing,
electricity cost, performance counters, anomaly detection, LSTM autoencoder.

## I. Introduction

A gaming-class desktop can use far more electricity than an office PC. Mills and Mills estimated that a
typical gaming computer and its display use about 1,400 kWh per year, and that efficient parts could cut
this by more than 75 % [7]. Users can't act on that without seeing it. Hardware meters work, but they
aren't per-app, aren't tied to a billing cycle, and most households don't own one.

NeoN PC Monitor tries to give a useful answer with no extra hardware. It shows live watts on a desktop widget,
cost for the current billing cycle, a calendar of sessions, and per-app screen time and energy. This paper
covers the model (§III), the implementation (§IV), how each calculation was checked (§V), and the
limits (§VI).

## II. Related Work

**Linear utilization models.** Fan, Weber and Barroso showed that a server's power tracks CPU
utilization *u* closely and modelled it as *P(u) = P_idle + (P_busy − P_idle)·u*, with an optional
empirical correction term [1]. Barroso and Hölzle observed that servers spend most of their time at low
utilization. There they are least efficient, because idle power is a large share of peak power. They called
for *energy-proportional* hardware [2]. This is why NeoN keeps idle power separate from dynamic power.

**Full-system models from OS metrics.** Mantis built full-system models by correlating wall-power
measurements with OS-reported utilization of the CPU, memory, disk and network [4]. Rivoire *et al.*
compared high-level full-system models across machines from a laptop to a server. Models using OS
utilization plus CPU performance counters were generally the most accurate, and CPU-utilization-only
models were simpler but less accurate on some machines [3]. Bircher and John estimated the power of six
subsystems, including the GPU, from processor performance events, with an average error under 9 % per
subsystem [5].

**GPU power.** Hong and Kim modelled GPU power from per-unit access rates and showed that GPU power
depends strongly on how busy its execution units are [6]. NeoN uses a much coarser proxy: the busiest-engine
utilization of the 3D engine, as Task Manager reports it [12].

**Per-application energy accounting.** PowerTutor estimated per-component and per-app smartphone power
online from models built without lab equipment [9]. Eprof showed that app energy accounting must handle
asynchronous "tail" power [8]. Joulemeter split a server's power among virtual machines using
resource-usage models [11]. NeoN uses the simplest version of this idea. Only *dynamic* energy (above
idle) is split, in proportion to each process's share of CPU time and GPU-engine time.

**Supply losses.** The 80 PLUS programme certifies PSUs at ≥ 80 % efficiency at 20 %, 50 % and 100 % of
rated load, with higher tiers above that [10]. NeoN uses one user-set efficiency figure (default 0.85).

## III. Method

### A. Per-component power

For each reading, with CPU utilization *u_c* and 3D-engine GPU utilization *u_g* in percent, clamped to
[0, 100]:

```
P_cpu  = I_c + (u_c / 100) · (M_c − I_c)                (1)
P_gpu  = I_g + (u_g / 100) · (M_g − I_g)                (2)
P_dc   = P_cpu + P_gpu + B + Σ P_x  (custom parts on the PSU)
P_loss = P_dc / η − P_dc                                (3)
P_mon  = D · s          (s = 1 if the screen is on, else 0)
P_wall = P_dc + P_loss + P_mon + Σ P_x  (custom parts off the PSU)   (4)
```

Here *I* and *M* are the idle and maximum watts entered for each part, *B* is the constant base load
(board, RAM, drives, fans), *η* is PSU efficiency, and *D* is the monitors' watts. Eq. (1)–(2) are the
linear model of [1] applied per part, which is a component-wise model in the spirit of [4], [5]. Monitors
are outside the PSU, so they aren't divided by *η*.

**Worked check** (a real reading): *u_c* = 14 %, *u_g* = 2.7 %, settings *I_c* = 20, *M_c* = 105,
*I_g* = 15, *M_g* = 200, *B* = 35, *η* = 0.85, *D* = 25:
P_cpu = 20 + 0.14 × 85 = 31.90 W; P_gpu = 15 + 0.027 × 185 = 20.00 W; P_dc = 86.90 W;
P_loss = 86.90 / 0.85 − 86.90 = 15.33 W; P_wall = 86.90 + 15.33 + 25 = 127.23 W, the same as the stored
value.

### B. Energy and cost

Each reading covers the measured time *Δt_i* since the previous one, capped at three times the sampling
interval so that sleep or a crash isn't counted as uptime. Then:

```
E [kWh] = Σ_i P_wall,i · Δt_i / 3.6×10⁶                 (5)
Cost    = E · r          (r = price per kWh)            (6)
```

Using the measured *Δt_i*, not the nominal interval, keeps (5) correct when readings arrive late.

### C. Billing cycle

A cycle starts on day *d* at time *h* each month. When a month is shorter than *d*, the start moves to that
month's last day (e.g. *d* = 31 gives Feb 28, or Feb 29 in a leap year). All queries use
half-open ranges *start ≤ t < end*, so a reading falls in exactly one cycle.

### D. Sessions and heavy load

Readings closer together than 300 s belong to the same session. A reading counts as *heavy load* when
max(*u_c*, *u_g*) is at or above a threshold (default 50 %). The dashboard compares the energy per hour of
heavy time with that of light time.

### E. Per-application attribution

For each reading, dynamic power above idle is split as follows:

```
E_app,cpu = max(P_cpu − I_c, 0) · Δt · (cpu_time_app / Σ cpu_time)        (7)
E_app,gpu = max(P_gpu − I_g, 0) · Δt · (gpu_util_app / Σ gpu_util)         (8)
```

The CPU-time shares come from the `\Process V2(*)\% Processor Time` counter. GPU shares come from the
per-process `\GPU Engine(*engtype_3D)` instances [12], [13]. Idle, base, monitor and PSU-loss energy are
*not* split per app. Splitting them would charge apps for power the PC draws anyway; this is the
energy-proportionality point from [2]. Screen time goes to the foreground app only while the display is on
and the user isn't idle. Each reading keeps the top 15 apps plus "Other". A process that exits before its
name is known counts as "Other", so the per-app sums (7)–(8) always equal the dynamic totals.

### F. Smoothing for display

The live chart draws a Catmull-Rom spline [14] through the readings. The spline passes through every
real point, so the curve never shows a value that wasn't measured. Smoothing is for display only, and
totals always use the raw readings.

### G. Temperatures

GPU edge and hotspot temperatures come from the AMD Display Library's PM-log query [16]. Windows gives no
standard CPU temperature for Ryzen, so the CPU reading comes from LibreHardwareMonitor's WMI namespace
`root\LibreHardwareMonitor` when that program is running [15].

### H. Anomaly detection

Unusual use is found with an LSTM [17] encoder–decoder trained to reconstruct normal behaviour, the
approach of Malhotra *et al.* [18], [19]: a window the model can't reconstruct well is unlike what it saw in
training. The implementation follows an open-source detector built for household power meters [21]:
24-step windows of 9 features (watts, CPU, GPU, screen state, GPU temperature, and sine/cosine of hour and
weekday), one LSTM layer of 64 units each side with a 24-unit bottleneck, denoising input noise [20], and
extra loss weight on the last steps. Thresholds come from validation errors *e*:

  point = max(1.5 · p99.99(*e*), 0.04),  collective = min(max(1.4 · p99.9(*ē*₁₂), 0.012), 0.35 · point),  (9)

where *ē*₁₂ is the 12-step rolling mean. A weekly schedule profile (15-min slots) flags use when the PC is
normally off, and power above 1.35 × the slot's 95th percentile + 10 W. Two changes to the original avoid
leaking the future into the thresholds: validation is split so the half that sets thresholds never steers
training, and missing values are forward-filled only. Training runs in a separate low-priority process;
the app scores with a numpy forward pass that matches Keras to 1.3 × 10⁻⁷. Unexpected restarts are taken
from Kernel-Power event 41 [22]. Its accuracy will be measured on the PC's real history once there is
enough of it; no accuracy figure is claimed yet. Full detail:
[Anomaly detection](12-anomaly-detection.md).

## IV. Implementation

The app is written in Python 3.12 and uses Tkinter, Pillow, SQLite and pywin32. It runs three threads: a
sampler that writes one reading every 5 s, a worker that answers dashboard queries, and the UI thread.
Data goes into one local SQLite file. Everything stays on the machine, and app *names* are stored but
window titles are not. See [Architecture](03-architecture.md) and [Data model](04-data-model.md).

## V. Verification of the Calculations

`verify_calcs.py` (project root) checks the app's results with independent code that doesn't use
`power.py` for its sums. It was run on a copy of the real history: 2,828 readings over 7.9 h on one day.

| # | Check | Result |
|---|-------|--------|
| 1 | Eq. (1)–(4) recomputed by hand for every reading | 0 mismatches *after the repair below* |
| 2 | Stored total = sum of stored parts (+ custom parts) | 0 mismatches *after the repair* |
| 3 | Cycle kWh, uptime, screen time, heavy time and heavy kWh: Python sum vs SQL `totals()` | identical (0.506907 kWh; 14,112.314 s; 776.25 s heavy) |
| 4 | Parts sum to the cycle total | equal *after the repair* (before: 0.4835 vs 0.5069 kWh) |
| 5 | Cost = kWh × rate | 0.5069 × ₱12 = ₱6.08, same as the app |
| 6 | Sessions rebuilt by hand vs `sessions()`, `SessionTracker`, SQL `session_starts()` | 4 = 4 = 4; kWh and seconds identical |
| 7 | Per-app CPU Wh = CPU energy above idle (Eq. 7) | max error 2.8 × 10⁻¹⁷ Wh over 1,942 readings |
| 8 | Per-app GPU Wh = GPU energy above idle (Eq. 8) | **failed** on 615 old readings (max 0.0017 Wh each) → defect fixed; new readings match exactly |
| 9 | Per-app screen time ≤ the reading's length | always |
| 10 | Billing-cycle edge cases: Jan 31 → Feb 28; leap Feb 29; one minute before the boundary; on the boundary | all correct |
| 11 | Longest *Δt* | 5.17 s, under the 15 s cap |

**Defects found and fixed:**
1. *App ranking.* `app_totals` sorted by the title and path columns instead of time or energy, so History →
   Apps was out of order. Fixed and tested.
2. *Lost GPU energy.* A process that used the GPU but had 0 % CPU in a reading wasn't in the name table,
   so its GPU share was dropped (check 8). Every process name is kept now, and a share whose process has
   ended goes to "Other". Fixed and tested.
3. *Empty part columns.* The first 123 readings (11:48–11:59) were saved before the per-part columns
   existed and read 0, so the Parts card under-counted this cycle by 4.6 %. A one-time repair rebuilds those
   parts, and only for a row whose rebuilt parts add up to its stored total (max difference 6 × 10⁻¹⁴ W).
   Fixed and tested. No reading is deleted or changed in any other way.

One display defect was also fixed: the Cycles chart stayed empty until the next background refresh.

The unit tests (`test_power.py`, see [Testing](09-testing.md)) also cover easing that doesn't depend on
frame rate, projection round-trips and the incremental session tracker.

## VI. Limitations

1. **It's an estimate, not a meter.** Accuracy depends on the idle and maximum watts the user enters.
   Rivoire *et al.* found that utilization-only models can be off by more than 10 % on some machines [3].
   Calibrating against one wall-meter reading at idle and one at full load removes most of the error.
2. **Linear in utilization.** Real CPUs boost their clocks and voltage, so power rises faster than linearly
   near full load [1], [5]. The GPU's 3D-engine utilization is only a rough proxy for its power [6].
3. **Missing components.** Disk, network, RAM and fan changes are folded into the constant *B*. The
   GPU's video-decode and compute engines aren't counted.
4. **One PSU efficiency.** Real efficiency changes with load [10].
5. **Attribution is proportional.** Each app is charged for its share of utilization, not for the extra
   power it caused, and wake-up "tail" power isn't modelled [8].
6. **CPU temperature** needs LibreHardwareMonitor running [15].
7. **Anomaly detection is not yet evaluated.** It needs weeks of real history; it also flags *unusual*,
   not *wrong*.

## VII. Conclusion

NeoN PC Monitor applies a well-studied linear utilization model [1], [3], [4] per component, with
display gating and PSU loss, to give live and billing-cycle cost on an ordinary home PC with no extra
hardware. It splits only dynamic energy among apps [9], [11]. An independent recheck on real data confirmed
the arithmetic and found three defects, which are now fixed. Future work: a calibration wizard using a
plug-in meter, a non-linear CPU curve, and counting the GPU's compute and video engines.

## References

[1] X. Fan, W.-D. Weber, and L. A. Barroso, "Power provisioning for a warehouse-sized computer," in *Proc.
34th Annu. Int. Symp. Comput. Archit. (ISCA)*, San Diego, CA, USA, Jun. 2007, pp. 13–23,
doi: 10.1145/1250662.1250665.

[2] L. A. Barroso and U. Hölzle, "The case for energy-proportional computing," *Computer*, vol. 40, no. 12,
pp. 33–37, Dec. 2007, doi: 10.1109/MC.2007.443.

[3] S. Rivoire, P. Ranganathan, and C. Kozyrakis, "A comparison of high-level full-system power models," in
*Proc. Workshop Power Aware Comput. Syst. (HotPower)*, San Diego, CA, USA, Dec. 2008.

[4] D. Economou, S. Rivoire, C. Kozyrakis, and P. Ranganathan, "Full-system power analysis and modeling for
server environments," in *Proc. Workshop Model., Benchmarking, Simul. (MoBS)*, Boston, MA, USA, Jun. 2006.

[5] W. L. Bircher and L. K. John, "Complete system power estimation using processor performance events,"
*IEEE Trans. Comput.*, vol. 61, no. 4, pp. 563–577, Apr. 2012, doi: 10.1109/TC.2011.47.

[6] S. Hong and H. Kim, "An integrated GPU power and performance model," in *Proc. 37th Annu. Int. Symp.
Comput. Archit. (ISCA)*, Saint-Malo, France, Jun. 2010, pp. 280–289.

[7] N. Mills and E. Mills, "Taming the energy use of gaming computers," *Energy Efficiency*, vol. 9,
pp. 321–338, 2016, doi: 10.1007/s12053-015-9371-1.

[8] A. Pathak, Y. C. Hu, and M. Zhang, "Where is the energy spent inside my app? Fine grained energy
accounting on smartphones with Eprof," in *Proc. 7th ACM Eur. Conf. Comput. Syst. (EuroSys)*, Bern,
Switzerland, Apr. 2012, pp. 29–42, doi: 10.1145/2168836.2168841.

[9] L. Zhang, B. Tiwana, Z. Qian, Z. Wang, R. P. Dick, Z. M. Mao, and L. Yang, "Accurate online power
estimation and automatic battery behavior based power model generation for smartphones," in *Proc.
IEEE/ACM/IFIP Int. Conf. Hardw./Softw. Codesign Syst. Synth. (CODES+ISSS)*, Scottsdale, AZ, USA, Oct. 2010,
pp. 105–114.

[10] CLEAResult, "80 PLUS certification program FAQs," 80 PLUS. [Online]. Available:
https://www.clearesult.com/80plus/frequently-asked-questions

[11] A. Kansal, F. Zhao, J. Liu, N. Kothari, and A. A. Bhattacharya, "Virtual machine power metering and
provisioning," in *Proc. 1st ACM Symp. Cloud Comput. (SoCC)*, Indianapolis, IN, USA, Jun. 2010,
doi: 10.1145/1807128.1807136.

[12] B. Langley, "GPUs in the task manager," *DirectX Developer Blog*, Microsoft, Jul. 21, 2017. [Online].
Available: https://devblogs.microsoft.com/directx/gpus-in-the-task-manager/

[13] Microsoft, "PdhGetFormattedCounterArrayW function (pdh.h)," *Microsoft Learn*. [Online]. Available:
https://learn.microsoft.com/en-us/windows/win32/api/pdh/nf-pdh-pdhgetformattedcounterarrayw

[14] E. Catmull and R. Rom, "A class of local interpolating splines," in *Computer Aided Geometric Design*,
R. E. Barnhill and R. F. Riesenfeld, Eds. New York, NY, USA: Academic Press, 1974, pp. 317–326,
doi: 10.1016/B978-0-12-079050-0.50020-5.

[15] LibreHardwareMonitor contributors, "LibreHardwareMonitor," GitHub repository. [Online]. Available:
https://github.com/LibreHardwareMonitor/LibreHardwareMonitor

[16] AMD GPUOpen, "ADL (AMD Display Library) public APIs: Overdrive8 API." [Online]. Available:
https://gpuopen-librariesandsdks.github.io/adl/group__OVERDRIVE8API.html

[17] S. Hochreiter and J. Schmidhuber, "Long short-term memory," *Neural Comput.*, vol. 9, no. 8,
pp. 1735–1780, Nov. 1997, doi: 10.1162/neco.1997.9.8.1735.

[18] P. Malhotra, L. Vig, G. Shroff, and P. Agarwal, "Long short term memory networks for anomaly detection
in time series," in *Proc. Eur. Symp. Artif. Neural Netw. (ESANN)*, Bruges, Belgium, Apr. 2015, pp. 89–94.

[19] P. Malhotra, A. Ramakrishnan, G. Anand, L. Vig, P. Agarwal, and G. Shroff, "LSTM-based encoder-decoder
for multi-sensor anomaly detection," presented at the ICML Anomaly Detection Workshop, New York, NY, USA,
2016, arXiv:1607.00148.

[20] P. Vincent, H. Larochelle, Y. Bengio, and P.-A. Manzagol, "Extracting and composing robust features with
denoising autoencoders," in *Proc. 25th Int. Conf. Mach. Learn. (ICML)*, Helsinki, Finland, Jul. 2008,
pp. 1096–1103, doi: 10.1145/1390156.1390294.

[21] hedrickdocks, "LSTM-Autoencoder-for-Anomaly-Detection-in-Time-Series-data," GitHub repository.
[Online]. Available: https://github.com/hedrickdocks/LSTM-Autoencoder-for-Anomaly-Detection-in-Time-Series-data

[22] Microsoft, "Advanced troubleshooting for Event ID 41: 'The system has rebooted without cleanly shutting
down first'," Microsoft Learn. [Online]. Available:
https://learn.microsoft.com/en-us/troubleshoot/windows-client/performance/event-id-41-restart

Next: back to the [README](README.md).

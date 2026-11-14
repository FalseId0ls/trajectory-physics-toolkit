# GroundBreaker two-profile quick-tap calibration

The original `ChargingCrosshair.charge` initializes the charging value to
**1**, not 0. A `FrameTimer` increments it while the button is down;
therefore a physical click does not always produce exactly one fixed
charge.

Two actual user-shot traces independently show effective **charge 2,
power 18** for quick clicks (calculated from measured missile velocity).
The original `Weapon._-U1W` formula gives `uint(15+30*charge/20)`.

The GroundBreaker solver keeps exactly two options:

* **ONE-TAP (CALIBRATED)** — charge 2, power 18.
* **FULL CHARGE** — charge 20, power 45.

The updated SWF emits those two profiles and displays the calibrated
power explicitly. Both Python solvers also translate legacy SWF snapshots
with charge 0/power 15 to the measured power 18. To preserve the old
SWF's ONE-TAP label, only the reply's UI charge alias remains 0 in that
legacy case; modeled charge=2 and power=18 are included in the reply.

**Limitation:** this changes the input calibration, NOT the still
unverified physics model. If an actual click fires at charge 1 or 3, the
calculation cannot exactly match that shot. An exact predictor will
need to capture or control the real fire-time charge. The UI never
promises a guaranteed power for an uncontrolled quick click.

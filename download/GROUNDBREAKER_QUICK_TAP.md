# GroundBreaker: only one tap or full charge

The original game uses the shared `Weapon._-U1W` formula with the
GroundBreaker weapon's minimum power 15, maximum power 45, and 20
charge steps:

`power(charge) = uint(15 + (45 - 15) * charge / 20)`.

`ChargingCrosshair.charge` initializes internal charge to **1** on
button-down. An immediate release therefore gives **charge 1 / power
16**. At maximum charge **20**, the power is **45**.

This patch keeps exactly two GroundBreaker profiles:

- **ONE-TAP**: charge 1, power 16.
- **FULL CHARGE**: charge 20, power 45.

The model **still recommends only one best shot**, labeled with which
of the two input profiles it used. No additional choices are added.

An older SWF may send one-tap profile (0,15) or (2,18).
Both Python solvers normalize these legacy one-tap inputs to (1,16).
The reply uses `charge:0` solely as an old-SWF display alias when
necessary, while exposing `modeled_charge:1` and `power:16`.

A physical click that lasts through another charge-timer event may
actually reach charge 2/power 18. The power formula is source-based;
the real button duration is not controlled or atomically measured.
This patch changes input power assumptions, not incomplete physics.

# Wormix Ü opponent picker with live Dodge hit countdown (v36)

The Aim menu **button is removed**. The overlay starts hidden and the German
**ü / Ü** key toggles the opponent selector and status at 10% from the top of
the AIR stage. Pressing ü to show it always reads the enemies again. Pressing
ü again hides it. 6–9 only select opponents while it is visible.

The selected weapon is still analyzed by the Python bridge after an opponent
is selected. If that weapon/turn is unsupported the status field explains the
failure; no invented damage is shown.

Enemy menu row format:

```text
HP 480 (ID 5) (3 hits before dodge)
HP 600 (ID 7) (N/A)
```

## Where the countdown comes from

Original AIR class `ru.pragmatix.wormix.objects.buffs.buff::_-814`, private
slot `dodgeCounter`, method `_-314`:

- If the counter is `-1`, the **first eligible event initializes it with the
  game's RNG**, so the count is not known yet (display N/A).
- An eligible attempt increases the counter by the Dodge buff's live
  `getValue()`. **Trigger occurs only when the result is strictly above 100.**
- Thus, for a captured current counter C in [0, 100] and eligible increment
  D in (0, 100], the estimated number of further eligible game frames is
  `floor((100-C)/D) + 1`.
- The game checks at most once per **scene frame**; simultaneous pellets
  do **not** imply one increment each.
- Requires `unit.canDodge`, not currently in `hp.dodgeMode`, the correct
  buff `DODGE` or `CAT_DODGE`, and all event-specific dodgeability rules.
- Cat `_-FY` only runs the Dodge check below
  `max(30 HP, (cat threshold percentage * max HP))`.
  If its dynamic HP-gate slot is not readable, show N/A.

An N/A means there is no accessible active buff/counter, uninitialized RNG
state, currently active Dodge mode, the Cat HP gate is not met, or another
eligibility edge case. It is **not** zero and not a guarantee that the next
physical bullet activates Dodge.

## Read-only original-game instrumentation

The AVM2 patch changes the QName namespace of exactly the original
`dodgeCounter` slot and Cat `_-H1C` low-HP gate slot from private to
public in the same AVM2 classes. It keeps the original slot IDs, method bodies
and RNG instructions byte-identical. The Aim overlay only reads these slots
and `getValue()`; it does not call `_-314` or mutate any game variables.

The ActionScript build path in `scripts/build_v5.py` performs the same
namespace change before reassembling the SWF. The standalone v36 patcher
also supports existing v35 Ü overlay installations without rerunning v31
gameplay patch stages or installing Engineer Rope.

This is **static verified**. Live AIR/Android behavior and the correct
keyboard mapping must still be checked on the target device.

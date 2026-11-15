"""Source integration: Physics.processEachUnitCollidingUnits is not first-hit.

Original Physics.pcode enumerates Scene.cache.getUnits in order and stops
only when UnitPhysicModel.processUnit returns true; source processUnit
always returns false. Tests exercise the actual GroundBreaker/Mortar
shared rolling adapter with multiple overlapping units, including
the active-shooter exemption.
"""
import unittest
from types import SimpleNamespace

from shards import WormState
from siege_unit_roll import step_source_rolling


def worm(ident, x=100, y=100, rolling=0, state="standing"):
    return WormState(
        ident=ident, enemy=ident != "shooter", hp=500,
        px=float(x), py=float(y), x=x, y=y,
        rolling=rolling, state=state, rollable=bool(rolling),
        path=[[x,y]], use_source_rolling=True)


def environment(units, active="shooter"):
    return SimpleNamespace(
        siege_worms=units, active_shooter_id=active,
        width=2800, height=1400, water_y=1350,
        solid=lambda *_: False,
        covered=lambda *args, **kwargs: True)


class SourceUnitCollisionCacheIntegration(unittest.TestCase):
    def test_unit_processor_visits_all_overlapping_stable_units(self):
        mover=worm("moving",rolling=10,state="rolling")
        near1=worm("one",x=101)
        near2=worm("two",x=102)
        world=environment([mover,near1,near2])
        step_source_rolling(world,mover)
        # Roll 10 is first decayed to 9; transfer 90% -> 8;
        # retain 40% -> 3; next target gets int(3*.9)=2,
        # remaining int(3*.4)=1.
        self.assertEqual((near1.rolling,near2.rolling,mover.rolling),(8,2,1))
        self.assertEqual((near1.state,near2.state),("rolling","rolling"))
        self.assertEqual((mover.x,mover.y),(100,100))

    def test_active_shooter_does_not_consume_impulse(self):
        mover=worm("moving",rolling=10,state="rolling")
        shooter=worm("shooter",x=101)
        another=worm("another",x=102)
        world=environment([mover,shooter,another])
        step_source_rolling(world,mover)
        self.assertEqual((shooter.state,shooter.rolling),("standing",0))
        self.assertEqual((another.state,another.rolling),("rolling",8))
        self.assertEqual(mover.rolling,3)

    def test_unstable_units_are_excluded_from_source_cache_processing(self):
        mover=worm("moving",rolling=10,state="rolling")
        unstable=worm("falling",x=101,state="falling")
        stable=worm("standing",x=102)
        world=environment([mover,unstable,stable])
        step_source_rolling(world,mover)
        self.assertEqual(unstable.rolling,0)
        self.assertEqual(stable.rolling,8)


if __name__=="__main__":
    unittest.main()

#!/usr/bin/env python3
"""Replay every included original AIR Siege shot and report first-order parity.

This is an *independent before/after diagnostic*, not a physics verification.
Uses the original unaltered snapshots and traces under
`tests/fixtures/siege_live`. The default fitted-stencil raster is not
AIR-measured, and recorded snapshot RNG may differ from actual fire-time RNG.

Usage:
  python3 scripts/siege_recorded_matrix.py --out siege-mortar-matrix.json
  python3 scripts/siege_recorded_matrix.py --compare-legacy
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from collections import Counter

from siege_live_diff import replay

DEFAULT_FIXTURES = Path(__file__).resolve().parent.parent / 'tests' / 'fixtures' / 'siege_live'
LABELS = ('shotA','shotB','shotC','shotD','shot7','shot8')


def analyse(folder: Path, label: str, raster: str) -> dict:
    name = f'{label}_trace_compact.json' if label in ('shot7','shot8') else f'{label}_trace.json'
    snapshot = json.loads((folder / f'{label}_snapshot.json').read_text())
    trace = json.loads((folder / name).read_text())
    old = os.environ.get('WORMIX_SIEGE_RASTER')
    try:
        os.environ['WORMIX_SIEGE_RASTER'] = raster
        result = replay(snapshot,trace)
    finally:
        if old is None:
            os.environ.pop('WORMIX_SIEGE_RASTER',None)
        else:
            os.environ['WORMIX_SIEGE_RASTER']=old

    model = result.get('model') or {}
    actual = result.get('actual_loss')
    modeled = model.get('hp_loss')
    craters = result.get('ordered_ground_damage_pairs',[])
    observations = result.get('real_ground_damage_events',[])
    model_explosions = result.get('modeled_all_explosions',[])
    differences = result.get('all_unit_differences',[])
    compared = [d for d in differences if d.get('status')=='compared']
    target_id = str(result.get('target_id', snapshot.get('target_id')))
    target_diff = next((d for d in compared if str(d.get('id')) == target_id), None)
    target_exact = (target_diff is not None and all(
        target_diff.get(k) == 0 for k in
        ('x_delta_model_minus_game', 'y_delta_model_minus_game',
         'hp_delta_model_minus_game')))
    # Only claim shard event equality when both counts and every ordinal
    # position/type match; a matching HP total can hide wrong event order.
    shard_game = [x for x in observations if x.get('kind')=='shard']
    shard_model = [x for x in model_explosions if x.get('kind')=='shard']
    match_count = sum(bool(p.get('match')) for p in craters)
    damage_real = result.get('real_target_hits',[])
    damage_model = result.get('modeled_target_hits',[])
    order_match = (
        len(damage_real)==len(damage_model) and
        all(a.get('source')==b.get('source') and a.get('kind')==b.get('kind')
            for a,b in zip(damage_real,damage_model)))
    craters_observed = bool(observations)
    return {
        'shot':label,'raster':raster,
        'original_observed_hp_loss':actual,
        'modeled_hp_loss':modeled,
        'hp_delta_model_minus_game':(
            modeled-actual if modeled is not None and actual is not None else None),
        'original_shard_impacts':len(shard_game),
        'model_shard_impacts':len(shard_model),
        'shard_ground_events_observed': craters_observed,
        # Old recordings A/B omit ground-damage events; UNKNOWN, not false.
        'all_five_shard_impacts_and_order_match': (
            None if not craters_observed else
            len(shard_game)==5 and len(shard_model)==5 and
            len(craters)==len(observations) and match_count==len(craters)),
        'crater_impact_matches':match_count,
        'crater_events_compared':len(craters),
        'target_damage_event_order_match':order_match,
        'observed_target_hits':len(damage_real),
        'modeled_target_hits':len(damage_model),
        'compared_worms':len(compared),
        'target_final_position_and_hp_exact':target_exact,
        'target_final_position_delta': (
            [target_diff['x_delta_model_minus_game'],
             target_diff['y_delta_model_minus_game']]
            if target_diff is not None else None),
        'worm_final_position_and_hp_exact':(
            bool(compared) and all(
                d.get('x_delta_model_minus_game')==0 and
                d.get('y_delta_model_minus_game')==0 and
                d.get('hp_delta_model_minus_game')==0 for d in compared)),
        'worm_differences':[
            {'id':d['id'],'hp':d.get('hp_delta_model_minus_game'),
             'x':d.get('x_delta_model_minus_game'),
             'y':d.get('y_delta_model_minus_game')}
            for d in compared],
        'unit_engine':model.get('unit_physics'),
        'terrain_engine':model.get('terrain_raster'),
        'replay_error':result.get('replay_error'),
        'verification':'NOT_VERIFIED',
    }


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixtures',type=Path,default=DEFAULT_FIXTURES)
    parser.add_argument('--out',type=Path,default=Path('siege-mortar-matrix.json'))
    parser.add_argument('--compare-legacy',action='store_true')
    args=parser.parse_args()
    reports=[]
    for label in LABELS:
        for mode in (('legacy','fitted') if args.compare_legacy else ('fitted',)):
            try: report=analyse(args.fixtures,label,mode)
            except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
                report={'shot':label,'raster':mode,'replay_error':repr(exc),
                        'verification':'NOT_VERIFIED'}
            reports.append(report)
            print(f"{label} ({mode}) real={report.get('original_observed_hp_loss')} "
                  f"modeled={report.get('modeled_hp_loss')} "
                  f"delta={report.get('hp_delta_model_minus_game')} "
                  f"shards_match={report.get('all_five_shard_impacts_and_order_match')} "
                  f"worms_exact={report.get('worm_final_position_and_hp_exact')} "
                  f"error={report.get('replay_error')}", flush=True)
    result={'verification':'NOT_VERIFIED','shots':reports,
            'note':'Case-based checks with observed snapshot RNG and approximate initial alpha. '
                   'Not a validated future-shot accuracy percentage.'}
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,indent=2))
    print('Report:',args.out.resolve())
    if all(x.get('replay_error') for x in reports):
        raise SystemExit('All recorded replays failed; inspect report')


if __name__=='__main__':
    main()

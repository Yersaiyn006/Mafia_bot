"""Pure preview used to decide whether a Hooker's visit survives actual defenses."""
import copy
import random


def preview_deaths(game, actions, blocked, choose_mafia, cfg, profiles):
    """No IO, no inventory changes and no consumption of the caller's RNG state."""
    state=random.getstate()
    try:
        players=copy.deepcopy(game['players']);inventory=copy.deepcopy(profiles)
        def actor(role,action):
            return next(((uid,actions.get(action,{}).get(uid)) for uid,p in players.items()
                         if p.get('alive') and p.get('role')==role and uid not in blocked
                         and actions.get(action,{}).get(uid)),(None,None))
        target,executor=choose_mafia(game,actions,blocked)
        don=next((uid for uid,p in players.items() if p.get('alive') and p.get('role')=='don'),None)
        if don in blocked:target=executor=None
        doctor,patient=actor('doctor','doctor')
        maniac,victim=actor('maniac','maniac')
        detective,checked=actor('detective','detective')
        guard,client=actor('bodyguard','bodyguard')
        attacks=[]
        if target:attacks.append(('mafia',target,executor))
        if victim and victim!=maniac:attacks.append(('maniac',victim,maniac))
        if checked and checked!=detective and game.get('detective_modes',{}).get(detective,'check')=='shoot':attacks.append(('commissioner',checked,detective))
        revenge=[];guard_alive=guard is not None;dead_kamikazes=set()
        for source,uid,shooter in attacks:
            if guard_alive and client==uid and guard!=client:
                players[guard]['alive']=False;continue
            p=players.get(uid)
            if not p or not p.get('alive'):
                if uid in dead_kamikazes and shooter and shooter!=uid:revenge.append(shooter)
                continue
            profile=inventory.setdefault(uid,{})
            if cfg.get('buffs',True) and not p.get('shield_used') and profile.get('protection',0)>0:
                profile['protection']-=1;p['shield_used']=True;continue
            if patient==uid:continue
            if p.get('role')=='lucky' and random.random()<max(0.,min(1.,float(cfg.get('lucky_survival_chance',.5)))):continue
            p['alive']=False
            if p.get('role')=='kamikaze':
                dead_kamikazes.add(uid)
                if shooter and shooter!=uid:revenge.append(shooter)
        for uid in revenge:
            if uid in players:players[uid]['alive']=False
        return {uid for uid,p in players.items() if not p.get('alive')}
    finally:random.setstate(state)


def effective_hooker_visits(game,actions,choose_mafia,cfg,profiles):
    # Death-first priority preserves the existing cancellation of a lethal visit.
    # Healing/protection/interception are now considered instead of raw targeting.
    without=preview_deaths(game,actions,set(),choose_mafia,cfg,profiles)
    visits={uid:actions.get('hooker',{}).get(uid) for uid,p in game['players'].items()
            if p.get('alive') and p.get('role')=='hooker' and uid not in without and actions.get('hooker',{}).get(uid)}
    while visits:
        dead=preview_deaths(game,actions,set(visits.values()),choose_mafia,cfg,profiles)
        invalid=set(visits)&dead
        if not invalid:break
        for uid in invalid:visits.pop(uid,None)
    return visits

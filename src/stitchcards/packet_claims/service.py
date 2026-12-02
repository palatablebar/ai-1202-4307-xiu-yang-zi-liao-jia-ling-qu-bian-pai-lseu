from .contracts import LiveEvent
from .fold import fold
from ..primitives import Problem, decode, integer, key, moment, real, stable, words


def validate(event):
    data = event.values
    kind = event.kind
    if kind == 'exposure':
        key(data.get('receipt'), 'receipt')
        key(data.get('arm'), 'arm')
        real(data.get('propensity'), 'propensity', 0.01, 1)
    elif kind == 'outcome':
        key(data.get('receipt'), 'receipt')
        if type(data.get('success')) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'success')
    elif kind == 'reservation':
        left = integer(data.get('opens'), 'opens')
        right = integer(data.get('closes'), 'closes')
        if right <= left:
            raise Problem('EMPTY_RESERVATION')
        key(data.get('request'), 'request')
    elif kind == 'reading':
        key(data.get('schema'), 'schema')
    return event


def write(connection, document, edition):
    supplied = validate(LiveEvent.parse(document))
    existing = connection.execute('''SELECT sequence,target,revision,event_type,observed_at,report FROM service_events
        WHERE event_id = ?''',(supplied.event,)).fetchone()
    content = stable(supplied.values)
    data = (supplied.target,supplied.revision,supplied.kind,supplied.at,content)
    if existing is not None:
        if tuple(existing)[1:] == data:
            return {'event':supplied.event,'sequence':existing['sequence'],'replayed':True}
        raise Problem('EVENT_ID_CONFLICT','event',409)
    served = edition.rows.get(supplied.target)
    if served is None or served['revision'] != supplied.revision:
        message = 'EVENT_TARGET_MISSING' if served is None else 'STALE_EVENT_REVISION'
        field,status = ('target',404) if served is None else ('revision',409)
        raise Problem(message,field,status)
    verify_transition(connection,supplied,served)
    allocated = connection.execute('''INSERT INTO service_events(event_id,target,revision,event_type,observed_at,report)
        SELECT ?,?,?,?,?,?''',(supplied.event,*data))
    return {'event':supplied.event,'sequence':allocated.lastrowid,'replayed':False}


def snapshot(connection, edition, at):
    return fold(connection, edition, at, max(at,moment()))


from collections import Counter


def check_packet_claim(connection, notice, listing):
    units = integer(notice.values.get('units',1),'units',1,100000)
    left, right = notice.values['opens'], notice.values['closes']
    if left < listing['opens'] or right > listing['closes'] or notice.at >= right:
        raise Problem('RESERVATION_OUTSIDE_LISTING','closes',409)
    movement = Counter({left:units,right:-units})
    batch = listing['fields']
    records = connection.execute('''SELECT report,observed_at FROM service_events WHERE target=?
                          AND revision=? AND event_type='reservation' ORDER BY observed_at DESC,sequence DESC''',
                          (notice.target,notice.revision))
    incorporated = set()
    for stored in records:
        calling_card = decode(stored['report'])
        owner = calling_card['request']
        if owner in incorporated:
            continue
        incorporated.add(owner)
        if owner == notice.values['request']:
            if stored['observed_at'] >= notice.at:
                raise Problem('STALE_PACKET_MOVEMENT','at',409)
            continue
        start, stop = max(left,calling_card['opens']),min(right,calling_card['closes'])
        if start < stop:
            quantity = calling_card.get('units',1)
            movement[start] += quantity
            movement[stop] -= quantity
    locked = 0
    for time in sorted(movement):
        locked += movement[time]
        if locked > batch['stock']:
            raise Problem('RESERVATION_CAPACITY_EXHAUSTED','units',409)


def verify_transition(connection, event, listing):
    if event.kind == 'reservation':
        check_packet_claim(connection,event,listing)
    elif event.kind == 'resume':
        blocking = connection.execute('''SELECT 1 FROM service_events WHERE target=? AND observed_at>=?
                                      AND event_type IN ('block','resume') LIMIT 1''',(event.target,event.at)).fetchone()
        if blocking is not None:
            raise Problem('STALE_RESUME','at',409)

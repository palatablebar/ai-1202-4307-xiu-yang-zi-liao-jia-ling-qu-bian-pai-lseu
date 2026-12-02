from pathlib import Path

from .primitives import decode


ROOT = Path(__file__).resolve().parents[2]
CONFIG = decode((ROOT / 'configs' / 'catalog.json').read_bytes())
MARKET = CONFIG['market']
TITLE = CONFIG['title']
COMMAND = 'list-patterns'
FIELD_RULES = CONFIG['fields']
SAMPLE = ROOT / 'sample_data' / 'pattern-stock.json'
ROUTE = '/api/' + COMMAND


def remaining_stock(record, occupied, at):
    latest = {}
    for receipt in occupied:
        existing = latest.get(receipt['request'])
        if existing is None or existing.get('at', 0) <= receipt.get('at', 0):
            latest[receipt['request']] = receipt
    claims = [receipt.get('units',1) for receipt in latest.values() if receipt['opens'] <= at < receipt['closes']]
    if any(type(amount) is not int or amount <= 0 for amount in claims):
        return 0
    return max(0, record['stock'] - sum(claims))

def sample_document():
    return decode(SAMPLE.read_bytes())


def replay(desk):
    from .desk import principal

    plan = sample_document()
    role = principal('reader','replay')
    staged = desk.stage(plan['feed'])
    first = desk.release({'batch':staged['batch'],'expected':0,'aliases':plan['aliases'],'at':plan['at']})
    initial_events = [desk.update(event) for event in plan['before']]
    live = desk.lookup(plan['normal'],role)
    for event in plan['after']:
        desk.update(event)
    degraded = desk.lookup({**plan['normal'],'request':'replay-degraded','at':plan['at']+90},role)
    revision = desk.stage(plan['delta'])
    next_edition = desk.release({'batch':revision['batch'],'expected':first['edition'],
                                 'aliases':plan['aliases_next'],'at':plan['at']+150})
    current = desk.lookup({**plan['normal'],'request':'replay-published','at':plan['at']+150},role)
    recovery = desk.restore({'expected':next_edition['edition'],'target':first['edition'],'at':plan['at']+220})
    restored = desk.lookup({**plan['normal'],'request':'replay-restored','at':plan['at']+220},role)
    return {'health':desk.health(),'initial_import':staged,'initial_release':first,'normal_signals':initial_events,
            'normal':live,'degraded':degraded,'delta_import':revision,'next_release':next_edition,
            'updated':current,'rollback':recovery,'restored':restored}


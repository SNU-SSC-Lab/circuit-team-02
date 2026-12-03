"""Compare a native mapping with the selected named design and any documented terminal aliases."""
from collections import Counter


def selected_instances(cell, instances, expected):
    selected = {name: item for name, item in instances.items() if item['cell'] == cell}
    if not selected:
        raise ValueError('No selected instances for ' + cell)
    if 'instances' in expected:
        names = expected['instances']
        if not isinstance(names, list) or len(names) != len(set(names)) or set(names) != set(selected):
            raise ValueError('Selected instance identities differ for ' + cell)
    return selected


def verify_roles(cell_name, order, mapping, intent, expected, alias_evidence, check_file):
    roles = set(intent)
    if 'logical_formals' in expected and roles != set(expected['logical_formals']):
        raise ValueError('Named design roles differ from the selected contract: ' + cell_name)
    if not isinstance(mapping, dict) or set(mapping) != set(order):
        raise ValueError('Every native formal must have a named design role: ' + cell_name)
    if any(not isinstance(role, str) for role in mapping.values()) or set(mapping.values()) != roles:
        raise ValueError('Unimplemented or missing physical role: ' + cell_name)
    canonical = {role.casefold(): role for role in roles}
    if len(canonical) != len(roles):
        raise ValueError('Ambiguous design role spelling: ' + cell_name)
    counts = Counter(mapping.values())
    needed = set()
    for formal, role in mapping.items():
        conventional = canonical.get(formal.casefold())
        if conventional is not None and conventional != role:
            raise ValueError('Conflicting named terminal and design role: ' + cell_name + '/' + formal)
        if counts[role] > 1 and conventional is None:
            needed.add(formal)
    if not isinstance(alias_evidence, dict) or set(alias_evidence) != needed:
        raise ValueError('Explicit circuit and physical evidence required for an aliased native terminal: ' + cell_name)
    for formal in sorted(needed):
        record = alias_evidence[formal]
        if (not isinstance(record, dict) or record.get('role') != mapping[formal]
                or not isinstance(record.get('physical_counterpart'), str)
                or not record['physical_counterpart'].strip()):
            raise ValueError('Incomplete alias counterpart: ' + cell_name + '/' + formal)
        check_file(record.get('circuit_evidence'))
        check_file(record.get('layout_evidence'))

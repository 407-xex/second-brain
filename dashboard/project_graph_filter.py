"""Select one saved folder without pulling in other files through shared keywords."""


def filter_project_graph(graph, project):
    files = {n['id'] for n in graph['nodes'] if n.get('project') == project}
    nodes = []
    for node in graph['nodes']:
        if node['id'] in files:
            nodes.append(node)
        elif node.get('kind') == 'keyword':
            parents = [p for p in node.get('parents', []) if p in files]
            if parents:
                evidence = {p: value for p, value in node.get('evidence_by_file', {}).items() if p in files}
                nodes.append({**node, 'parents': parents, 'evidence_by_file': evidence,
                              'evidence': next(iter(evidence.values()), '')})
    ids = {n['id'] for n in nodes}
    return {'nodes': nodes, 'edges': [e for e in graph['edges'] if e['source'] in ids and e['target'] in ids]}

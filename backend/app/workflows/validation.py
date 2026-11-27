from collections import Counter, defaultdict, deque

from .contracts import Edge, Graph, Issue, Validation

OUTPUTS = {
    "start": {"next"},
    "task": {"next"},
    "human_approval": {"next"},
    "condition": {"yes", "no"},
    "end": set(),
    "inspect_invoice": {"next"},
    "ai_investigate": {"yes", "no"},
    "reconcile": {"next"},
    "wait_receipt": {"next", "timeout"},
    "delay": {"next"},
    "review_invoice": {"yes", "no", "information", "timeout"},
    "notification": {"next"},
    "summary": {"next"},
}


def validate_graph(graph: Graph) -> Validation:
    issues: list[Issue] = []
    nodes = {node.id: node for node in graph.nodes}
    starts = [node.id for node in graph.nodes if node.type == "start"]
    if not starts:
        issues.append(Issue(code="missing_start", message="Agregá un nodo de inicio."))
    if len(starts) > 1:
        issues.append(Issue(code="multiple_starts", message="Debe haber un solo inicio."))
    if not any(node.type == "end" for node in graph.nodes):
        issues.append(Issue(code="missing_end", message="Agregá al menos un nodo de fin."))

    for node_id, count in Counter(node.id for node in graph.nodes).items():
        if count > 1:
            issues.append(Issue(code="duplicate_node_id", message="ID de nodo repetido.", node_id=node_id))
    for edge_id, count in Counter(edge.id for edge in graph.edges).items():
        if count > 1:
            issues.append(Issue(code="duplicate_edge_id", message="ID de conexión repetido.", edge_id=edge_id))
    if any(edge.id in nodes for edge in graph.edges):
        issues.append(Issue(code="shared_id", message="Los nodos y las conexiones deben tener IDs distintos."))

    outgoing: dict[str, list[Edge]] = defaultdict(list)
    incoming: Counter[str] = Counter()
    seen: set[tuple[str, str, str]] = set()
    for edge in graph.edges:
        source, target = nodes.get(edge.source), nodes.get(edge.target)
        path = (edge.source, edge.target, edge.source_handle)
        if path in seen:
            issues.append(Issue(code="duplicate_connection", message="Esta conexión está duplicada.", edge_id=edge.id))
        seen.add(path)
        if source is None or target is None:
            issues.append(Issue(code="missing_reference", message="La conexión apunta a un nodo inexistente.", edge_id=edge.id))
            continue
        outgoing[source.id].append(edge)
        incoming[target.id] += 1
        if target.type == "start" or edge.source_handle not in OUTPUTS[source.type]:
            issues.append(Issue(code="incompatible_connection", message="La entrada o salida de esta conexión es incompatible.", edge_id=edge.id))

    for node_id, node in nodes.items():
        if not incoming[node_id] and not outgoing[node_id]:
            issues.append(Issue(code="isolated_node", message=f"«{node.name}» está aislado.", node_id=node_id))
        expected = OUTPUTS[node.type]
        handles = Counter(edge.source_handle for edge in outgoing[node_id])
        if expected and (set(handles) != expected or any(count != 1 for count in handles.values())):
            if node.type == "condition":
                issue = Issue(code="invalid_branches", message=f"«{node.name}» requiere una salida Sí y una No.", node_id=node_id)
            elif len(expected) > 1:
                issue = Issue(code="invalid_branches", message=f"«{node.name}» requiere todas sus salidas.", node_id=node_id)
            else:
                issue = Issue(code="invalid_output", message=f"«{node.name}» requiere una única salida.", node_id=node_id)
            issues.append(issue)
        if node.type == "condition" and not (node.config.rule.strip() or node.config.expression):
            issues.append(Issue(code="missing_rule", message=f"Describí la regla de «{node.name}».", node_id=node_id))
        if node.type == "notification" and not node.config.message.strip():
            issues.append(Issue(code="missing_message", message=f"Configurá el aviso de «{node.name}».", node_id=node_id))
        if node.type == "human_approval" and not node.config.role.strip():
            issues.append(Issue(code="missing_approval_role", message=f"Indicá quién aprueba «{node.name}».", node_id=node_id))

    if len(starts) == 1:
        reachable = set(starts)
        pending = list(starts)
        while pending:
            for edge in outgoing[pending.pop()]:
                if edge.target not in reachable:
                    reachable.add(edge.target)
                    pending.append(edge.target)
        for node_id, node in nodes.items():
            if node_id not in reachable:
                issues.append(Issue(code="unreachable_node", message=f"«{node.name}» es inalcanzable.", node_id=node_id))

    roots = deque(node_id for node_id in nodes if not incoming[node_id])
    processed = 0
    while roots:
        processed += 1
        for edge in outgoing[roots.popleft()]:
            incoming[edge.target] -= 1
            if incoming[edge.target] == 0:
                roots.append(edge.target)
    if processed != len(nodes):
        issues.append(Issue(code="cycle", message="El grafo contiene al menos un ciclo."))
    return Validation(valid=not issues, issues=issues)


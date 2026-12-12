"""Account views over previous completed hours. The API cannot read the source tables."""

from typing import Any

import networkx as nx
from sqlalchemy import Connection, text

from fraud_platform.api.schemas import Context

ACTIVITY = "analytics.investigation_activity(:account_id, :before_step, :context)"


def profile(db: Connection, account_id: str, before_step: int, context: Context) -> dict[str, Any]:
    scope = dict(account_id=account_id, before_step=before_step, context=context)
    totals = (
        db.execute(
            text(f"""
        SELECT count(*) AS payments, min(step) AS first_step, max(step) AS last_step,
            count(*) FILTER (WHERE origin_account_id = :account_id) AS sent,
            count(*) FILTER (WHERE destination_account_id = :account_id) AS received,
            coalesce(sum(amount) FILTER (WHERE origin_account_id = :account_id), 0)::text
                AS amount_sent,
            coalesce(sum(amount) FILTER (WHERE destination_account_id = :account_id), 0)::text
                AS amount_received,
            count(DISTINCT destination_account_id) FILTER (WHERE origin_account_id = :account_id
                AND destination_account_id <> :account_id) AS out_degree,
            count(DISTINCT origin_account_id) FILTER (WHERE destination_account_id = :account_id
                AND origin_account_id <> :account_id) AS in_degree
        FROM {ACTIVITY}
        """),
            scope,
        )
        .mappings()
        .one()
    )
    return {**scope, **totals}


def activity(
    db: Connection, account_id: str, before_step: int, context: Context, limit: int, offset: int
) -> dict[str, Any]:
    scope = dict(account_id=account_id, before_step=before_step, context=context)
    rows = db.execute(
        text(f"""
        SELECT step, external_transaction_id, source, transaction_type, amount::text AS amount,
               origin_account_id, destination_account_id
        FROM {ACTIVITY}
        ORDER BY step DESC, source, external_transaction_id COLLATE "C"
        LIMIT :n OFFSET :offset
        """),
        {**scope, "n": limit + 1, "offset": offset},
    ).mappings()
    items = [dict(row) for row in rows]
    return {
        **scope,
        "items": items[:limit],
        "next_offset": offset + limit if len(items) > limit else None,
    }


def describe_graph(root: str, edges: list[dict[str, Any]]) -> dict[str, Any]:
    """Metrics are local to the induced graph of at most 1 + 6 + 36 accounts."""
    graph = nx.DiGraph()
    graph.add_node(root)
    graph.add_edges_from((e["origin_account_id"], e["destination_account_id"]) for e in edges)
    distances = nx.single_source_shortest_path_length(graph.to_undirected(), root)
    centrality = nx.betweenness_centrality(graph)
    components = sorted(sorted(group) for group in nx.strongly_connected_components(graph))
    membership = {node: index for index, group in enumerate(components, 1) for node in group}
    nodes = [
        {
            "account_id": node,
            "distance": distances[node],
            "in_degree": graph.in_degree(node),
            "out_degree": graph.out_degree(node),
            "reciprocal_connections": len(set(graph.predecessors(node)) & set(graph[node])),
            "betweenness": centrality[node],
            "strong_component": membership[node],
        }
        for node in sorted(graph, key=lambda key: (distances[key], key))
    ]
    return {"nodes": nodes, "edges": edges, "strong_components": len(components)}


def network(
    db: Connection, account_id: str, before_step: int, context: Context, hops: int, fanout: int
) -> dict[str, Any]:
    scope = dict(
        account_id=account_id, before_step=before_step, context=context, hops=hops, fanout=fanout
    )
    rows = db.execute(
        text("""
        SELECT * FROM analytics.investigation_network(
            :account_id, :before_step, :context, :hops, :fanout
        )
        """),
        scope,
    ).mappings()
    return {**scope, **describe_graph(account_id, [dict(row) for row in rows])}

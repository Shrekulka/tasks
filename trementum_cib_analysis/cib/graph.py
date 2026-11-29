"""Граф связей между аккаунтами: рёбра приходят от любых детекторов, веса объединяются."""
from __future__ import annotations

from dataclasses import dataclass, field

import networkx as nx
import numpy as np
import pandas as pd

from .config import Config
from .detectors.base import DetectorResult


@dataclass
class GraphResult:
    graph: nx.Graph
    node_metrics: pd.DataFrame            # cluster_id (-1 = вне кластера), cluster_size, degree, strength
    clusters: pd.DataFrame
    edges: pd.DataFrame = field(default_factory=pd.DataFrame)


class CoordinationGraph:
    def __init__(self, cfg: Config):
        g = cfg.section("graph")
        self.min_kinds = int(g.get("min_kinds", 1))
        self.min_edge_score = float(g.get("min_edge_score", 0.3))
        self.min_cluster = int(g.get("min_cluster_size", 3))
        self.seed = int(g.get("seed", 42))
        self.scale_q = float(g.get("edge_scale_quantile"))
        self.resolution = float(g.get("resolution", 1.0))

    def _edge_table(self, results: dict[str, DetectorResult]) -> pd.DataFrame:
        parts = []
        for name, res in results.items():
            e = res.edges
            if e is None or e.empty:
                continue
            w = e["weight"].astype(float)
            scale = float(np.quantile(w, self.scale_q)) or float(w.max()) or 1.0      # устойчиво к выбросам
            parts.append(pd.DataFrame({"a": e["a"], "b": e["b"], "kind": name,
                                       "score": res.weight * np.clip(w / scale, 0, 1)}))
        if not parts:
            return pd.DataFrame(columns=["a", "b", "score", "kinds", "n_kinds"])
        allp = pd.concat(parts)
        agg = allp.groupby(["a", "b"]).agg(score=("score", "sum"), n_kinds=("kind", "nunique"),
                                           kinds=("kind", lambda s: ",".join(sorted(set(s))))).reset_index()
        return agg[(agg.n_kinds >= self.min_kinds) & (agg.score >= self.min_edge_score)]

    def build(self, results: dict[str, DetectorResult], account_ids: pd.Index) -> GraphResult:
        edges = self._edge_table(results)
        G = nx.Graph()
        G.add_nodes_from(account_ids)
        for r in edges.itertuples(index=False):
            G.add_edge(r.a, r.b, weight=float(r.score), kinds=r.kinds)
        cid = pd.Series(-1, index=account_ids, dtype=int)
        if G.number_of_edges():
            comms = nx.community.louvain_communities(G, weight="weight", seed=self.seed, resolution=self.resolution)
            comms = sorted((c for c in comms if len(c) >= self.min_cluster), key=len, reverse=True)
            for k, members in enumerate(comms):
                cid.loc[list(members)] = k
        size = cid.map(cid[cid >= 0].value_counts()).fillna(0).astype(int)
        nm = pd.DataFrame({"cluster_id": cid, "cluster_size": size,
                           "degree": pd.Series(dict(G.degree())).reindex(account_ids).fillna(0),
                           "strength": pd.Series(dict(G.degree(weight="weight"))).reindex(account_ids).fillna(0)})
        rows = []
        for k in sorted(cid[cid >= 0].unique()):
            members = cid[cid == k].index.tolist()
            sub = G.subgraph(members)
            rows.append({"cluster_id": int(k), "size": len(members), "density": nx.density(sub),
                         "n_edges": sub.number_of_edges(), "members": members})
        return GraphResult(G, nm, pd.DataFrame(rows), edges)

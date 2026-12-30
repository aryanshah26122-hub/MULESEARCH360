"""Bounded, explicitly hypothetical FIFO attribution on observed transfers."""


def trace(transfers, tx_id, hours=72, max_hops=5, max_events=30000, preindexed=None, openings=None, cutoff=None):
    from backend.fifo_accounting import trace as fifo_trace
    return fifo_trace(transfers, tx_id, hours, max_hops, max_events, preindexed, openings, cutoff)

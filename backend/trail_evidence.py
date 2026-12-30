"""Amount-aware, bounded context for observed chronological paths."""
from datetime import timedelta
import pandas as pd


def enrich_trails(graph, trails, window_minutes=60, max_scanned_per_direction=500):
    """Annotate observed paths and local transfer context without attributing funds.

    The bounded context is a partial observation if either scan truncates. The
    same transaction can appear in several alternative paths; amounts must not
    be summed across paths as if they were disjoint flows.
    """
    if not 1 <= max_scanned_per_direction <= 5000: raise ValueError('Invalid context limit')
    result=[]
    for trail in trails:
        steps=[]; junctions=[]
        for i,step in enumerate(trail):
            current=dict(step); current['gap_seconds']=None; current['amount_ratio_to_previous']=None
            if i:
                previous=trail[i-1]; gap=(pd.Timestamp(step['timestamp'])-pd.Timestamp(previous['timestamp'])).total_seconds()
                if gap <= 0 or previous['target'] != step['source']: raise ValueError('Trail is not strictly chronological and connected')
                current['gap_seconds']=gap
                current['amount_ratio_to_previous']=float(step['amount'])/float(previous['amount'])
                incoming_time=pd.Timestamp(previous['timestamp']); outgoing_time=pd.Timestamp(step['timestamp'])
                account=step['source']; low=incoming_time-pd.Timedelta(minutes=window_minutes); high=incoming_time+pd.Timedelta(minutes=window_minutes)
                incoming=[];outgoing=[]; truncated_in=truncated_out=False
                for j,(src,_,d) in enumerate(graph.in_edges(account,data=True)):
                    if j>=max_scanned_per_direction: truncated_in=True;break
                    if d.get('kind')=='transfer' and low<=pd.Timestamp(d['timestamp'])<=outgoing_time:
                        incoming.append({'tx_id':d['tx_id'],'amount':float(d['amount']),'source':src,'timestamp':d['timestamp']})
                for j,(_,dst,d) in enumerate(graph.out_edges(account,data=True)):
                    if j>=max_scanned_per_direction: truncated_out=True;break
                    if d.get('kind')=='transfer' and incoming_time<pd.Timestamp(d['timestamp'])<=high:
                        outgoing.append({'tx_id':d['tx_id'],'amount':float(d['amount']),'target':dst,'timestamp':d['timestamp']})
                # Preserve the selected path evidence even when the context scan is truncated.
                if not any(x['tx_id']==previous['tx_id'] for x in incoming): incoming.append({'tx_id':previous['tx_id'],'amount':float(previous['amount']),'source':previous['source'],'timestamp':previous['timestamp']})
                if not any(x['tx_id']==step['tx_id'] for x in outgoing): outgoing.append({'tx_id':step['tx_id'],'amount':float(step['amount']),'target':step['target'],'timestamp':step['timestamp']})
                iv=sum(x['amount'] for x in incoming);ov=sum(x['amount'] for x in outgoing)
                junctions.append({'account':account,'incoming_context':incoming,'outgoing_context':outgoing,
                  'incoming_total':iv,'outgoing_total':ov,'outgoing_to_incoming_ratio':ov/iv if iv else None,
                  'possible_split':len({x['target'] for x in outgoing})>1,
                  'possible_aggregation':len({x['source'] for x in incoming})>1,
                  'selected_outgoing_vs_incoming':'not greater than selected incoming' if float(step['amount'])<=float(previous['amount']) else 'greater than selected incoming; other funds may be involved',
                  'context_truncated':truncated_in or truncated_out,
                  'note':'Observed time-window totals, not a fund allocation; amounts may include unrelated transfers.'})
            steps.append(current)
        result.append({'steps':steps,'junctions':junctions})
    return result

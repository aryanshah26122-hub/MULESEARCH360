import React,{useEffect,useRef} from 'react';
import cytoscape from 'cytoscape';
import {graphElements} from './utils';
export default function Network({graph,account,mode,trail,replayTx,shared,cycles,depth=0,onAccount}) {
  const target=useRef(null), cyRef=useRef(null), callback=useRef(onAccount); callback.current=onAccount;
  useEffect(()=>{
    if(!target.current || !graph) return;
    let elements=graphElements(graph,account,mode,trail,replayTx,shared,cycles);
    if (depth > 0 && !['trail','replay','cycles','complaint'].includes(mode)) {
      const edges=elements.filter(e=>e.data.source);
      const keep=new Set([account]);
      for (let hop=0; hop<depth; hop++) {
        const next=new Set(keep);
        for (const e of edges) {
          if (keep.has(e.data.source)) next.add(e.data.target);
          if (keep.has(e.data.target)) next.add(e.data.source);
        }
        for (const id of next) keep.add(id);
      }
      elements=elements.filter(e=>e.data.source ? (keep.has(e.data.source)&&keep.has(e.data.target)) : keep.has(e.data.id));
    }
    const crowded=elements.filter(e=>!e.data.source).length>35;
    const cy=cytoscape({container:target.current,elements,minZoom:.35,maxZoom:2,layout:{name:'cose',animate:false,randomize:false,fit:true,padding:32},style:[
      {selector:'node',style:{'background-color':'#5B6B82','label':crowded?'':'data(label)','color':'#0F1B2D','font-size':10,'text-valign':'bottom','text-margin-y':4,'width':17,'height':17,'text-background-color':'#FFFFFF','text-background-opacity':.9,'text-background-padding':2}},
      {selector:'node[kind = "device"]',style:{'background-color':'#6D4C9F','shape':'diamond','width':19,'height':19,'label':'data(label)'}},
      {selector:'node[kind = "beneficiary"]',style:{'background-color':'#9A6700','shape':'round-rectangle','width':19,'height':19,'label':'data(label)'}},
      {selector:'node[?focus]',style:{'background-color':'#1D4E89','width':29,'height':29,'border-color':'#DCE2EA','border-width':3,'font-size':11,'label':'data(label)'}},
      {selector:'node:selected',style:{'label':'data(label)'}},
      {selector:'edge',style:{'line-color':'#A9B4C4','target-arrow-color':'#A9B4C4','target-arrow-shape':'triangle','curve-style':'bezier','width':1,'opacity':.25,'arrow-scale':.65}},
      {selector:`edge[kind = "transfer"][target = "${account}"]`,style:{'line-color':'#0F766E','target-arrow-color':'#0F766E','width':1.85,'opacity':.9}},
      {selector:`edge[kind = "transfer"][source = "${account}"]`,style:{'line-color':'#1D4E89','target-arrow-color':'#1D4E89','width':1.85,'opacity':.9}},
      {selector:'edge[kind = "link"]',style:{'line-style':'dashed','line-color':'#6D4C9F','target-arrow-shape':'none','opacity':.85}},
      {selector:'edge[?dim]',style:{'opacity':.08}},
      {selector:'edge[?highlight]',style:{'line-color':mode==='cycles'?'#0F766E':'#C2410C','target-arrow-color':mode==='cycles'?'#0F766E':'#C2410C','width':3,'opacity':1}}
    ]});
    cyRef.current=cy;
    if (import.meta.env.DEV) target.current._cy=cy;
    cy.on('tap','node[kind = "account"]',e=>{const id=e.target.id();if(id!==account)callback.current(id)});
    cy.on('mouseover','node',e=>e.target.style('label',e.target.id()));
    cy.on('mouseout','node',e=>e.target.removeStyle('label'));
    const observer=new ResizeObserver(()=>cy.resize());observer.observe(target.current);
    return ()=>{observer.disconnect();cyRef.current=null;cy.destroy()};
  },[graph,account,mode,trail,replayTx,shared,cycles,depth]);
  return (
    <div style={{display:'flex',flexDirection:'column',height:'100%'}}>
      <div style={{display:'flex',justifyContent:'flex-end',gap:'6px',padding:'6px 10px',borderBottom:'1px solid #DCE2EA',background:'#F5F7FA'}}>
        <button type="button" className="btn" style={{height:'28px',padding:'0 10px',fontSize:'12px'}} onClick={()=>{const c=cyRef.current;if(c)c.zoom(c.zoom()*1.2)}}>Zoom +</button>
        <button type="button" className="btn" style={{height:'28px',padding:'0 10px',fontSize:'12px'}} onClick={()=>{const c=cyRef.current;if(c)c.zoom(c.zoom()*0.8)}}>Zoom -</button>
        <button type="button" className="btn" style={{height:'28px',padding:'0 10px',fontSize:'12px'}} onClick={()=>{const c=cyRef.current;if(c)c.fit(undefined,32)}}>Fit</button>
        <button type="button" className="btn" style={{height:'28px',padding:'0 10px',fontSize:'12px'}} onClick={()=>{const c=cyRef.current;if(c){c.reset();c.fit(undefined,32)}}}>Reset</button>
      </div>
      <div ref={target} className="network" style={{flex:1,minHeight:0}} role="img" aria-label="Interactive account, device and beneficiary graph"/>
      <div className="graph-key" style={{padding:'6px 10px',borderTop:'1px solid #DCE2EA',background:'#F5F7FA',gap:'12px'}} aria-label="Graph legend">
        <span><i style={{display:'inline-block',width:11,height:11,borderRadius:'50%',background:'#1D4E89',border:'2px solid #DCE2EA'}}/> Inspected</span>
        <span><i className="key-account"/> Account</span>
        <span><i className="key-device"/> Device</span>
        <span><i className="key-beneficiary"/> Beneficiary</span>
        <span><i style={{display:'inline-block',width:14,height:2,background:'#A9B4C4'}}/> Transfer</span>
        <span><i style={{display:'inline-block',width:14,height:2,background:'#0F766E'}}/> Incoming</span>
        <span><i style={{display:'inline-block',width:14,height:2,background:'#1D4E89'}}/> Outgoing</span>
        <span><i style={{display:'inline-block',width:14,height:0,borderTop:'2px dashed #6D4C9F'}}/> Entity link</span>
        <span><i style={{display:'inline-block',width:14,height:3,background:'#0F766E'}}/> Cycle</span>
        <span><i style={{display:'inline-block',width:14,height:3,background:'#C2410C'}}/> Trail / replay</span>
      </div>
    </div>
  );
}

import React,{useEffect,useRef} from 'react';
import cytoscape from 'cytoscape';
import {graphElements} from './utils';
export default function Network({graph,account,mode,trail,replayTx,shared,cycles,onAccount}) {
  const target=useRef(null), callback=useRef(onAccount); callback.current=onAccount;
  useEffect(()=>{
    if(!target.current || !graph) return;
    const elements=graphElements(graph,account,mode,trail,replayTx,shared,cycles);
    const crowded=elements.filter(e=>!e.data.source).length>35;
    const cy=cytoscape({container:target.current,elements,minZoom:.35,maxZoom:2,layout:{name:'cose',animate:false,randomize:false,fit:true,padding:32},style:[
      {selector:'node',style:{'background-color':'#587f91','label':crowded?'':'data(label)','color':'#34495a','font-size':10,'text-valign':'bottom','text-margin-y':4,'width':17,'height':17,'text-background-color':'#fff','text-background-opacity':.88,'text-background-padding':2}},
      {selector:'node[kind = "device"]',style:{'background-color':'#866fa3','shape':'diamond','width':19,'height':19,'label':'data(label)'}},
      {selector:'node[kind = "beneficiary"]',style:{'background-color':'#bb9456','shape':'round-rectangle','width':19,'height':19,'label':'data(label)'}},
      {selector:'node[?focus]',style:{'background-color':'#245d72','width':29,'height':29,'border-color':'#b7d2dc','border-width':3,'font-size':11,'label':'data(label)'}},
      {selector:'node:selected',style:{'label':'data(label)'}},
      {selector:'edge',style:{'line-color':'#a5b6bf','target-arrow-color':'#a5b6bf','target-arrow-shape':'triangle','curve-style':'bezier','width':1,'opacity':.7,'arrow-scale':.65}},
      {selector:'edge[kind = "link"]',style:{'line-style':'dashed','line-color':'#927ca8','target-arrow-shape':'none','opacity':.85}},
      {selector:'edge[?dim]',style:{'opacity':.08}},{selector:'edge[?highlight]',style:{'line-color':'#ba645c','target-arrow-color':'#ba645c','width':3,'opacity':1}}
    ]});
    if (import.meta.env.DEV) target.current._cy=cy;
    cy.on('tap','node[kind = "account"]',e=>{const id=e.target.id();if(id!==account)callback.current(id)});
    cy.on('mouseover','node',e=>e.target.style('label',e.target.id()));
    cy.on('mouseout','node',e=>e.target.removeStyle('label'));
    const observer=new ResizeObserver(()=>cy.resize());observer.observe(target.current);
    return ()=>{observer.disconnect();cy.destroy()};
  },[graph,account,mode,trail,replayTx,shared,cycles]);
  return <div ref={target} className="network" role="img" aria-label="Interactive account, device and beneficiary graph"/>;
}

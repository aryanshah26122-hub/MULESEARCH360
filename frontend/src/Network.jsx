import React,{useEffect,useRef} from 'react';
import cytoscape from 'cytoscape';
import {graphElements} from './utils';

const token = (styles, name, fallback) => styles.getPropertyValue(name).trim() || fallback;

export default function Network({graph,account,mode,trail,replayTx,shared,cycles,onAccount}) {
  const target=useRef(null), callback=useRef(onAccount); callback.current=onAccount;
  useEffect(()=>{
    if(!target.current || !graph) return;
    const cs=getComputedStyle(target.current);
    const palette={
      account: token(cs,'--node-account','#475569'),
      focus: token(cs,'--node-focus','#1D4E89'),
      focusHalo: token(cs,'--node-focus-halo','#B8CFE8'),
      device: token(cs,'--node-device','#6B4C9A'),
      beneficiary: token(cs,'--node-beneficiary','#9A6700'),
      transfer: token(cs,'--edge-transfer','#8C9BAD'),
      link: token(cs,'--edge-link','#7B62A3'),
      highlight: token(cs,'--edge-highlight','#A8141D'),
      text: token(cs,'--text','#162235'),
      surface: token(cs,'--surface','#FFFFFF'),
      font: token(cs,'--font-sans','system-ui, sans-serif')
    };
    const elements=graphElements(graph,account,mode,trail,replayTx,shared,cycles);
    const crowded=elements.filter(e=>!e.data.source).length>35;
    const cy=cytoscape({container:target.current,elements,minZoom:.35,maxZoom:2,layout:{name:'cose',animate:false,randomize:false,fit:true,padding:32},style:[
      {selector:'node',style:{'background-color':palette.account,'label':crowded?'':'data(label)','color':palette.text,'font-family':palette.font,'font-size':10,'text-valign':'bottom','text-margin-y':4,'width':17,'height':17,'text-background-color':palette.surface,'text-background-opacity':.92,'text-background-padding':2}},
      {selector:'node[kind = "device"]',style:{'background-color':palette.device,'shape':'diamond','width':19,'height':19,'label':'data(label)'}},
      {selector:'node[kind = "beneficiary"]',style:{'background-color':palette.beneficiary,'shape':'round-rectangle','width':19,'height':19,'label':'data(label)'}},
      {selector:'node[?focus]',style:{'background-color':palette.focus,'width':29,'height':29,'border-color':palette.focusHalo,'border-width':3,'font-size':11,'font-weight':'bold','label':'data(label)'}},
      {selector:'node:selected',style:{'label':'data(label)','border-color':palette.focus,'border-width':2}},
      {selector:'edge',style:{'line-color':palette.transfer,'target-arrow-color':palette.transfer,'target-arrow-shape':'triangle','curve-style':'bezier','width':1.1,'opacity':.75,'arrow-scale':.7}},
      {selector:'edge[kind = "link"]',style:{'line-style':'dashed','line-color':palette.link,'target-arrow-shape':'none','opacity':.85}},
      {selector:'edge[?dim]',style:{'opacity':.1}},{selector:'edge[?highlight]',style:{'line-color':palette.highlight,'target-arrow-color':palette.highlight,'width':3,'opacity':1}}
    ]});
    if (import.meta.env.DEV) target.current._cy=cy;
    cy.on('tap','node[kind = "account"]',e=>{const id=e.target.id();if(id!==account)callback.current(id)});
    cy.on('mouseover','node',e=>{e.target.style('label',e.target.id());if(e.target.data('kind')==='account'&&e.target.id()!==account)target.current.style.cursor='pointer'});
    cy.on('mouseout','node',e=>{e.target.removeStyle('label');target.current.style.cursor='default'});
    const observer=new ResizeObserver(()=>cy.resize());observer.observe(target.current);
    return ()=>{observer.disconnect();cy.destroy()};
  },[graph,account,mode,trail,replayTx,shared,cycles]);
  return <div ref={target} className="network" role="img" aria-label="Interactive account, device and beneficiary graph"/>;
}

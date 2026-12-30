// SPDX-License-Identifier: AGPL-3.0-only
"use strict";
/* One organization colour in, a full accessible brand set out.
   Text on every surface stays at 4.5:1 or better. Uses CSSOM, so it works under style-src 'self'. */
const AstraTheme=(()=>{
  // the lightest and the darkest colour that can lie behind text: solid panels, tinted glass, and glass above the glow
  const SURFACES={light:["#ffffff","#f1f3fa","#ccd5f0","#f3e3d9"],dark:["#11151f","#1a2030","#1b2a50","#33201b","#2b3347"]};
  const SOFT={light:"#f6f7fc",dark:"#141925"};
  const toLinear=v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4;
  const toGamma=v=>v<=.0031308?12.92*v:1.055*v**(1/2.4)-.055;
  const parse=hex=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255);
  function toOklch(hex){
    const [r,g,b]=parse(hex).map(toLinear);
    const l=Math.cbrt(.4122214708*r+.5363325363*g+.0514459929*b),
      m=Math.cbrt(.2119034982*r+.6806995451*g+.1073969566*b),
      s=Math.cbrt(.0883024619*r+.2817188376*g+.6299787005*b);
    const A=1.9779984951*l-2.428592205*m+.4505937099*s,B=.0259040371*l+.7827717662*m-.808675766*s;
    return {L:.2104542553*l+.793617785*m-.0040720468*s,C:Math.hypot(A,B),H:Math.atan2(B,A)};
  }
  function toHex({L,C,H}){
    for(let c=C;;c-=.004){                     // reduce chroma until the colour exists in sRGB
      const k=Math.max(c,0),a=k*Math.cos(H),b=k*Math.sin(H);
      const l=(L+.3963377774*a+.2158037573*b)**3,m=(L-.1055613458*a-.0638541728*b)**3,s=(L-.0894841775*a-1.291485548*b)**3;
      const rgb=[4.0767416621*l-3.3077115913*m+.2309699292*s,-1.2684380046*l+2.6097574011*m-.3413193965*s,-.0041960863*l-.7034186147*m+1.707614701*s];
      if(k===0||rgb.every(v=>v>-.0005&&v<1.0005))
        return "#"+rgb.map(v=>Math.round(toGamma(Math.min(1,Math.max(0,v)))*255).toString(16).padStart(2,"0")).join("");
    }
  }
  const luminance=hex=>{const [r,g,b]=parse(hex).map(toLinear);return .2126*r+.7152*g+.0722*b;};
  const contrast=(a,b)=>{const [x,y]=[luminance(a),luminance(b)].sort((p,q)=>q-p);return (x+.05)/(y+.05);};
  const mix=(a,b,t)=>{const x=parse(a),y=parse(b);return "#"+x.map((v,i)=>Math.round((v*t+y[i]*(1-t))*255).toString(16).padStart(2,"0")).join("");};
  function derive(hex,mode){
    if(!/^#[0-9a-f]{6}$/i.test(hex))throw new Error("Use a six-digit colour such as #ff9a3c.");
    const base=toOklch(hex),dark=mode==="dark",step=dark?.01:-.01;
    const soft=accent=>mix(accent,SOFT[mode],dark?.17:.13);
    let L=dark?Math.max(base.L,.72):Math.min(base.L,.56),accent;
    do{accent=toHex({...base,L,C:Math.min(base.C,dark?.16:.2)});L+=step;}
    while([...SURFACES[mode],soft(accent)].some(s=>contrast(accent,s)<4.5)&&L>.1&&L<.99);
    const warm=base.H>.3&&base.H<1.5&&base.C>.04,shine=(L,C,turn=0)=>toHex({L,C:Math.min(base.C,C),H:base.H+(warm?turn:0)});
    const onAccent=contrast("#ffffff",accent)>=4.5?"#ffffff":toHex({...base,L:.2,C:Math.min(base.C,.03)});
    return {"--accent":accent,"--accent-hover":toHex({...toOklch(accent),L:toOklch(accent).L+(dark?.06:-.06)}),
      "--on-accent":onAccent,"--accent-soft":soft(accent),
      // the lit metal of the emblem, for the one button that matters, and the glow behind the glass
      "--shine":`linear-gradient(100deg,${shine(.96,.045,.32)},${shine(.87,.125,.2)} 45%,${shine(.78,.16)})`,"--on-shine":shine(.2,.03),"--glow":shine(.7,.17)};
  }
  function apply(hex,mode){
    const root=document.documentElement;root.dataset.theme=mode;
    for(const [k,v] of Object.entries(derive(hex,mode)))root.style.setProperty(k,v);
  }
  return {derive,apply,contrast,SURFACES};
})();
if(typeof module!=="undefined")module.exports=AstraTheme;

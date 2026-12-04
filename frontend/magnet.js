'use strict';
async function bindMagnet(){
  if(!window.__TAURI__)return;
  const canvas=$('edgeDust'),ctx=canvas?.getContext('2d');
  if(!ctx)return;
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  let field={x:0,y:0,settle:false},began=0,released=0,frame=0;
  const settleMs=320;
  const grains=Array.from({length:40},(_,i)=>({
    along:((i*23)%41+.5)/42,depth:((i*17)%31)/31,phase:((i*11)%37)/37,
    size:i%7===0?2:i%3===0?1.5:1,
  }));
  function stop(){cancelAnimationFrame(frame);frame=0;canvas.hidden=true;}
  function draw(now){
    frame=0;
    const settle=field.settle?Math.min(1,(now-released)/settleMs):0;
    if((!field.x&&!field.y)||settle>=1||document.hidden){stop();return;}
    canvas.hidden=false;
    const w=canvas.clientWidth,h=canvas.clientHeight,dpr=Math.max(1,window.devicePixelRatio||1);
    if(!w||!h){stop();return;}
    const pw=Math.round(w*dpr),ph=Math.round(h*dpr);
    if(canvas.width!==pw||canvas.height!==ph){canvas.width=pw;canvas.height=ph;}
    ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);
    const ink=getComputedStyle(canvas).color;
    const elapsed=(now-began)/1000,fade=1-settle;
    function edge(value,vertical){
      if(!value)return;
      const strength=Math.min(1,Math.abs(value)/100);
      const span=vertical?h:w;
      const inset=value<0?2:(vertical?w:h)-2;
      const gradient=ctx.createLinearGradient(0,0,vertical?0:w,vertical?h:0);
      gradient.addColorStop(0,'transparent');gradient.addColorStop(.16,ink);
      gradient.addColorStop(.84,ink);gradient.addColorStop(1,'transparent');
      ctx.fillStyle=gradient;
      // Reduced motion keeps a theme-colored accent without moving dust.
      ctx.globalAlpha=(.22+.45*strength)*fade;
      if(vertical)ctx.fillRect(inset-.7,9,1.4,Math.max(0,h-18));
      else ctx.fillRect(9,inset-.7,Math.max(0,w-18),1.4);
      if(reduced.matches)return;
      ctx.fillStyle=ink;
      for(const p of grains){
        // Keep phases across strength/direction changes and the release.
        // Opacity reaches zero at each wrap instead of popping into view.
        const travel=(elapsed*.84+p.phase+settle*.32)%1;
        const tail=1-travel;
        const depth=2+(10+24*p.depth)*tail*tail;
        const along=9+Math.max(0,span-18)*p.along+Math.sin(p.phase*6.28)*tail*3;
        const px=vertical?(value<0?depth:w-depth):along,py=vertical?along:(value<0?depth:h-depth);
        ctx.globalAlpha=(.3+.7*strength)*Math.sin(Math.PI*travel)*fade*.86;
        ctx.fillRect(Math.round(px*dpr)/dpr,Math.round(py*dpr)/dpr,p.size,p.size);
      }
    }
    edge(field.x,true);edge(field.y,false);ctx.globalAlpha=1;
    canvas.hidden=false;
    if(!reduced.matches)frame=requestAnimationFrame(draw);
  }
  function refresh(){
    cancelAnimationFrame(frame);frame=0;
    if(!field.x&&!field.y){stop();return;}
    if(reduced.matches)draw(performance.now());
    else frame=requestAnimationFrame(draw);
  }
  reduced.addEventListener('change',refresh);
  window.addEventListener('resize',refresh);
  document.addEventListener('visibilitychange',()=>document.hidden?stop():refresh());
  new MutationObserver(()=>{
    if(reduced.matches&&(field.x||field.y))refresh();
  }).observe(document.documentElement,{attributes:true,attributeFilter:['data-tone','data-board-colours','style']});
  await window.__TAURI__.event.listen('magnet-field',({payload})=>{
    const clamp=value=>Number.isFinite(value)?Math.max(-100,Math.min(100,value)):0;
    const next={x:clamp(payload?.x),y:clamp(payload?.y),settle:payload?.settle===true};
    const now=performance.now();
    if(!field.x&&!field.y)began=now;
    if(next.settle&&!field.settle)released=now;
    field=next;
    if(!field.x&&!field.y){stop();return;}
    if(reduced.matches)refresh();
    else if(!frame)frame=requestAnimationFrame(draw);
  });
}

'use strict';
const motionPreference=matchMedia('(prefers-reduced-motion: reduce)');
const easeOut='cubic-bezier(.18,.76,.22,1)';
const nextFrame=()=>new Promise(resolve=>requestAnimationFrame(resolve));
const canAnimate=()=>document.body.dataset.ready==='yes'&&!motionPreference.matches&&!document.hidden;
let visibleView;
const viewEffects=new WeakMap();
const tabEffects=new WeakMap();

function enterTabPane(stage,incoming){
  const animate=stage.childElementCount>0&&canAnimate();
  if(incoming.parentNode!==stage)stage.append(incoming);
  const panes=[...stage.children].filter(pane=>pane===incoming||!pane.inert||!animate);
  const opacities=panes.map(pane=>tabEffects.has(pane)?Number(getComputedStyle(pane).opacity):Number(pane!==incoming));
  for(const [index,pane] of panes.entries()){
    const show=pane===incoming;
    if(!show)pane.dataset.savedScroll=String(pane.scrollTop);
    pane.classList.toggle('leaving',!show);pane.inert=!show;
    pane.setAttribute('aria-hidden',String(!show));
    for(const node of [pane,...pane.querySelectorAll('[id],[data-motion-id]')]){
      if(!show&&node.id){node.dataset.motionId=node.id;node.removeAttribute('id');}
      else if(show&&node.dataset.motionId){node.id=node.dataset.motionId;delete node.dataset.motionId;}
    }
    if(show&&pane.dataset.savedScroll!==undefined)pane.scrollTop=Number(pane.dataset.savedScroll);
    // Sample the painted frame before changing layers. Rapid clicks can reverse
    // a pending animation before WebView2 has advanced its timeline even once.
    tabEffects.get(pane)?.cancel();tabEffects.delete(pane);
    const from=opacities[index],to=Number(show),distance=Math.abs(to-from);
    if(!animate||distance<.005){
      if(!show)pane.remove();
      continue;
    }
    const effect=pane.animate([{opacity:from},{opacity:to}],{
      duration:Math.max(60,210*distance),easing:'cubic-bezier(.42,0,.58,1)',fill:'both',
    });
    tabEffects.set(pane,effect);
    effect.onfinish=()=>{
      if(tabEffects.get(pane)!==effect||effect.playState!=='finished')return;
      tabEffects.delete(pane);if(pane.inert)pane.remove();effect.cancel();
    };
  }
}

function showPanelView(view){
  if(visibleView===view)return;
  const previous=visibleView;
  visibleView=view;
  const direction=view==='analysisView'||view===null?-1:1;
  for(const id of ['analysisView','inspector','activation']){
    const el=document.getElementById(id),show=id===view;
    const effect=viewEffects.get(el);
    const animate=previous!==undefined&&canAnimate()&&(show||(!el.hidden&&id===previous)||effect);
    const wasHidden=el.hidden;
    const painted=getComputedStyle(el);
    const start=wasHidden?{opacity:0,transform:'translateY('+direction*10+'px)'}:
      {opacity:painted.opacity,transform:painted.transform};
    if(effect){effect.cancel();viewEffects.delete(el);}
    el.inert=!show;el.setAttribute('aria-hidden',String(!show));
    if(!animate){el.hidden=!show;continue;}
    el.hidden=false;
    const end=show?{opacity:1,transform:'translateY(0)'}:
      {opacity:0,transform:'translateY('+(-direction*7)+'px)'};
    const movement=el.animate([start,end],{duration:show?230:125,easing:easeOut,fill:'both'});
    viewEffects.set(el,movement);
    movement.onfinish=()=>{
      if(viewEffects.get(el)!==movement)return;
      el.hidden=!show;viewEffects.delete(el);movement.cancel();
    };
  }
}

// One native resize in flight. A new click retargets from the last applied height.
let requestedHeight=0,appliedHeight=0,heightWork=null,heightPosition=0,heightVelocity=0;
function resizePanel(height,settingsHeight){
  requestedHeight=height;
  if(!heightWork&&height===appliedHeight)return Promise.resolve();
  const inspector=$('inspector');
  inspector.style.setProperty('--settings-layout-height',settingsHeight+'px');
  if(!heightWork){
    heightWork=animateHeight().catch(e=>message(e.message)).finally(()=>{
      inspector.style.removeProperty('--settings-layout-height');heightWork=null;
    });
  }
  return heightWork;
}
async function animateHeight(){
  let last=performance.now();
  while(appliedHeight!==requestedHeight&&!document.hidden){
    const target=requestedHeight,now=performance.now(),dt=Math.min(.034,Math.max(.001,(now-last)/1000));last=now;
    if(!appliedHeight||!canAnimate()){heightPosition=target;heightVelocity=0;}
    else{
      // Critical damping keeps position and speed continuous across reversals,
      // including a native resize that was still in flight when the click landed.
      const omega=20,offset=heightPosition-target,c=heightVelocity+omega*offset,decay=Math.exp(-omega*dt);
      heightPosition=target+(offset+c*dt)*decay;
      heightVelocity=(heightVelocity-omega*c*dt)*decay;
      if(Math.abs(heightPosition-target)<.45&&Math.abs(heightVelocity)<5){heightPosition=target;heightVelocity=0;}
    }
    const h=Math.round(heightPosition);
    if(h!==appliedHeight){await win('size',{height:h});appliedHeight=h;}
    if(appliedHeight===requestedHeight){heightPosition=appliedHeight;heightVelocity=0;break;}
    await nextFrame();
  }
}

let surfaceEffect=null,minimizing=false;
function surfaceMotion(inward){
  const panel=$('panel'),painted=getComputedStyle(panel);
  const current=surfaceEffect?{opacity:painted.opacity,transform:painted.transform}:null;
  if(surfaceEffect)surfaceEffect.cancel();
  surfaceEffect=null;
  if(!canAnimate())return null;
  const full={opacity:1,transform:'translateY(0) scale(1)'};
  const small={opacity:.12,transform:'translateY(9px) scale(.955)'};
  surfaceEffect=panel.animate([current||(inward?small:full),inward?full:small],{
    duration:inward?205:140,easing:inward?easeOut:'cubic-bezier(.4,0,.8,.4)',fill:'both',
  });
  return surfaceEffect;
}
async function minimizePanel(){
  if(minimizing)return;
  minimizing=true;
  const transition=surfaceMotion(false);
  try{
    if(transition)await transition.finished.catch(()=>{});
    if(transition&&surfaceEffect!==transition)return;
    await win('minimize');
  }catch(e){message(e.message);}
  finally{if(surfaceEffect===transition)surfaceEffect=null;transition?.cancel();minimizing=false;}
}
function revealPanel(){
  const animation=surfaceMotion(true);
  if(animation)animation.onfinish=()=>{if(surfaceEffect===animation)surfaceEffect=null;animation.cancel();};
}

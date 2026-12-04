'use strict';
const $ = id => document.getElementById(id);
const icons = {
  knight:'<path d="m4 18 2-5 5-5-4 2-3-1 5-6 3-.5 1-2 2.5 3 2-.5 3 5 1 6-1 4zM3 21h18"/><path d="M10.4 5.7h.25"/>',
  layers:'<path d="m3 8 9-5 9 5-9 5zM3 12l9 5 9-5M3 16l9 5 9-5"/>',
  minus:'<path d="M5 12h14"/>',close:'<path d="m6 6 12 12M18 6 6 18"/>',
  left:'<path d="m14.5 4.5-7 7.5 7 7.5"/>',right:'<path d="m9.5 4.5 7 7.5-7 7.5"/>',
  pin:'<path d="m13 3 8 6-3 .7-3.8 5.2-.2 2.1-7.6-5.8 2.4-.6 3.7-5.2zM9.5 14.1 4 21"/>',
  back:'<path d="M3 5h13v10H3zM9 19h12V9M6 9h7"/>',
  fold:'<path d="m6 14 6-6 6 6"/>',unfold:'<path d="m6 9 6 6 6-6"/>',
  pause:'<path d="M8 5v14m8-14v14" stroke-width="3"/>',play:'<path d="m8 4 11 8-11 8z"/>',
  eye:'<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="2.5"/>',
  eyeoff:'<path d="m3 3 18 18M10 5c7-1 12 7 12 7l-3 4M6 6c-2 2-4 6-4 6s5 8 13 6"/>',
  sliders:'<path d="M3 7h5m5 0h8M3 17h10m5 0h3"/><circle cx="10.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/>'
};
const svg = n => '<svg aria-hidden="true" viewBox="0 0 24 24">'+icons[n]+'</svg>';
function iconify(root=document){ for(const el of root.querySelectorAll('[data-i]')) el.innerHTML=svg(el.dataset.i); }
icons.board='<path d="M3 3h18v18H3zM3 12h18M12 3v18"/>';
icons.scan='<path d="M8 3H4v4m12-4h4v4M4 17v4h4m8 0h4v-4"/><path d="M8 8h8v8H8z"/>';
const tabs={analysis:['Анализ','Analysis'],hints:['Подсказки','Hints'],window:['Окно','Window'],board:['Доска','Board'],look:['Тема','Theme']};
const tabPages=new Map();
const hintPaletteKeys=['arrow_color','second_color','third_color','reply_color','opponent_arrow_color'];
const swatches=[['#2563eb','#7c3aed','#0891b2','#ea580c','#dc2626'],['#15803d','#a16207','#0f766e','#c2410c','#b91c1c'],['#059669','#ca8a04','#0284c7','#ea580c','#dc2626'],['#7c3aed','#db2777','#2563eb','#ea580c','#dc2626'],['#9f1239','#b45309','#6d28d9','#0369a1','#475569'],['#d97706','#65a30d','#0891b2','#e11d48','#dc2626'],['#334155','#64748b','#94a3b8','#b45309','#991b1b'],['#0ea5e9','#a78bfa','#2dd4bf','#fb923c','#f43f5e']];
const control=(tag,cls,txt)=>{const el=document.createElement(tag);if(cls)el.className=cls;if(txt!==undefined)el.textContent=txt;return el;};
function press(text,fn,cls=''){const b=control('button',cls,text);b.type='button';b.onclick=fn;return b;}
function luma(hex){const [r,g,b]=hex.slice(1).match(/../g).map(x=>parseInt(x,16));return .2126*r+.7152*g+.0722*b;}
function setHintColours(changes){
 Object.assign(pref,changes);
 if(Object.keys(changes).some(key=>hintPaletteKeys.includes(key))){
   const match=swatches.findIndex(set=>set.every((colour,i)=>colour===pref[hintPaletteKeys[i]]?.toLowerCase()));
   changes.hint_theme=pref.hint_theme=match;
 }
 const body=$('tab-content');if(body)syncHintColours(body);
 send(()=>request({op:'pref',changes}));
}
let choosingHintColour=false;
function hintColour(key,ru,en){
 const input=control('input','hint-colour');input.type='color';input.dataset.hintColour=key;
 input.title=input.ariaLabel=lang(ru,en);
 if(pref[key])input.value=pref[key];
 input.onchange=()=>setHintColours({[key]:input.value});
 if(window.__TAURI__)input.onclick=async event=>{
   event.preventDefault();
   if(choosingHintColour)return;
   choosingHintColour=true;
   try{
     const value=await window.__TAURI__.core.invoke('choose_hint_colour',{colour:input.value});
     if(value!==null&&value!==input.value)setHintColours({[key]:value});
   }catch(error){message(String(error));}
   finally{choosingHintColour=false;}
 };
 return input;
}
function coloursBelow(anchor,...inputs){
 const stack=control('div','colour-setting'),colours=control('div','setting-swatches');
 anchor.replaceWith(stack);colours.append(...inputs);stack.append(anchor,colours);
}
function coloursBeside(toggle,...inputs){
 const colours=control('div','premove-swatches');colours.append(...inputs);toggle.before(colours);
}
function syncSettings(){
 const body=$('tab-content');if(!body)return;
 for(const el of body.querySelectorAll('.switch'))el.setAttribute('aria-checked',String(pref[el.id]));
 const groups=[...body.querySelectorAll('.segments[data-key]')];
 const indicators=groups.map(group=>{
   const selected=[...group.children].find(b=>b.dataset.value===String(pref[group.dataset.key]));
   return selected&&{group,selected,x:selected.offsetLeft,width:selected.offsetWidth};
 });
 for(const item of indicators){
   if(!item)continue;
   const {group,selected,x,width}=item;
   for(const b of group.children)b.setAttribute('aria-pressed',String(b===selected));
   group.style.setProperty('--segment-x',x+'px');group.style.setProperty('--segment-width',width+'px');
 }
 const newGroups=groups.filter(group=>!group.dataset.positioned);
 if(newGroups.length){
   // Commit all initial positions together before allowing the indicators to slide.
   getComputedStyle(newGroups[0],'::before').transform;
   for(const group of newGroups)group.dataset.positioned='yes';
 }
 for(const detail of body.querySelectorAll('[data-engine-detail]')){
   detail.inert=detail.dataset.engineDetail!==pref.move_mode;detail.setAttribute('aria-hidden',String(detail.inert));
 }
 for(const b of body.querySelectorAll('.theme-card'))b.setAttribute('aria-pressed',String(b.dataset.mode===(pref.auto?'auto':pref.tone)));
 syncHintColours(body);
}
function syncHintColours(body){
 for(const b of body.querySelectorAll('.colors button'))b.setAttribute('aria-pressed',String(Number(b.dataset.palette)===pref.hint_theme));
 for(const input of body.querySelectorAll('[data-hint-colour]')){
   const value=pref[input.dataset.hintColour];
   if(value&&input.value!==value.toLowerCase())input.value=value;
 }
}
function inspector(){
 syncBoardRoute();
 const pane=$('inspector');
 let bar=pane.querySelector('.tabbar');
 if(!bar){
   bar=control('div','tabbar');bar.setAttribute('role','tablist');pane.append(bar);
   for(const key of Object.keys(tabs)){
     const b=press('',()=>{if(tab!==key){tab=key;inspector();}});
     b.dataset.tab=key;b.id='tab-'+key;b.setAttribute('role','tab');b.setAttribute('aria-controls','tab-content');bar.append(b);
   }
   const track=control('i','tab-indicator');bar.append(track);
   pane.append(control('div','tab-stage'));
   bar.onkeydown=e=>{
     const order=Object.keys(tabs);let i=order.indexOf(tab);
     if(e.key==='ArrowLeft')i--;else if(e.key==='ArrowRight')i++;else if(e.key==='Home')i=0;else if(e.key==='End')i=order.length-1;else return;
     e.preventDefault();tab=order[(i+order.length)%order.length];inspector();$('tab-'+tab).focus();
   };
 }
 for(const [key,n] of Object.entries(tabs)){
   const b=$('tab-'+key),label=lang(...n);
   if(b.textContent!==label)b.textContent=label;
   b.classList.toggle('chosen',key===tab);b.setAttribute('aria-selected',String(key===tab));b.tabIndex=key===tab?0:-1;
 }
 bar.style.setProperty('--tab-index',Object.keys(tabs).indexOf(tab));
 bar.style.setProperty('--tab-count',Object.keys(tabs).length);
 const stage=pane.querySelector('.tab-stage');
 const old=stage.querySelector('.ins-scroll:not(.leaving)');
 const revision=tab==='window'?
   JSON.stringify([pref.language,connected,Boolean(snapshot?.turn),Boolean(snapshot?.licensed),snapshot?.licenseExpiry]):
   pref.language;
 const cached=tabPages.get(tab);
 if(cached?.dataset.revision===revision){
   if(cached!==old)enterTabPane(stage,cached);
   syncSettings();paintPalette();
   if(tab==='board')drawBoard(cached,boardViews.get(cached));
   return;
 }
 const body=control('div','ins-scroll');
 const keep=old?.dataset.tab===tab;
 const scroll=keep?old.scrollTop:0;
 const focused=keep&&old.contains(document.activeElement)?document.activeElement.id:'';
 body.id='tab-content';body.setAttribute('role','tabpanel');body.setAttribute('aria-labelledby','tab-'+tab);body.dataset.tab=tab;body.dataset.revision=revision;
 const section=(ru,en)=>body.append(control('h3','section-title',lang(ru,en)));
 const row=(ru,en,child)=>{const r=control('div','optrow');r.append(control('span','',lang(ru,en)),child);body.append(r);return r;};
 const opts=(key,choices,attr)=>{const group=control('div','segments');group.dataset.key=key;for(const [v,ru,en] of choices){
   const b=press(lang(ru,en),()=>change(key,v));b.dataset.value=String(v);b.setAttribute('aria-pressed',String(pref[key]===v));if(attr)b.dataset[attr]=v;group.append(b);
 }return group;};
 const toggle=(k,ru,en)=>{const b=press('',()=>change(k,!pref[k]),'switch');b.id=k;b.setAttribute('role','switch');b.setAttribute('aria-label',lang(ru,en));b.setAttribute('aria-checked',String(pref[k]));const r=row(ru,en,b);r.firstChild.onclick=()=>b.click();return b;};
 const slider=(k,ru,en,min,max,step,fmt)=>{const line=control('div','range-row');const lab=control('label','',lang(ru,en));lab.htmlFor=k;const out=control('output','',fmt(pref[k]));const input=control('input');Object.assign(input,{type:'range',min,max,step,value:pref[k],id:k});input.oninput=()=>out.textContent=fmt(+input.value);input.onchange=()=>change(k,+input.value);line.append(lab,out,input);body.append(line);};
 const select=(key,choices)=>{const el=control('select','select');for(const [value,ru,en] of choices){const o=control('option','',lang(ru,en));o.value=value;el.append(o);}el.value=pref[key];el.onchange=()=>change(key,el.value);return el;};
 if(tab==='look'){
   const grid=control('div','theme-options');body.append(grid);
   for(const [id,ru,en] of [['auto','По доске','Board'],['light','Светлая','Light'],['dark','Тёмная','Dark']]){
     const b=press('',()=>selectTheme(id),'theme-card');b.dataset.mode=id;b.setAttribute('aria-pressed',String(id===(pref.auto?'auto':pref.tone)));
     const sw=control('span','theme-sample');sw.innerHTML='<i class="mini-window"><i></i><b></b></i>';
     const caption=control('span','theme-caption',lang(ru,en));const tick=control('i','tick');tick.innerHTML='<svg viewBox="0 0 16 16"><path d="m3.5 8 3 3 6-6"/></svg>';caption.append(tick);b.append(sw,caption);grid.append(b);
   }
   const source=control('div','palette-read');source.id='paletteRead';source.hidden=!pref.auto;body.append(source);
 }else if(tab==='board'){
   mountBoard(body);
 }else if(tab==='analysis'){
   row('Движок','Engine',opts('move_mode',[['best','Stockfish','Stockfish'],['human','Maia 3','Maia 3']]));
   function engineFields(mode,build){
     const marker=body.lastElementChild;
     build();
     const wrap=control('div','engine-detail'),inner=control('div','engine-rows');wrap.dataset.engineDetail=mode;
     wrap.inert=mode!==pref.move_mode;wrap.setAttribute('aria-hidden',String(wrap.inert));
     while(marker.nextElementSibling)inner.append(marker.nextElementSibling);
     wrap.append(inner);body.append(wrap);
   }
   engineFields('best',()=>slider('move_time','Время на ход','Move time',.2,5,.1,x=>x.toFixed(1)+lang(' с',' s')));
   engineFields('human',()=>{row('Модель Maia','Maia model',opts('maia_model',[['5m','5M','5M'],['23m','23M','23M']]));slider('maia_elo','Уровень Lichess','Lichess rating',600,2600,100,String);});
   const variations=opts('arrows',[[1,'1','1'],[2,'2','2'],[3,'3','3']]);
   row('Число вариантов','Variations',variations);
   coloursBelow(variations,...hintPaletteKeys.slice(0,3).map((key,i)=>hintColour(key,'Цвет варианта '+(i+1),'Variation '+(i+1)+' colour')));
   toggle('live_analysis','Анализ в ход соперника','Analyse on opponent’s turn');
   section('Премувы','Premoves');
   coloursBeside(toggle('premoves','На вероятный ход','For a predicted move'),
     hintColour('premove_color','Цвет премувов на вероятный ход','Predicted premove colour'));
   coloursBeside(toggle('premove_recaptures','Ответные взятия и вынужденные ходы','Recapture or forced reply'),
     hintColour('premove_recapture_color','Цвет ответного взятия','Recapture colour'),
     hintColour('premove_forced_color','Цвет вынужденного хода','Forced move colour'));
 }else if(tab==='hints'){
   row('Вид подсказки','Hint style',select('hint_style',[['arrow','Стрелка','Arrow'],['arc','Дуга','Arc'],['chevrons','Шевроны','Chevrons'],['trail','След','Trail'],['thin','Тонкая стрелка','Thin arrow'],['squares','Клетки','Squares'],['dots','Точки','Dots'],['corners','Уголки','Corners'],['ghost','Фигура','Ghost']]));
   const colors=control('div','colors');swatches.forEach((set,index)=>{
     const b=press('',()=>setHintColours(Object.fromEntries(hintPaletteKeys.map((key,i)=>[key,set[i]]))));
     b.dataset.palette=index;b.style.background=set[0];b.setAttribute('aria-label',set[0]);colors.append(b);
   });
   colors.append(hintColour('arrow_color','Свой цвет','Custom colour'));row('Цвет','Colour',colors);
   toggle('show_move_quality','Значки качества ходов','Move quality icons');
   slider('arrow_alpha','Прозрачность','Opacity',.3,1,.05,x=>Math.round(x*100)+'%');toggle('show_badges','Оценки на доске','Board evaluations');toggle('show_ranks','Номера вариантов','Line numbers');toggle('animate','Анимация подсказок','Animate hints');toggle('show_reply','Ответ соперника','Opponent’s reply');toggle('show_opponent','Показывать ход соперника','Opponent move hint');
 }else{
   toggle('panel_topmost','Поверх других окон','Panel always on top');toggle('show_in_capture','Показывать на записи экрана','Visible in screen recordings');toggle('show_taskbar_icon','Значок на панели задач','Show taskbar icon');
   section('Доска с экрана','Screen board');
   const actions=control('div','command-grid');for(const [id,ru,en,key] of [['select','Выделить','Select region','S'],['flip','Перевернуть','Flip board','R'],['calibrate','Калибровать','Calibrate','C'],['reset','Сброс','Reset',''],['diag','Диагностика','Diagnostics','D']]){
     const b=press(lang(ru,en),()=>boardCommand(id));b.disabled=!connected;if(key)b.title='Ctrl+Alt+'+key;actions.append(b);
   }body.append(actions);if(snapshot?.turn){row('Чей ход?','Side to move?',turnButtons());}
   if(snapshot?.licensed){
     const date=snapshot.licenseExpiry;
     const value=date?new Intl.DateTimeFormat(pref.language,{year:'numeric',month:'short',day:'numeric',timeZone:'UTC'}).format(new Date(date+'T00:00:00Z')):lang('Бессрочно','Lifetime');
     row(date?'Оплачено до':'Лицензия',date?'Paid through':'License',control('span','license-date',value));
   }
 }
 tabPages.set(tab,body);
 if(keep){
   tabEffects.get(old)?.cancel();tabEffects.delete(old);
   old.replaceWith(body);
 }else enterTabPane(stage,body);
 syncSettings();paintPalette();body.scrollTop=scroll;
 if(tab==='board')paintBoardFooter();
 if(focused)document.getElementById(focused)?.focus({preventScroll:true});
}
function turnButtons(){const el=control('div','segments');el.append(press(lang('Белые','White'),()=>boardCommand('white')),press(lang('Чёрные','Black'),()=>boardCommand('black')));return el;}


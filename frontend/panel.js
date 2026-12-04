'use strict';
let pref={auto:true,tone:'dark',language:'en'},tab='analysis',opened=false,folded=false,connected=false,starting=false;
let retryTimer=0,retryDelay=2000,bootError='';
let snapshot=null,pollTimer=0,pollBusy=false,generation=0,msgTimer=0,busySaving=Promise.resolve();
const root=document.documentElement;
const lang=(ru,en)=>pref.language==='en'?en:ru;
const qualityNames={
 book:['Теоретический ход','Book move'],brilliant:['Блестящий ход','Brilliant move'],great:['Прекрасный ход','Great move'],
 best:['Лучший ход','Best move'],excellent:['Отличный ход','Excellent move'],good:['Хороший ход','Good move'],
 inaccuracy:['Неточность','Inaccuracy'],mistake:['Ошибка','Mistake'],blunder:['Грубая ошибка','Blunder'],forced:['Вынужденный ход','Forced move'],
};
const serviceErrors={
 'Модуль Windows недоступен':'Windows analysis service is unavailable',
 'Не открыт канал ответа':'Could not open the service connection',
 'Канал Windows закрыт':'The service connection closed',
 'Модуль Windows завершился. Проверьте CHESS_GLASS_RELEASE и CHESS_GLASS_PYTHON.':'The analysis service stopped. Check CHESS_GLASS_RELEASE and CHESS_GLASS_PYTHON.',
 'Служба недоступна':'The analysis service is unavailable',
 'Высота окна не задана':'Window height is missing',
 'Неизвестная команда окна':'Unknown window command',
 'Модуль Windows завершил работу':'The analysis service stopped',
 'Распознавание остановлено':'Board recognition stopped',
 'Неизвестная команда':'Unknown command',
};
async function request(r){
 try{
   if(window.__TAURI__)return await window.__TAURI__.core.invoke(r.op==='window'?'glass_window':'glass_request',{request:r});
   if(!window.pywebview?.api)throw Error('Модуль Windows недоступен');
   const answer=await window.pywebview.api.request(r);if(answer.error)throw Error(answer.error);return answer.ok;
 }catch(e){
   const reason=e instanceof Error?e.message:String(e);
   throw Error(lang(reason,serviceErrors[reason]||reason));
 }
}
const win=(action,values={})=>request({op:'window',action,...values});
function message(s){$('message').textContent=String(s);$('message').hidden=false;clearTimeout(msgTimer);msgTimer=setTimeout(()=>$('message').hidden=true,4000);}
function send(job){busySaving=busySaving.then(job).catch(e=>message(e.message));return busySaving;}
function look(){
 const measured=snapshot?.palette;
 const palette=Array.isArray(measured)&&measured.length===2&&measured.every(c=>/^#[\da-f]{6}$/i.test(c))?measured:null;
 // Detection stays current in manual mode; applying it is an explicit Auto choice.
 if(palette)pref.board_palette=palette;
 const use=pref.auto&&!activationState?pref.board_palette:null;
 let tone=activationState?'dark':pref.tone;
 if(use){
   const mean=(luma(use[0])+luma(use[1]))/2;
   tone=mean>=155?'light':'dark';
 }
 root.dataset.tone=tone;root.lang=pref.language;
 root.toggleAttribute('data-board-colours',Boolean(use));
 root.style.setProperty('--board-tint',use?use[1]:(tone==='dark'?'#393a3a':'#e6e6e2'));
 if(use){root.style.setProperty('--cell-a',use[0]);root.style.setProperty('--cell-b',use[1]);}
 else {root.style.removeProperty('--cell-a');root.style.removeProperty('--cell-b');}
}
function paintPalette(){
 const row=$('paletteRead');if(!row)return;
 row.hidden=!pref.auto;
 const p=snapshot?.palette||pref.board_palette;
 const key=JSON.stringify([p,Boolean(snapshot?.palette),pref.language,connected,starting]);if(row.dataset.key===key)return;row.dataset.key=key;
 row.replaceChildren();
 if(p){row.append(control('span','',snapshot?.palette?lang('Цвет клеток','Square colours'):lang('Последние цвета доски','Last board colours')));for(const hex of p){const chip=control('i','colour-chip');chip.style.backgroundColor=hex;chip.title=hex;row.append(chip);}}
 else {row.textContent=bootError||(!connected?lang('Запускаю поиск…','Starting search…'):lang('Ищу доску…','Finding board…'));}
}
function selectTheme(mode){
 pref.auto=mode==='auto';
 if(!pref.auto)pref.tone=mode;
 const args={op:'appearance',auto:pref.auto,tone:pref.tone};
 send(()=>request(args));look();syncSettings();paint();
}
function flags(){return win('flags',{top:pref.panel_topmost,taskbar:pref.show_taskbar_icon,capture:pref.show_in_capture});}
function change(key,value){
 if(key==='auto'&&!value)pref.tone=root.dataset.tone;
 pref[key]=value;
 if(key==='auto'||key==='tone'){
   const args={op:'appearance',auto:pref.auto,tone:pref.tone};send(()=>request(args));
 }else{
   const changes={[key]:value};
   send(async()=>{await request({op:'pref',changes});if(['panel_topmost','show_taskbar_icon','show_in_capture'].includes(key))await flags();});
 }
 look();if(opened){if(key==='language')inspector();else syncSettings();}paint();
}
function iconButton(id,icon,title){const b=$(id);if(b.dataset.icon!==icon){b.innerHTML=svg(icon);b.dataset.icon=icon;}b.title=title;b.setAttribute('aria-label',title);}
function paint(){
 const s=snapshot,move=s?.move?.trim(),known=Boolean(move&&!['—','…','...'].includes(move));
 const a=s?.arrow;
 const label=known&&!s.paused?(a?.premove_on?lang('Премув','Premove'):a?.mine===false?lang('Ход соперника','Opponent’s move'):lang('Ваш ход','Your move')):'';
 const heading=bootError?lang('Не удалось запустить поиск','Search unavailable'):s?.paused?lang('Пауза','Paused'):known?move:s?.turn?lang('Чей ход?','Whose turn?'):s?.rect?lang('Считаю…','Analysing…'):lang('Ищу доску…','Finding board…');
 $('eyebrow').textContent=label;$('best').textContent=heading;$('best').classList.toggle('waiting',!known||heading.length>6);
 const badge=$('moveQuality'),grade=pref.show_move_quality&&known&&!s.paused&&s.hint!==false&&qualityNames[s.moveQuality];
 badge.hidden=!(grade&&s.moveQualityIcon);
 if(!badge.hidden){
   if(badge.getAttribute('src')!==s.moveQualityIcon)badge.src=s.moveQualityIcon;
   badge.alt=badge.title=lang(...grade);
 }
 const assessment=s?.evaluation?.split(' · ').at(-1)||'';
 const shortStatus=a?.premove_on?lang('После ','After ')+a.premove_on:known?assessment:
   s?.turn||s?.paused||!s?.rect?'':(s?.info||s?.status||'');
 $('status').textContent=bootError||shortStatus;
 $('status').title=[s?.info?.replace(/(?:\s*·\s*)?\d+(?:[.,]\d+)?\s*%/g,''),s?.evaluation].filter(Boolean).join(' · ');
 $('depth').textContent=known&&s?.depth?lang('Глубина ','Depth ')+s.depth:'';
 $('engine').textContent=bootError?'':pref.move_mode==='human'?'Maia 3 · '+pref.maia_model.toUpperCase():'Stockfish';
 $('compactValue').textContent=known?move:connected?heading:'ChessAnalyzer';
 const cp=Number(String(s?.score||'').replace(',','.'));
 const showBar=known&&!s?.paused&&Boolean(s?.score)&&Number.isFinite(cp);
 $('bar').parentElement.hidden=!showBar;
 if(showBar)$('bar').style.width=(50+43*Math.tanh(cp/3))+'%';
 const choices=known&&!a?.premove_on?a?.lines?.slice(1,pref.arrows).map(line=>line[2]).filter(Boolean):null;
 $('more').textContent=choices?.length?lang('Или ','Or ')+choices.join(' · '):'';$('more').hidden=!choices?.length;
 $('summary').classList.toggle('choosing-turn',Boolean(s?.turn));
 $('turnPick').hidden=!s?.turn;if(s?.turn&&$('turnPick').dataset.lang!==pref.language){$('turnPick').replaceChildren(turnButtons());$('turnPick').dataset.lang=pref.language;}
 const pauseLabel=s?.paused?lang('Продолжить','Resume'):lang('Пауза','Pause');
 if($('pause').textContent!==pauseLabel)$('pause').innerHTML=svg(s?.paused?'play':'pause')+pauseLabel;
 $('pause').disabled=!connected;
 const hintsHidden=s?.hint===false;
 iconButton('hint',hintsHidden?'eyeoff':'eye',hintsHidden?lang('Показать подсказки','Show hints'):lang('Скрыть подсказки','Hide hints'));
 $('hint').setAttribute('aria-pressed',String(!hintsHidden));$('hint').disabled=!connected;
 iconButton('fold','fold',folded?lang('Развернуть панель','Expand panel'):lang('Компактный вид','Compact view'));
 $('fold').setAttribute('aria-expanded',String(!folded));
 $('minimize').title=$('minimize').ariaLabel=lang('Свернуть в панель задач','Minimize to taskbar');
 iconButton('settingsBtn','sliders',lang('Настройки','Settings'));$('settingsBtn').setAttribute('aria-expanded',String(opened));$('settingsBtn').setAttribute('aria-pressed',String(opened));
 showPanelView(activationState?'activation':folded?null:opened?'inspector':'analysisView');
 $('hint').hidden=!connected;$('back').hidden=!opened;document.querySelector('.logo').hidden=opened;
 $('back').title=$('back').ariaLabel=lang('Назад','Back');
 $('language').setAttribute('aria-label',lang('Язык','Language'));
 for(const b of $('language').querySelectorAll('button'))b.setAttribute('aria-pressed',String(pref.language===b.dataset.lang));
 $('close').title=$('close').ariaLabel=lang('Закрыть','Close');
 $('panel').classList.toggle('collapsed',folded);$('panel').classList.toggle('idle',!connected);
 $('panel').classList.toggle('editing',opened);look();paintPalette();paintActivation();
 $('openBoard').hidden=Boolean(opened||folded||activationState);
 $('openBoard').title=$('openBoard').ariaLabel=lang('Доска партии','Game board');
 syncBoardRoute();paintBoardFooter();
}
function resize(){
 if(document.hidden)return Promise.resolve();
 const settingsHeight=Math.min(477,Math.max(180,screen.availHeight-40));
 const height=activationState?Math.min(screen.availHeight-20,activationState.en?418:384):folded?46:opened?settingsHeight:190;
 return resizePanel(height,settingsHeight);
}
function toggleSettings(){folded=false;opened=!opened;paint();if(opened)inspector();resize();}
function fold(){folded=!folded;if(folded)opened=false;paint();resize();}
async function boardCommand(name){try{await busySaving;if(connected){const next=await request({op:'action',name});if(next.activation){showActivation(next.activation);return;}snapshot=next;paint();resize();}}catch(e){message(e.message);}}
async function poll(mark){
 if(pollBusy||mark!==generation)return;pollBusy=true;
 try{
   const epoch=boardEpoch;
   const next=await request(boardVisible&&!document.hidden?boardPoll():{op:'poll'});
   if(mark!==generation)return;
   if(next.activation){showActivation(next.activation);return;}
   const previous=snapshot;
   snapshot=next;
   if(previous?.palette?.join()!==next.palette?.join()){look();paintPalette();}
   if(boardVisible){
     if(epoch===boardEpoch&&next.board)paintBoardFrame(next.board);
     else paintBoardFooter();
   }else{
     paint();resize();
     if(opened&&tab==='window'&&previous?.turn!==next.turn)inspector();
   }
 }
 catch(e){if(mark===generation){clearInterval(pollTimer);connected=false;snapshot=null;scheduleRetry(e);paint();if(opened)inspector();}}
 finally{pollBusy=false;}
}
function restartPolling(){
 clearInterval(pollTimer);
 if(!connected)return;
 const mark=generation;
 pollTimer=setInterval(()=>poll(mark),boardVisible&&!document.hidden?115:350);
}
function scheduleRetry(e){
 bootError=e.message||String(e);clearTimeout(retryTimer);
 retryTimer=setTimeout(startRecognition,retryDelay);retryDelay=Math.min(30000,retryDelay*2);
}
async function startRecognition(){
 if(starting||connected||activationState)return;starting=true;paint();
 try{
   await busySaving;const next=await request({op:'start'});if(next.activation){showActivation(next.activation);return;}snapshot=next;connected=true;bootError='';retryDelay=2000;
   generation++;restartPolling();
 }catch(e){scheduleRetry(e);}
 finally{starting=false;if(opened)inspector();paint();resize();}
}
async function mount(){
 iconify();bindActivation();
 $('pause').onclick=()=>boardCommand('pause');
 $('openBoard').onclick=openBoard;
 for(const b of $('language').querySelectorAll('button'))b.onclick=()=>{if(pref.language!==b.dataset.lang)change('language',b.dataset.lang);};
 $('hint').onclick=()=>boardCommand('hint');$('settingsBtn').onclick=toggleSettings;
 $('back').onclick=toggleSettings;$('fold').onclick=fold;$('close').onclick=async()=>{await busySaving;await win('close');};
 $('minimize').onclick=minimizePanel;
 document.addEventListener('visibilitychange',()=>{restartPolling();if(!document.hidden)resize();});
 $('handle').ondblclick=e=>{if(!activationState&&!e.target.closest('button'))fold();};
 document.addEventListener('keydown',e=>{if(e.key==='Escape'&&opened)toggleSettings();});
 if(!window.__TAURI__&&!window.pywebview?.api)await new Promise(ok=>window.addEventListener('pywebviewready',ok,{once:true}));
 pref=await request({op:'initial'});
 const resumeBoard=pref.openBoard===true||(pref.internalHints===true&&!pref.openSettings);
 opened=pref.openSettings===true||resumeBoard;
 if(resumeBoard)tab='board';
 delete pref.openSettings;delete pref.openBoard;
 if(pref.activation){showActivation(pref.activation);delete pref.activation;}
 look();paint();if(opened)inspector();await resize();await flags();
 await bindMagnet();
 if(window.__TAURI__)await window.__TAURI__.event.listen('panel-restored',revealPanel);
 document.body.dataset.ready='yes';revealPanel();
 await startRecognition();
}
mount().catch(e=>{
 bootError=e.message||String(e);paint();resize();message(bootError);
});

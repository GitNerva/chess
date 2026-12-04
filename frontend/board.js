'use strict';
let boardVisible=false,boardEpoch=0,lastBoardUpdate=-Infinity;
const boardState={
  placement:'',whiteBottom:true,live:false,palette:null,
  piecesKey:null,pieces:null,surfaceKey:null,tiles:null,hintKey:null,hint:null,
};
const boardViews=new WeakMap();
const boardFiles='abcdefgh';
const boardPage=()=>document.querySelector('#tab-content.board-page');

function boardPoll(){
  return {op:'poll',board:true,havePieces:boardState.piecesKey,
    haveSurface:boardState.surfaceKey,haveHint:boardState.hintKey};
}

function markBoardOffline(){
  boardState.live=false;
  boardState.hintKey=null;
  boardState.hint=null;
  const page=boardPage();
  if(page){
    const view=boardViews.get(page);
    if(view){
      if(!view.hint.hidden)view.hint.hidden=true;
      if(page.dataset.live!=='false')page.dataset.live='false';
    }
  }
}

function syncBoardRoute(){
  const active=opened&&!folded&&!activationState&&tab==='board';
  const title=opened?(active?lang('Партия','Game'):lang('Настройки','Settings')):'ChessAnalyzer';
  if($('brandTitle').textContent!==title)$('brandTitle').textContent=title;
  if(active===boardVisible)return;
  boardVisible=active;boardEpoch++;
  if(active){
    // A quick reversal can reuse the last confirmed board and its hint.
    // Otherwise show the saved position until the next recognition update.
    if(!connected||performance.now()-lastBoardUpdate>450||snapshot?.fen?.split(' ')[0]!==boardState.placement||
      snapshot?.white_bottom!==boardState.whiteBottom)markBoardOffline();
    pref.internalHints=true;
  }
  const route={op:'board',active,internal:Boolean(pref.internalHints)};
  send(()=>request(route));
  if(connected)restartPolling();
}

function openBoard(){
  tab='board';folded=false;opened=true;paint();inspector();resize();
}

function screenHints(){
  markBoardOffline();
  pref.internalHints=false;tab='analysis';
  inspector();paint();resize();
}

function squareName(index){
  return boardFiles[index%8]+(8-Math.floor(index/8));
}

function parsePlacement(placement){
  const ranks=placement.split('/');
  if(ranks.length!==8)return null;
  const pieces=new Map();
  for(let rank=0;rank<8;rank++){
    let file=0;
    for(const symbol of ranks[rank]){
      if('12345678'.includes(symbol)){file+=Number(symbol);continue;}
      if(file>=8||!('pnbrqkPNBRQK'.includes(symbol)))return null;
      pieces.set(rank*8+file,symbol);file++;
    }
    if(file!==8)return null;
  }
  return pieces;
}

function setPieceSquare(img,index,whiteBottom){
  const cell=whiteBottom?index:63-index;
  img.dataset.square=squareName(index);
  img.style.transform='translate('+(cell%8*100)+'%,'+(Math.floor(cell/8)*100)+'%)';
}

function drawPosition(view){
  const state=boardState;
  if(!state.placement||!state.pieces)return;
  const layout=state.placement+' '+state.whiteBottom;
  if(view.layout===layout&&view.art===state.piecesKey)return;
  const requested=parsePlacement(state.placement);
  if(!requested)return;
  const next=new Map(),moving=new Map();
  for(const [index,img] of view.pieces){
    const symbol=img.dataset.piece;
    if(requested.get(index)===symbol)next.set(index,img);
    else{
      if(!moving.has(symbol))moving.set(symbol,[]);
      moving.get(symbol).push(img);
    }
  }
  // Recognition can lose confidence briefly while the game's piece is moving.
  // Keep interpolating from the last confirmed layout during that short gap.
  const interpolate=view.whiteBottom===state.whiteBottom&&performance.now()-view.lastConfirmed<1200
    &&requested.size-next.size<=2&&view.pieces.size-next.size<=2;
  view.layer.classList.toggle('moving-pieces',interpolate);
  for(const [index,symbol] of requested){
    let img=next.get(index);
    if(!img){
      img=moving.get(symbol)?.pop();
      const isNew=!img;
      if(isNew){img=control('img','board-piece');img.alt='';img.draggable=false;img.dataset.piece=symbol;}
      setPieceSquare(img,index,state.whiteBottom);
      if(isNew)view.layer.append(img);
      next.set(index,img);
    }else if(view.whiteBottom!==state.whiteBottom)setPieceSquare(img,index,state.whiteBottom);
    if(img.dataset.art!==state.piecesKey){
      img.src=state.pieces[symbol];img.dataset.art=state.piecesKey;
    }
  }
  for(const remaining of moving.values())for(const img of remaining)img.remove();
  if(view.whiteBottom!==state.whiteBottom){
    view.files.forEach((label,i)=>label.textContent=boardFiles[state.whiteBottom?i:7-i]);
    view.ranks.forEach((label,i)=>label.textContent=String(state.whiteBottom?8-i:i+1));
  }
  view.pieces=next;view.layout=layout;view.art=state.piecesKey;view.whiteBottom=state.whiteBottom;
}

function drawBoard(page,view){
  const state=boardState;
  const palette=state.palette||pref.board_palette;
  const paletteKey=palette?.join('/');
  if(paletteKey&&view.palette!==paletteKey){
    view.grid.style.setProperty('--square-light',palette[0]);
    view.grid.style.setProperty('--square-dark',palette[1]);
    view.palette=paletteKey;
  }
  if(view.surface!==state.surfaceKey){
    for(const [i,name] of ['light','dark'].entries()){
      const url=state.tiles?.[i];
      view.grid.style.setProperty('--texture-'+name,url?'url("'+url+'")':'none');
    }
    view.surface=state.surfaceKey;
  }
  drawPosition(view);
  const ready=Boolean(view.layout);
  if(page.dataset.ready!==(ready?'yes':'no'))page.dataset.ready=ready?'yes':'no';
  if(page.dataset.live!==String(state.live))page.dataset.live=String(state.live);
  const showHint=ready&&state.live&&state.hint&&snapshot?.hint!==false&&!snapshot?.paused;
  if(showHint){
    const changed=view.hint.getAttribute('src')!==state.hint;
    const animate=changed&&pref.animate&&canAnimate();
    if(changed)view.hint.src=state.hint;
    const alpha=String(pref.arrow_alpha??.85);
    if(view.hint.style.opacity!==alpha)view.hint.style.opacity=alpha;
    if(animate)view.hint.animate([{opacity:0},{opacity:Number(alpha)}],{duration:125,easing:easeOut});
    if(view.hint.hidden)view.hint.hidden=false;
  }else if(!view.hint.hidden)view.hint.hidden=true;
  if(state.live)view.lastConfirmed=lastBoardUpdate;
  paintBoardFooter();
}

function mountBoard(page){
  page.classList.add('board-page');
  const frame=control('div','board-frame'),grid=control('div','position-board');
  grid.setAttribute('role','img');grid.setAttribute('aria-label',lang('Доска текущей партии','Current game board'));
  const layer=control('div','piece-layer'),hint=control('img','mirror-hint'),files=[],ranks=[];
  hint.hidden=true;hint.alt='';
  for(let i=0;i<64;i++){
    const row=Math.floor(i/8),col=i%8;
    const cell=control('div','board-square '+((row+col)%2?'dark':'light'));
    cell.dataset.index=String(i);
    if(col===0){const rank=control('span','rank-label',String(8-row));ranks.push(rank);cell.append(rank);}
    if(row===7){const file=control('span','file-label',boardFiles[col]);files.push(file);cell.append(file);}
    grid.append(cell);
  }
  grid.append(layer,hint);frame.append(grid);
  const footer=control('div','board-footer'),move=control('strong','board-move');
  const eye=press('',()=>boardCommand('hint'),'ib board-eye');
  const restore=press(lang('Подсказки на экран','Show hints on game board'),screenHints,'board-restore');
  footer.append(move,eye,restore);page.append(frame,footer);
  const view={grid,layer,hint,files,ranks,move,eye,pieces:new Map(),lastConfirmed:-Infinity};
  boardViews.set(page,view);drawBoard(page,view);
}

function paintBoardFooter(){
  const page=boardPage(),view=boardViews.get(page);
  if(!view)return;
  if(!connected&&boardState.live)markBoardOffline();
  const enabled=snapshot?.hint!==false;
  if(view.eye.dataset.enabled!==String(enabled)){
    view.eye.dataset.enabled=String(enabled);view.eye.innerHTML=svg(enabled?'eye':'eyeoff');
    view.eye.title=view.eye.ariaLabel=enabled?lang('Скрыть подсказки','Hide hints'):lang('Показать подсказки','Show hints');
    view.eye.setAttribute('aria-pressed',String(enabled));
  }
  if(view.eye.disabled===connected)view.eye.disabled=!connected;
  if((!enabled||snapshot?.paused||!boardState.live)&&!view.hint.hidden)view.hint.hidden=true;
  const stale=!boardState.live||!view.layout;
  const text=stale?(view.layout?lang('Последняя позиция','Last position'):lang('Ищу доску…','Finding board…')):(snapshot?.move||'');
  if(view.move.textContent!==text)view.move.textContent=text;
  view.move.classList.toggle('board-status',stale);
}

function paintBoardFrame(frame){
  const page=boardPage(),view=boardViews.get(page);
  if(!boardVisible||!frame||!view)return;
  if(frame.state==='ready'&&frame.placement){
    if(frame.pieces){boardState.pieces=frame.pieces;boardState.piecesKey=frame.piecesKey;}
    if(frame.palette)boardState.palette=frame.palette;
    if(frame.surfaceKey!==undefined&&frame.surfaceKey!==boardState.surfaceKey){
      boardState.surfaceKey=frame.surfaceKey;boardState.tiles=frame.tiles||null;
    }
    if(frame.piecesKey===boardState.piecesKey){
      boardState.placement=frame.placement;
      boardState.whiteBottom=frame.whiteBottom!==false;
      boardState.live=true;
      lastBoardUpdate=performance.now();
    }else markBoardOffline();
    if(!frame.hintKey){boardState.hintKey=null;boardState.hint=null;}
    else if(frame.hint){boardState.hintKey=frame.hintKey;boardState.hint=frame.hint;}
  }else markBoardOffline();
  drawBoard(page,view);
}

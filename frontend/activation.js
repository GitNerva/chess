'use strict';
let activationState=null, submittingKey=false, deviceTimer=0, copyTimer=0;

function showActivation(state){
  activationState=state;
  clearInterval(pollTimer);clearTimeout(retryTimer);generation++;connected=false;snapshot=null;
  clearTimeout(deviceTimer);folded=false;opened=false;
  paint();resize();
  if(!state.code){
    deviceTimer=setTimeout(async()=>{
      if(!activationState)return;
      try{showActivation(await request({op:'activation_status'}));}
      catch(e){message(e.message);}
    },1500);
  }
}
function paintActivation(){
  const a=activationState;
  root.toggleAttribute('data-activation',Boolean(a));
  if(!a)return;
  $('actHeading').textContent=lang('Активация ChessAnalyzer','Activate ChessAnalyzer');
  $('actHelp').textContent=lang('Отправьте код устройства продавцу, чтобы получить лицензионный ключ.','Send your device code to the seller to get a license key.');
  $('actDevice').textContent=lang('Код устройства','Device code');$('actKey').textContent=lang('Лицензионный ключ','License key');
  $('deviceCode').value=a.code||'';$('copyCode').disabled=!a.code;
  $('copyCode').textContent=lang('Копировать','Copy');$('pasteKey').textContent=lang('Вставить','Paste');
  $('licenseKey').placeholder=lang('Введите ключ','Enter your key');
  $('actError').textContent=lang(a.ru,a.en)||'';$('actError').hidden=!$('actError').textContent;
  $('activateBtn').textContent=submittingKey?lang('Проверка…','Checking…'):lang('Активировать','Activate');
  $('activateBtn').disabled=submittingKey||!a.code||!$('licenseKey').value.trim();
}
function bindActivation(){
  $('licenseKey').oninput=()=>{if(activationState){activationState.en=activationState.ru='';paintActivation();resize();}};
  $('copyCode').onclick=async()=>{
    try {
      await navigator.clipboard.writeText(activationState.code);
      $('copyCode').textContent=lang('Скопировано','Copied');
      clearTimeout(copyTimer);copyTimer=setTimeout(paintActivation,1200);
    }catch{ $('deviceCode').select();document.execCommand('copy'); }
  };
  $('pasteKey').onclick=async()=>{
    $('licenseKey').focus();
    try {
      $('licenseKey').value=(await navigator.clipboard.readText()).trim().slice(0,4096);
      $('licenseKey').dispatchEvent(new Event('input'));
    }catch{message(lang('Нажмите Ctrl+V, чтобы вставить ключ.','Press Ctrl+V to paste your key.'));}
  };
  $('licenseForm').onsubmit=async e=>{
    e.preventDefault();
    if(submittingKey||!activationState||!$('licenseKey').value.trim())return;
    submittingKey=true;paintActivation();
    try{
      const result=await request({op:'activate',key:$('licenseKey').value});
      if(!result.ok){showActivation(result.activation);return;}
      clearTimeout(deviceTimer);activationState=null;$('licenseKey').value='';bootError='';
      paint();await resize();await startRecognition();
    }catch(err){message(err.message);}
    finally{submittingKey=false;paintActivation();}
  };
}

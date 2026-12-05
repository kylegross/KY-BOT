"use strict";

(() => {
  const root = document.querySelector('[data-leveling-editor]');
  if (!root) return;
  const form = root.querySelector('[data-leveling-config]');
  const status = root.querySelector('[data-leveling-status]');
  let timer, sequence = 0, aborter, busy = false;
  const notice = (message, error = false) => {
    status.textContent = message;
    status.setAttribute('role', error ? 'alert' : 'status');
  };
  if (form) {
    const catalog = JSON.parse(form.dataset.exclusionCatalog);
    for (const host of form.querySelectorAll('[data-leveling-chips]')) {
      const name = host.dataset.levelingChips;
      const selected = [...host.querySelectorAll(`input[name="${name}"]`)].map(input => input.value);
      function draw() {
        host.replaceChildren();
        for (const id of selected) {
          const hidden = document.createElement('input'); hidden.type='hidden';hidden.name=name;hidden.value=id;
          const span = document.createElement('span'); span.className='leveling-chip';
          const text = (name === 'excluded_channels' ? catalog.channels : catalog.roles)[id] || id;
          const remove = document.createElement('button');remove.type='button';remove.className='button';
          remove.textContent='×';remove.setAttribute('aria-label','Remove '+text);
          remove.addEventListener('click',()=>{selected.splice(selected.indexOf(id),1);draw();});
          span.append(document.createTextNode(text),remove);host.append(hidden,span);
        }
      }
      form.querySelector(`[data-add-exclusion="${name}"]`).addEventListener('click',()=>{
        const picker = form.elements.namedItem(name === 'excluded_channels' ? 'channel_picker' : 'role_picker');
        if (!picker.value) {notice('Choose a channel or role first.',true);return;}
        if (selected.length >= 25 && !selected.includes(picker.value)) {notice('Choose up to 25 exclusions.',true);return;}
        if (!selected.includes(picker.value)) selected.push(picker.value);
        draw();notice('Exclusion added to the draft. Save & Apply when ready.');
      });
      draw();
    }
    const rewards = form.querySelector('[data-leveling-rewards]');
    if (rewards) {
      const input = form.elements.namedItem('rewards'), roles = JSON.parse(rewards.dataset.roleCatalog);
      let items = Object.entries(JSON.parse(input.value)).map(([level,role])=>({level,role:String(role)}));
      function sync() {
        const next={};
        for (const item of items) {
          const level=Number(item.level);
          if (!Number.isInteger(level)||level<1||level>10000||!item.role) throw new Error('Choose a level from 1–10,000 and a reward role.');
          if (Object.hasOwn(next,String(level))) throw new Error('Use each reward level only once.');
          next[String(level)]=item.role;
        }
        input.value=JSON.stringify(next);
      }
      // Keep Discord IDs as decimal strings; the server validates and converts them.
      function preciseRewards() {
        sync();
      }
      function draw() {
        rewards.replaceChildren();
        if (!items.length) {const empty=document.createElement('p');empty.className='leveling-empty';empty.textContent='No role rewards configured.';rewards.append(empty);}
        items.forEach(item=>{
          const fold=document.createElement('details');fold.className='setting';
          const summary=document.createElement('summary'),title=document.createElement('span');
          const updateTitle=()=>{title.textContent=`Level ${item.level} · ${roles[item.role]||'Unavailable role'}`;};updateTitle();summary.append(title);
          const body=document.createElement('div');body.className='role-config-body';
          const levelLabel=document.createElement('label');levelLabel.textContent='Required level';
          const level=document.createElement('input');level.type='number';level.min='1';level.max='10000';level.value=item.level;
          level.addEventListener('input',()=>{item.level=level.value;updateTitle();});levelLabel.append(level);
          const roleLabel=document.createElement('label');roleLabel.textContent='Reward role';
          const role=document.createElement('select');role.add(new Option('Choose a role',''));
          for (const [id,name] of Object.entries(roles)) role.add(new Option(name,id));
          if (item.role&&!Object.hasOwn(roles,item.role)) role.add(new Option('Unavailable role · '+item.role,item.role));
          role.value=item.role;role.addEventListener('change',()=>{item.role=role.value;updateTitle();});roleLabel.append(role);
          const controls=document.createElement('div');controls.className='setting-actions';
          const remove=document.createElement('button');remove.type='button';remove.className='button';remove.textContent='Remove reward';
          remove.addEventListener('click',()=>{
            const confirm=document.createElement('div');confirm.className='leveling-confirm';
            const copy=document.createElement('p');copy.textContent='Remove this reward from the draft? Members keep roles they already received.';
            const actions=document.createElement('div');actions.className='setting-actions';
            const cancel=document.createElement('button');cancel.type='button';cancel.className='button';cancel.textContent='Cancel';
            cancel.onclick=()=>{confirm.remove();remove.disabled=false;};
            const yes=document.createElement('button');yes.type='button';yes.className='button';yes.textContent='Confirm removal';
            yes.onclick=()=>{items=items.filter(entry=>entry!==item);draw();try{preciseRewards();}catch(error){notice(error.message,true);}};
            actions.append(cancel,yes);confirm.append(copy,actions);body.append(confirm);remove.disabled=true;
          });
          controls.append(remove);body.append(levelLabel,roleLabel,controls);fold.append(summary,body);rewards.append(fold);
        });
        if (typeof standardizeDashboardHeadings==='function') standardizeDashboardHeadings(rewards);
      }
      form.querySelector('[data-leveling-add-reward]').addEventListener('click',()=>{
        try{preciseRewards();}catch(error){notice(error.message,true);return;}
        const level=Number(form.elements.namedItem('reward_level').value),role=form.elements.namedItem('reward_role').value;
        if (!Number.isInteger(level)||level<1||level>10000||!role) {notice('Choose a level from 1–10,000 and a reward role.',true);return;}
        const existing=items.find(item=>Number(item.level)===level);
        if (existing) existing.role=role;
        else if (items.length<25) items.push({level:String(level),role});
        else {notice('Use up to 25 role rewards.',true);return;}
        try {preciseRewards();draw();notice('Reward added to the draft. Save & Apply Rewards when ready.');}
        catch(error){notice(error.message,true);}
      });
      form.addEventListener('leveling:sync',preciseRewards);
      root.syncRewards=preciseRewards;
      draw();
    }
    const preview = root.querySelector('[data-leveling-preview]');
    async function refresh() {
      if (!preview||busy) return;
      const current=++sequence;aborter?.abort();aborter=new AbortController();
      try {
        const response=await fetch(root.dataset.base+'/preview',{method:'POST',body:new FormData(form),signal:aborter.signal});
        const value=await response.json();if(current!==sequence||busy)return;
        if(!response.ok)throw new Error(value.error||'The preview could not be updated.');
        preview.innerHTML=value.html;notice('Preview updated. Changes are not applied yet.');
      } catch(error){if(error.name!=='AbortError')notice(error.message,true);}
    }
    const changed=event=>{
      if(event.target.name==='styling')form.elements.namedItem('styling_changed').value='1';
      if(preview){clearTimeout(timer);timer=setTimeout(refresh,400);}
    };
    form.addEventListener('input',changed);form.addEventListener('change',changed);
  }
  const adjustment=root.querySelector('[data-leveling-adjustment]');
  const memberLoad=root.querySelector('[data-leveling-member-load]');
  if(memberLoad){
    const invalidate=()=>{
      root.querySelector('[data-leveling-review]').replaceChildren();
      adjustment.querySelectorAll('button').forEach(button=>button.disabled=true);
      notice('Load the selected member before adjusting XP.');
    };
    memberLoad.elements.namedItem('member').addEventListener('change',()=>{
      memberLoad.elements.namedItem('member_id').value='';invalidate();memberLoad.requestSubmit();
    });
    memberLoad.elements.namedItem('member_id').addEventListener('input',invalidate);
  }
  if(adjustment){
    adjustment.elements.namedItem('adjustment').addEventListener('change',()=>{
      const amount=adjustment.elements.namedItem('amount'),isLevel=adjustment.elements.namedItem('adjustment').value==='level';
      amount.min=isLevel?'0':'1';amount.max=isLevel?'10000':'5000500000';
      amount.closest('label').firstChild.textContent=isLevel?'Level · 0–10,000':'XP amount · 1–5,000,500,000';
      root.querySelector('[data-leveling-review]').replaceChildren();
    });
    adjustment.elements.namedItem('amount').addEventListener('input',()=>root.querySelector('[data-leveling-review]').replaceChildren());
  }
  root.addEventListener('click',event=>{
    if(event.target.closest('[data-leveling-cancel-review]')) root.querySelector('[data-leveling-review]').replaceChildren();
  });
  root.addEventListener('submit',async event=>{
    const scope=event.target;
    if(!scope.matches('[data-leveling-config],[data-leveling-adjustment],[data-leveling-confirm]'))return;
    event.preventDefault();if(busy)return;
    const action=event.submitter?.value||scope.querySelector('[name="action"]')?.value;
    try{if(scope===form&&action!=='discard')root.syncRewards?.();}catch(error){notice(error.message,true);return;}
    clearTimeout(timer);++sequence;aborter?.abort();
    const payload=new FormData(scope);if(action)payload.set('action',action);
    const controls=[...root.querySelectorAll('button')].filter(button=>!button.disabled);
    busy=true;controls.forEach(button=>button.disabled=true);notice('Saving…');
    try{
      const response=await fetch(root.dataset.base,{method:'POST',body:payload});
      if(response.redirected){window.location.assign(response.url);return;}
      const value=await response.json();
      if(!response.ok)throw new Error(value.error||'The changes could not be saved.');
      if(value.review_html){const host=root.querySelector('[data-leveling-review]');host.innerHTML=value.review_html;host.scrollIntoView({behavior:'smooth',block:'nearest'});notice('Review the member and XP change before confirming.');}
    }catch(error){notice(error.message||'The request could not be completed. Your edits are kept.',true);}
    finally{busy=false;controls.forEach(button=>button.disabled=false);}
  });
})();

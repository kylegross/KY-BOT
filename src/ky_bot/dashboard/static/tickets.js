"use strict";

const ticketEditor=document.querySelector('[data-ticket-editor]');
const ticketForm=ticketEditor?.querySelector('form');
const ticketLookups=JSON.parse(ticketEditor?.dataset.lookups||'{}');

// Preserve native form values while presenting multiple selections as a compact dropdown.
for(const select of document.querySelectorAll('.ticket-editor select[multiple]')){
  select.hidden=true;
  const picker=document.createElement('details');picker.className='ticket-multi';
  const summary=document.createElement('summary');summary.dataset.standardHeading='true';
  const choices=document.createElement('div');choices.className='ticket-multi-choices';
  picker.append(summary,choices);select.after(picker);
  function render(){
    const selected=[...select.selectedOptions];summary.textContent=selected.length?selected.map(option=>option.text).join(', '):'Choose options…';
    choices.replaceChildren();
    for(const option of select.options){
      if(option.disabled||option.hidden||(option.parentElement!==select&&(option.parentElement.hidden||option.parentElement.disabled)))continue;
      const input=document.createElement('input');input.type='checkbox';input.checked=option.selected;
      input.addEventListener('change',()=>{option.selected=input.checked;select.dispatchEvent(new Event('change',{bubbles:true}));});
      const label=ticketLabel(option.text,input);label.className='check';choices.append(label);
    }
    if(!choices.children.length)choices.textContent='No available options in the selected categories.';
  }
  select.addEventListener('change',render);render();
}

for(const row of document.querySelectorAll('[data-ticket-topic]')){
  function move(direction){
    const sibling=direction<0?row.previousElementSibling:row.nextElementSibling;
    if(!sibling)return;
    if(direction<0)row.parentElement.insertBefore(row,sibling);else row.parentElement.insertBefore(sibling,row);
    scheduleTicketPreview();
  }
  row.querySelector('[data-topic-up]').addEventListener('click',()=>move(-1));
  row.querySelector('[data-topic-down]').addEventListener('click',()=>move(1));
}

for(const picker of document.querySelectorAll('[data-ticket-entry]'))picker.addEventListener('change',()=>{
  const query=new URLSearchParams({view:picker.dataset.ticketEntry==='panels'?'builder':'types'});
  if(picker.value)query.set('entry',picker.value);location.search=query;
});
function ticketOptions(select,values,current=''){
  for(const[key,label]of Object.entries(values))select.add(new Option(label,key));
  select.value=current;
}
function ticketLabel(label,input){const wrapper=document.createElement('label');wrapper.append(label,input);return wrapper;}
function ticketActions(button){const actions=document.createElement('div');actions.className='setting-actions';actions.append(button);return actions;}
function ticketButton(label,callback){const button=document.createElement('button');button.className='button';button.type='button';button.textContent=label;button.addEventListener('click',callback);return button;}

let ticketPage=0,ticketTimer,ticketSequence=0;
async function ticketPreview(){
  if(!ticketForm)return;
  const sequence=++ticketSequence,status=ticketEditor.querySelector('[data-ticket-preview-status]');
  status.textContent='Updating preview…';
  const fields=new FormData(ticketForm);fields.set('preview_page',ticketPage);
  fields.set('preview_state',ticketEditor.querySelector('[data-ticket-preview-state] select')?.value||'waiting_staff');
  try{
    const response=await fetch(location.pathname+'/preview',{method:'POST',body:fields});
    const data=await response.json();if(sequence!==ticketSequence)return;
    if(!response.ok)throw Error(data.error||'The ticket preview could not be updated.');
    const host=ticketEditor.querySelector('[data-ticket-preview]');host.innerHTML=data.html;
    host.querySelector('.role-message-preview').style.borderLeftColor=data.color;
    // These controls page through the local draft, never the published Discord panel.
    if(data.pages>1){const row=document.createElement('div');row.className='ticket-preview-pagination';
      const previous=ticketButton('Previous page',()=>{ticketPage=Math.max(0,data.page-1);ticketPreview();});previous.disabled=data.page===0;
      const next=ticketButton('Next page',()=>{ticketPage=Math.min(data.pages-1,data.page+1);ticketPreview();});next.disabled=data.page===data.pages-1;
      const label=document.createElement('span');label.textContent=`Page ${data.page+1} of ${data.pages}`;row.append(previous,label,next);host.append(row);
    }
    status.textContent='';
  }catch(error){if(sequence===ticketSequence)status.textContent=error.message;}
}
function scheduleTicketPreview(){clearTimeout(ticketTimer);ticketTimer=setTimeout(ticketPreview,500);}

// Keep the editor and its unsaved values visible when a save needs correction.
for(const form of document.querySelectorAll('.ticket-editor > form'))form.addEventListener('submit',async event=>{
  event.preventDefault();
  const fields=new FormData(form);
  if(event.submitter?.name)fields.set(event.submitter.name,event.submitter.value);
  const buttons=[...form.querySelectorAll('button:not([type="button"])')];
  for(const button of buttons)button.disabled=true;
  let status=form.querySelector('[data-ticket-save-status]');
  if(!status){status=document.createElement('p');status.dataset.ticketSaveStatus='true';status.className='settings-notice';status.setAttribute('role','alert');form.append(status);}
  status.textContent='Saving…';
  try{
    const response=await fetch(form.getAttribute('action')||location.pathname,{method:'POST',body:fields});
    if(response.ok&&response.redirected){location.assign(response.url);return;}
    const html=new DOMParser().parseFromString(await response.text(),'text/html');
    throw Error(html.querySelector('[role="alert"]')?.textContent||'Unable to save. Your changes are still here; please try again.');
  }catch(error){status.textContent=error.message;status.scrollIntoView({block:'nearest'});}
  finally{for(const button of buttons)button.disabled=false;}
});

if(ticketForm){
  const markOpened=event=>{
    if(event.target.closest('[data-ticket-surface-fields="opened"]'))ticketForm.elements.namedItem('opened_changed').value='1';
  };
  ticketForm.addEventListener('input',markOpened);ticketForm.addEventListener('change',markOpened);
  const surface=ticketEditor.querySelector('[data-ticket-surface]');
  function chooseSurface(){
    const value=surface.value;
    ticketForm.elements.namedItem('surface').value=value;
    for(const fields of ticketForm.querySelectorAll('[data-ticket-surface-fields]'))fields.hidden=fields.dataset.ticketSurfaceFields!==value;
    ticketEditor.querySelector('[data-ticket-preview-state]').hidden=value!=='opened';
    ticketForm.querySelector('[data-ticket-panel-routing]').hidden=value==='opened';
    const publish=ticketForm.querySelector('[data-ticket-publish]');publish.textContent=value==='opened'?'Save opened-ticket design':'Publish panel';publish.value=value==='opened'?'save':'publish';
    ticketPage=0;scheduleTicketPreview();
  }
  if(surface){surface.addEventListener('change',chooseSurface);chooseSurface();}
  ticketEditor.querySelector('[data-ticket-preview-state] select')?.addEventListener('change',scheduleTicketPreview);
  ticketForm.addEventListener('input',scheduleTicketPreview);ticketForm.addEventListener('change',()=>{ticketPage=0;scheduleTicketPreview();});ticketForm.addEventListener('accent-preview',scheduleTicketPreview);
  ticketForm.addEventListener('submit',()=>{clearTimeout(ticketTimer);ticketSequence++;});
}

for(const control of document.querySelectorAll('[data-ticket-emoji]')){
  const select=control.querySelector('select'),input=control.querySelector('[data-custom-emoji]');
  const update=()=>{input.hidden=select.value!=='custom';};select.addEventListener('change',update);update();
}
for(const checkbox of document.querySelectorAll('input[name^="override."]')){
  const group=checkbox.closest('.ticket-inherited-setting').querySelector('[data-ticket-override]');
  const update=()=>{group.hidden=!checkbox.checked;};checkbox.addEventListener('change',update);update();
}
for(const editor of document.querySelectorAll('[data-ticket-topic-colors]')){
  const checkbox=editor.closest('[data-styling-editor]').querySelector('[name="custom_topic_colors"]');
  const update=()=>{editor.hidden=!checkbox.checked;};checkbox.addEventListener('change',update);update();
}

for(const hidden of document.querySelectorAll('[data-ticket-sections]')){
  let sections=JSON.parse(hidden.value);const container=hidden.parentElement,host=container.querySelector('[data-ticket-section-fields]'),add=container.querySelector('[data-ticket-add-section]');
  const sync=()=>{hidden.value=JSON.stringify(sections);hidden.dispatchEvent(new Event('input',{bubbles:true}));};
  function render(){
    const surface=hidden.closest('[data-ticket-surface-fields]');
    const side=hidden.name.includes('before_sections')?'before':'after';
    const target=surface.querySelector('[data-styling-target]');
    for(const option of target.options){const match=option.value.match(new RegExp('^ticket_'+side+'_(\\d)'));
      if(match)option.hidden=Number(match[1])>=sections.length;
    }
    if(target.selectedOptions[0]?.hidden){target.value='overall';target.dispatchEvent(new Event('change'));}
    host.replaceChildren();sections.forEach((section,index)=>{
    const details=document.createElement('details');details.className='setting';details.open=true;
    const summary=document.createElement('summary');summary.textContent='Additional section '+(index+1);details.append(summary);
    const fields=document.createElement('div');fields.className='role-config-body';
    for(const[key,label]of [['heading','Section heading'],['body','Section message']]){
      const input=document.createElement(key==='body'?'textarea':'input');input.maxLength=key==='body'?500:80;input.value=section[key]||'';
      input.addEventListener('input',()=>{section[key]=input.value;sync();});fields.append(ticketLabel(label,input));
      const style=document.createElement('select');ticketOptions(style,key==='heading'?ticketLookups.headings:ticketLookups.styles,section[key+'_style']||(key==='heading'?'bold':'plain'));
      style.addEventListener('change',()=>{section[key+'_style']=style.value;sync();});fields.append(ticketLabel(key==='heading'?'Heading style':'Message style',style));
      const layout=document.createElement('select');ticketOptions(layout,{'':'Follow standard layout',...ticketLookups.layouts},section[key+'_line_layout']||'');
      layout.addEventListener('change',()=>{section[key+'_line_layout']=layout.value||null;sync();});fields.append(ticketLabel(key==='heading'?'Heading layout':'Message layout',layout));
    }
    const divider=document.createElement('input');divider.type='checkbox';divider.checked=!!section.divider;const label=ticketLabel('Show divider before this section',divider);label.className='check';divider.addEventListener('change',()=>{section.divider=divider.checked;sync();});fields.append(label);
    fields.append(ticketActions(ticketButton('Remove section',()=>{sections.splice(index,1);sync();render();scheduleTicketPreview();})));
    details.append(fields);host.append(details);
  });add.disabled=sections.length>=3;}
  add.addEventListener('click',()=>{if(sections.length>=3)return;sections.push({id:crypto.randomUUID().replaceAll('-',''),heading:'',body:'',heading_style:'bold',body_style:'plain',divider:false,finish:null,color:null,line_color:null,heading_line_layout:null,body_line_layout:null});sync();render();scheduleTicketPreview();});render();
}

const questionsInput=ticketForm?.elements.namedItem('questions');
if(questionsInput){let questions=JSON.parse(questionsInput.value);const host=ticketForm.querySelector('[data-ticket-questions]'),add=ticketForm.querySelector('[data-ticket-add-question]');
  function render(){host.replaceChildren();questions.forEach((value,index)=>{
    const row=document.createElement('div');row.className='ticket-question';const image=document.createElement('img');image.src=`/dashboard/art/welcome-number-${index+1}.png`;image.alt=String(index+1);
    const input=document.createElement('input');input.value=value;input.maxLength=45;input.setAttribute('aria-label','Question '+(index+1));input.addEventListener('input',()=>{questions[index]=input.value;questionsInput.value=JSON.stringify(questions);});
    const remove=ticketButton('Remove',()=>{questions.splice(index,1);questionsInput.value=JSON.stringify(questions);render();scheduleTicketPreview();});row.append(image,input,remove);host.append(row);
  });add.disabled=questions.length>=5;}
  add.addEventListener('click',()=>{if(questions.length>=5)return;questions.push('');questionsInput.value=JSON.stringify(questions);render();});render();
}
for(const hidden of document.querySelectorAll('[data-ticket-replies]')){
  const container=hidden.parentElement,host=container.querySelector('[data-ticket-reply-fields]'),add=container.querySelector('[data-ticket-add-reply]');let replies=Object.entries(JSON.parse(hidden.value));
  const sync=()=>{hidden.value=JSON.stringify(Object.fromEntries(replies));};
  function render(){host.replaceChildren();replies.forEach((entry,index)=>{const group=document.createElement('div');group.className='ticket-reply';for(const[i,label]of [[0,'Reply name'],[1,'Reply message']]){const input=document.createElement(i===0?'input':'textarea');input.maxLength=i===0?80:1500;input.value=entry[i];input.addEventListener('input',()=>{entry[i]=input.value;sync();});group.append(ticketLabel(label,input));}group.append(ticketActions(ticketButton('Remove reply',()=>{replies.splice(index,1);sync();render();})));host.append(group);});add.disabled=replies.length>=25;}
  add.addEventListener('click',()=>{if(replies.length>=25)return;replies.push(['','']);sync();render();});render();
}
if(ticketForm)ticketPreview();

"use strict";

const embedEditor = document.querySelector('[data-custom-embed-editor]');
if (embedEditor) {
  const form=embedEditor.querySelector('form'),sectionInput=form.elements.namedItem('sections');
  const status=embedEditor.querySelector('[data-embed-status]');
  let sections=JSON.parse(sectionInput.value),timer,sequence=0;
  const sync=()=>{sectionInput.value=JSON.stringify(sections);};
  function drawSections(){
    const host=embedEditor.querySelector('[data-embed-sections]');host.replaceChildren();
    sections.forEach((section,index)=>{
      const fold=document.createElement('details');fold.className='setting';fold.open=true;
      const summary=document.createElement('summary');summary.textContent='Section '+(index+1);fold.append(summary);
      const body=document.createElement('div');body.className='role-config-body';
      for(const[key,label]of [['heading','Section heading'],['body','Section message']]){
        const wrapper=document.createElement('label'),input=document.createElement(key==='body'?'textarea':'input');
        wrapper.append(label);input.value=section[key];input.maxLength=key==='body'?1500:200;
        input.addEventListener('input',()=>{section[key]=input.value;sync();});wrapper.append(input);body.append(wrapper);
      }
      const label=document.createElement('label'),select=document.createElement('select');label.append('Heading layout',select);
      for(const[v,t]of [['','Follow default'],['text','Lettering Only'],['trailing','Lettering with Trailing Rule'],['centered','Centered Lettering with Side Rules']])select.add(new Option(t,v));
      select.value=section.line_layout||'';select.addEventListener('change',()=>{section.line_layout=select.value||null;sync();});body.append(label);
      const actions=document.createElement('div');actions.className='setting-actions';const remove=document.createElement('button');remove.type='button';remove.className='button';remove.textContent='Remove section';
      remove.addEventListener('click',()=>{sections.splice(index,1);sync();drawSections();schedule();});actions.append(remove);body.append(actions);fold.append(body);host.append(fold);
    });
    embedEditor.querySelector('[data-embed-add-section]').disabled=sections.length>=5;
  }
  async function preview(){
    const current=++sequence;status.textContent='Updating preview…';
    try{
      const response=await fetch(location.pathname+'/preview',{method:'POST',body:new FormData(form)});
      const data=await response.json();if(current!==sequence)return;
      if(!response.ok)throw Error(data.error||'The preview could not be updated.');
      embedEditor.querySelector('[data-embed-preview]').innerHTML=data.html;
      embedEditor.querySelector('[data-embed-preview] .role-message-preview').style.borderLeftColor=data.color;
      status.textContent='';
    }catch(error){if(current===sequence)status.textContent=error.message;}
  }
  function schedule(){clearTimeout(timer);timer=setTimeout(preview,450);}
  form.addEventListener('input',schedule);form.addEventListener('change',schedule);form.addEventListener('accent-preview',schedule);
  embedEditor.querySelector('[data-embed-add-section]').addEventListener('click',()=>{
    if(sections.length>=5)return;sections.push({heading:'New section',body:'',line_layout:null});sync();drawSections();schedule();
  });
  drawSections();preview();
}
